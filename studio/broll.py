"""Resolve and allocate cleared media independently of narration timing."""

import math
import re
from collections import Counter

import numpy as np
import requests

from . import assets, characters, clip_audio, moments, scout, trailers, vision
from .common import ROOT, read, save
from .render import probe

MODES = ("Sourced", "Library")
MOTION_WORDS = {
    "trailer",
    "clip",
    "footage",
    "watch",
    "scene",
    "runs",
    "opens",
    "fight",
    "chase",
    "explodes",
}
CUE_STOP = {
    "has",
    "his",
    "her",
    "she",
    "they",
    "him",
    "had",
    "them",
    "there",
    "how",
    "when",
    "why",
    "who",
    "our",
    "you",
    "can",
    "will",
    "all",
    "just",
    "here",
}


class CoverageError(ValueError):
    """An additional file or a rights decision is needed, not another network retry."""


def cleared(meta):
    license = meta.get("license", "").strip().lower()
    return (
        license not in {"", "unknown", "pending", "review", "unlicensed", "none", "n/a"}
        and not any(
            term in license
            for term in (
                "check ",
                "all rights reserved",
                "non-commercial",
                "noncommercial",
                "by-nc",
                "by-nd",
                "no derivatives",
                "review required",
            )
        )
        and "prompt" not in meta
        and meta.get("approved") is not False
    )


def matches(item, path, meta):
    if meta.get("work"):
        return item["name"].casefold() == meta["work"].casefold()
    tags = scout.words(" ".join(meta["tags"]) + " " + path.stem)
    keys = scout.words(item["name"]) - {"comic", "book", "the", "film"}
    return bool(keys) and (
        keys <= tags or (item["kind"] == "subject" and len(keys & tags) >= max(1, len(keys) / 2))
    )


def prepare(folder, config, scenes, log):
    report = scout.discover(folder, config, scenes, log)
    from . import watch
    from .trailer_import import acquire_registered

    resting = config.get("preset") == "sleep"
    if not resting:
        watch.acquire_registered(report, config, log)
    if not resting and any(trailers.purpose(s["text"]) for s in scenes):
        acquire_registered(report, config, log)
    inventory = assets.inventory()
    catalog = [(p, m) for p, m in inventory if cleared(m)]
    if resting:
        catalog = [
            (p, m)
            for p, m in catalog
            if p.suffix.lower() in assets.IMAGES and not trailers.is_trailer(m)
        ]
    if not resting:
        # An explicit, unique cue from a reviewed clip can resolve an ambiguous work.
        for plan in report["plan"]:
            if not plan.get("text") or plan.get("moment") or trailers.purpose(plan["text"]):
                continue
            works = {
                m["work"]
                for path, m in catalog
                if m.get("cue")
                and m.get("work")
                and path.suffix.lower() in assets.VIDEOS
                and not trailers.is_trailer(m)
                and not m.get("unverified")
                and not m.get("moment")
                and matches_cue(plan["text"], m["cue"])
            }
            if len(works) == 1 and plan["work"] not in works:
                item = next((w for w in report["works"] if w["name"] in works), None)
                if item:
                    plan.update(
                        characters.intent(item.get("cast", {}), plan["text"]),
                        work=item["name"],
                        choices=[],
                        explicit=True,
                    )
    existing = {m.get("candidate") for _, m in inventory}
    wanted = Counter(p["work"] for p in report["plan"])
    for item in report["works"]:
        name = item["name"]
        count = sum(matches(item, p, m) for p, m in catalog)
        if not wanted[name]:
            continue
        candidates = [
            c
            for c in report["candidates"]
            if c["work"] == name and c["status"] == "open" and c["id"] not in existing
        ]
        priority = {key for p in report["plan"] for key in p["choices"]}
        candidates.sort(key=lambda c: (c["kind"] != "footage", c["id"] not in priority))
        clips = sum(m.get("kind") == "footage" and matches(item, p, m) for p, m in catalog)
        for c in candidates:
            if (
                count >= max(6, 2 * wanted[name])
                and c["id"] not in priority
                and c["kind"] != "footage"
            ):
                break
            if c["kind"] == "footage":
                if resting:
                    continue
                if clips >= min(3, wanted[name]):
                    continue
                clips += 1
            try:
                path = scout.acquire(config, c, assets.LIBRARY)
                meta = read(path.with_suffix(path.suffix + ".json"))
                if not cleared(meta):
                    continue
                catalog.append((path, meta))
                count += 1
            except (ValueError, requests.RequestException, OSError, RuntimeError) as e:
                log(f"Skipped {c['id']}: {e}")
    return report, catalog


def build_index(report, catalog, config, log):
    relevant = []
    for path, meta in catalog:
        works = [w["name"] for w in report["works"] if matches(w, path, meta)]
        if works:
            relevant.append((path, meta, works))
    model = None
    if relevant and config.get("vision", True):
        try:
            model = vision.Clip(offline=config["visual"] == "Library")
        except (OSError, RuntimeError, ValueError, ImportError, requests.RequestException) as e:
            log(f"CLIP unavailable, using metadata: {e}")
    detailed_works = {p["work"] for p in report["plan"] if p.get("characters")}
    rows = []
    for path, meta, works in relevant:
        video = path.suffix.lower() in assets.VIDEOS
        detailed = bool(detailed_works.intersection(works))
        target = meta.get("visual_target")
        if target and not model:
            log(f"Cannot locate the requested moment in {path.name} without CLIP or a source interval.")
            continue
        target_vector = model.query(target) if target else None
        try:
            windows = [{"offset": 0, "limit": None}]
            has_audio = False
            if video:
                info = probe(path)
                stream = next(t for t in info["streams"] if t["codec_type"] == "video")
                duration = float(stream.get("duration") or info["format"]["duration"])
                has_audio = any(t["codec_type"] == "audio" for t in info["streams"])
                windows = list(moments.windows(path, duration, config["fps"], meta))
            vectors = model.index(path, video, detailed=detailed) if model else None
        except (OSError, RuntimeError, ValueError, StopIteration, KeyError) as exc:
            log(f"Could not index {path.name}: {exc}")
            continue
        for window in windows:
            if video and trailers.is_trailer(meta):
                # Only score frames within the shorter trailer excerpt.
                window["limit"] = min(window["limit"], trailers.MAX_VISUAL * config["fps"])
            regions = vector = None
            if model:
                start = window["offset"]
                a = math.ceil(start * moments.RATE)
                b = (
                    math.ceil((start + window["limit"] / config["fps"]) * moments.RATE)
                    if video
                    else 1
                )
                subset = vectors[a:b]
                if not len(subset):
                    continue
                if video:
                    window["sample_times"] = [(a + j) / moments.RATE - start for j in range(len(subset))]
                if detailed:
                    regions = subset
                    subset = regions[:, 0]
                vector = vision.normalized(subset.mean(axis=0))
                if target_vector is not None:
                    # Reject weak matches even when the file has the right title or event label.
                    similarity = float(vector @ target_vector)
                    if similarity < config.get("clip_min", 0.17):
                        continue
                    window["target_score"] = similarity
            rows.append(
                {
                    **window,
                    "asset": path.relative_to(ROOT).as_posix(),
                    "credit": meta,
                    "works": works,
                    "has_audio": has_audio,
                    "cue_terms": scout.words(window.get("cue", "")) - CUE_STOP,
                    "tags": scout.words(" ".join(meta["tags"]) + " " + path.stem),
                    "regions": regions,
                    "vector": vector,
                }
            )
    characters.identify(model, rows, report, config)
    return model, rows


def pair_comparisons(scenes, matches, fps):
    """Combine short comparisons only when each portrait has an explicit focal point."""
    for match in matches:
        if match["intent"] != "sequence" or match["result"] != "separate":
            continue
        i = match["scene"] - 1
        shots = scenes[i]["shots"]
        if len(shots) != 2 or len(match["requested"]) != 2:
            continue
        if any(
            (ROOT / shot["asset"]).suffix.lower() not in assets.IMAGES
            or shot["credit"].get("focus") is None
            or shot["credit"].get("kind") == "comic"
            or shot["credit"].get("circle")
            or shot["credit"].get("moment")
            or shot["credit"].get("cue")
            or len(shot["evidence"]) != 1
            for shot in shots
        ):
            continue
        left, right = shots
        duration = left["frames"] + right["frames"]
        if duration > 6 * fps:
            continue
        # Extending either portrait must not repeat the image at a neighbouring cut.
        before = scenes[i - 1].get("shots", []) if i else []
        after = scenes[i + 1].get("shots", []) if i + 1 < len(scenes) else []
        if before and right["asset"] in (
            before[-1]["asset"], before[-1].get("beside", {}).get("asset")
        ):
            continue
        if after and left["asset"] == after[0]["asset"]:
            continue
        beside = {k: right[k] for k in ("asset", "credit", "evidence")}
        scenes[i]["shots"] = [dict(left, frames=duration, motion="hold", beside=beside)]
        match["result"] = "split screen"
        for entry in match["shots"]:
            entry["frames"] = duration


def matches_cue(text, cue):
    def normal(s):
        return " ".join(re.findall(r"\w+", s.casefold()))

    return bool(normal(cue)) and f" {normal(cue)} " in f" {normal(text)} "


def allocate(folder, config, scenes, report, catalog, log, estimate=False):
    resting = config.get("preset") == "sleep"
    model, rows = build_index(report, catalog, config, log)
    matrix = np.stack([row["vector"] for row in rows]) if model and rows else None
    previous = None
    credited = set()
    since_trailer = config["fps"]
    used_ranges = {}
    clip_log = []
    abundance = Counter(w for row in rows if row["limit"] is None for w in row["works"])
    needed = Counter(p["work"] for p in report["plan"])
    uses = Counter()
    gaps = []
    matches_log = []
    fps = config["fps"]
    hold = round(fps * config.get("still_seconds", 5))
    for i, (scene, plan) in enumerate(zip(scenes, report["plan"], strict=True)):
        name = plan["work"]
        item = next(w for w in report["works"] if w["name"] == name)
        line = scene["text"]
        tags = scout.words(line)
        semantic = None
        if matrix is not None:
            # A long hold can span more than the local CLIP tokenizer's 77 tokens.
            if resting and scene.get("lines"):
                vectors = [model.query(f"{name}. {s['text']}") for s in scene["lines"]]
                semantic = matrix @ vision.normalized(np.mean(vectors, axis=0))
            else:
                semantic = matrix @ model.query(f"{name}. {line}")
        ranked = []
        speech = []
        reason = None if resting else trailers.purpose(line)
        bound = scene.get("dialogue")
        required = plan.get("moment")
        if required:
            scene["moment"] = required
        left = scene.get("frames", round(fps * 60 * len(line.split()) / config["wpm"]))
        for j, row in enumerate(rows):
            if name not in row["works"]:
                continue
            credit = row["credit"]
            if resting and (row["limit"] is not None or trailers.is_trailer(credit)):
                continue
            if credit.get("moment") != required and not (reason and trailers.is_trailer(credit)):
                continue
            if credit.get("cue") and not matches_cue(line, credit["cue"]):
                continue
            if credit.get("unverified") and not re.search(
                r"\b(?:alleged\w*|rumou?red|unconfirmed|unverified|purported\w*|supposed\w*)\b", line, re.IGNORECASE
            ):
                continue
            if scout.conflicts(item, line, " ".join(row["credit"]["tags"])):
                continue
            similarity = float(semantic[j]) if semantic is not None else 0
            trailer = trailers.is_trailer(row["credit"])
            if trailer:
                if (
                    not reason
                    or not row["limit"]
                    or not trailers.valid(row["credit"])
                    or since_trailer < fps
                ):
                    continue
                if bound and (
                    row["asset"] != bound["asset"] or abs(row["offset"] - bound["start"]) > 0.001
                ):
                    continue
                # Reserve a full second for a separate cutaway and keep all motion under the review.
                cap = min(row["limit"], trailers.MAX_VISUAL * fps, left - fps)
                if bound:
                    cap = min(
                        cap, int(left * scene["quote_start"] / scene["samples"]) - round(0.35 * fps)
                    )
                if cap < fps:
                    continue
                row = row | {"limit": cap}
            has_character = any(
                set(sample).intersection(plan.get("characters", []))
                for sample in row.get("evidence", {}).get(name, [])
            )
            if credit.get("kind") == "promo":
                # A title match alone is insufficient. Avoid spending every excerpt on the opener.
                details = (
                    scout.words(" ".join(credit["tags"]))
                    - scout.words(name)
                    - {
                        "marvel",
                        "studios",
                        "movie",
                        "film",
                        "scene",
                        "official",
                        "clip",
                        "video",
                        "gif",
                    }
                )
                if (
                    not row["limit"]
                    or row["limit"] < fps
                    or not (credit.get("cue") or has_character or tags & details)
                ):
                    continue
            cue_words = tags & row["cue_terms"]
            quote = trailers.QUOTE.search(line) if trailer else None
            exact = bool(quote and trailers.words(quote[1]) == trailers.words(row.get("cue", "")))
            if trailer and quote and not exact:
                continue
            if (
                trailer
                and not exact
                and not has_character
                and semantic is None
                and not (tags & row["tags"] - scout.words(name) - {"trailer", "official", "teaser"})
            ):
                continue
            if (
                not has_character
                and not required
                and not credit.get("cue")
                and not exact
                and len(cue_words) < 2
                and semantic is not None
                and similarity < config.get("clip_min", 0.17)
            ):
                continue
            points = similarity * 100 + min(6, len(tags & row["tags"])) * 2.5
            if "target_score" in row:
                points += 160 * row["target_score"]
            for group in item.get("distinctions", []):
                if tags & row["tags"] & set(group):
                    points += 15
            if row["credit"].get("candidate") in plan["choices"]:
                points += 2
            if row["limit"]:
                sound = clip_audio.mode(config, line, row["credit"], row["has_audio"])
                points += 2 + min(row["limit"] / fps, 4) * 0.6
                if sound == "speech":
                    start, end = credit["window"]
                    length = math.floor((end - start) * fps + 1e-6)
                    if (end - start) * fps > row["limit"] + 1:
                        raise CoverageError(
                            f"Speech crosses a detected cut in {row['asset']}. Review its interval."
                        )
                    if (
                        not reason
                        and not bound
                        and row["offset"] == start
                        and fps * 0.75 <= length <= min(row["limit"], fps * 5)
                        and not used_ranges.get(row["asset"])
                    ):
                        speech.append((points, row, length))
                    continue
                if sound != "mute":
                    points += 6
                if tags & MOTION_WORDS:
                    points += 8
                if len(cue_words) >= 2:
                    points += min(24, len(cue_words) * 6)
            if credit.get("cue"):
                points += 100
            if credit.get("window"):
                points += 30
            if trailer:
                points += 25 if exact else 8
            ranked.append((points, row))
        shots = []
        covered = set()
        targets = plan.get("characters", [])
        pause = scene.get("pause")
        if estimate and speech:
            _, row, length = max(speech, key=lambda option: option[0])
            pause = scene["pause"] = {
                "asset": row["asset"],
                "offset": row["offset"],
                "frames": length,
            }
        if pause and not estimate:
            left -= pause["frames"]
            if left <= 0:
                raise CoverageError("No time for narration before speech.")
        while left > 0 or pause:
            if left == 0:
                selected = next(
                    (
                        r
                        for _, r, n in speech
                        if pause == {"asset": r["asset"], "offset": r["offset"], "frames": n}
                    ),
                    None,
                )
                if not selected:
                    raise CoverageError("Reviewed speech changed. Restart narration.")
                ranked = [(0, selected | {"limit": pause["frames"]})]
                left = pause["frames"]
                pause = None
            choices = []
            for points, row in ranked:
                trailer = trailers.is_trailer(row["credit"])
                if (shots and trailer) or (not shots and bound and not trailer):
                    continue
                if row["credit"].get("kind") == "promo" and (
                    shots or used_ranges.get(row["asset"]) or left < fps
                ):
                    continue
                key = (row["asset"], row["offset"])
                if uses[key] >= (1 if row["limit"] is not None else 2):
                    continue
                if row["limit"] is not None:
                    first = row["offset"]
                    last = first + min(left, row["limit"]) / fps
                    if moments.overlaps(used_ranges.get(row["asset"], []), first, last):
                        continue
                    if (
                        previous
                        and previous[0] == row["asset"]
                        and (previous[1] == row["cut"] or abs(previous[2] - first) < 0.1)
                    ):
                        continue
                elif previous and previous[0] == row["asset"]:
                    continue
                choices.append((points - 10 * uses[key], row))
            if reason and not shots:
                choices = [pair for pair in choices if trailers.is_trailer(pair[1]["credit"])]
            if not choices:
                gaps.append(
                    {
                        "scene": i + 1,
                        "work": name,
                        "missing_seconds": round(left / fps, 2),
                        "moment": required,
                        "trailer_review": reason if not shots else None,
                        "choices": plan["choices"],
                    }
                )
                break
            reviews = [pair for pair in choices if trailers.is_trailer(pair[1]["credit"])]
            if reviews:
                score, row = max(reviews, key=lambda pair: pair[0])
                length = row["limit"]
            else:
                pinned = [pair for pair in choices if pair[1]["credit"].get("cue") or required]
                if pinned or resting:
                    score, row = max(pinned or choices, key=lambda pair: pair[0])
                    length = min(left, row["limit"] or left)
                else:
                    score, row, length, _ = characters.choose(choices, plan, left, fps, covered)
            if (
                not resting
                and not targets
                and not required
                and not row["credit"].get("cue")
                and not row["limit"]
                and left >= 2 * hold
                and abundance[name] >= needed[name] * 2
                and len(choices) > 1
            ):
                length = min(max(7 * fps, hold), (left + 1) // 2)
            # Avoid a flash of another shot just to fill the last few frames.
            if 0 < left - length < fps and length >= 2 * fps and not reviews:
                length -= fps - (left - length)
            end = row["offset"] + length / fps
            previous = (row["asset"], row.get("cut"), end)
            uses[row["asset"], row["offset"]] += 1
            shot = {
                "asset": row["asset"],
                "credit": row["credit"],
                "frames": length,
                "offset": row["offset"],
                "work": name,
                "score": round(score, 2),
                "transition": scene["transition"] if not shots else "cut",
                "motion": scene["motion"],
            }
            if (
                not resting
                and not row["limit"]
                and not shots
                and i
                and i % 3 == 0
                and length >= 3 * fps
            ):
                shot["transition"] = "fade"
            if trailers.is_trailer(row["credit"]):
                key = row["credit"]["source"], row["credit"]["edition"]
                if key not in credited:
                    shot["source_label"] = trailers.source_label(row["credit"])
                    credited.add(key)
                shot["purpose"] = reason
                since_trailer = 0
            else:
                since_trailer += length
            if row["limit"]:
                used_ranges.setdefault(row["asset"], []).append((row["offset"], end))
                shot.update(
                    cut=row["cut"],
                    cut_end=row["cut_end"],
                    clip_audio="mute"
                    if trailers.is_trailer(row["credit"]) or bound
                    else clip_audio.mode(config, line, row["credit"], row["has_audio"]),
                )
                clip_log.append(
                    {
                        "scene": i + 1,
                        "text": line,
                        "asset": row["asset"],
                        "source_start": round(row["credit"].get("source_window", [0])[0] + row["offset"], 6),
                        "source_end": round(row["credit"].get("source_window", [0])[0] + end, 4),
                        "sound": shot["clip_audio"],
                        "source_cut": row["cut"],
                        "target_score": row.get("target_score"),
                        "subtitle_match": sorted(tags & row["cue_terms"]),
                        "start": round(scene.get("start", 0) + sum(s["frames"] for s in shots) / fps, 4),
                    }
                )
            if targets:
                frame = characters.evidence(
                    row, name, [n for n in targets if n not in covered] or targets, length, fps
                )
                shot["evidence"] = frame
                covered.update(frame)
            shots.append(shot)
            left -= length
        if targets:
            together = any(set(targets) <= set(shot["evidence"]) for shot in shots)
            missing = [n for n in targets if n not in covered]
            mode = (
                "related"
                if missing
                else "single"
                if len(targets) == 1
                else "together"
                if together
                else "separate"
            )
            matches_log.append(
                {
                    "scene": i + 1,
                    "start": scene.get("start"),
                    "work": name,
                    "text": line,
                    "requested": targets,
                    "intent": plan["intent"],
                    "result": mode,
                    "unmatched": missing,
                    "shots": [
                        {k: s[k] for k in ("asset", "offset", "frames", "evidence")} for s in shots
                    ],
                }
            )
        if shots:
            scene.update(shots=shots, asset=shots[0]["asset"], credit=shots[0]["credit"])
    if not resting:
        pair_comparisons(scenes, matches_log, fps)
    save(folder / "clips.json", {"estimated": estimate, "clips": clip_log})
    save(folder / "characters.json", {"estimated": estimate, "fps": fps, "scenes": matches_log})
    if matches_log:
        incomplete = sum(bool(m["unmatched"]) for m in matches_log)
        log(f"Character matching: {len(matches_log)} scenes, {incomplete} with incomplete evidence")
    review = {
        "analysis": sum(bool(trailers.purpose(s["text"])) for s in scenes),
        "imported": len({row["asset"] for row in rows if trailers.valid(row["credit"])}),
        "selected": sum(bool(s.get("purpose")) for scene in scenes for s in scene.get("shots", [])),
    }
    save(
        folder / "coverage.json",
        {
            "estimated": estimate,
            "gaps": gaps,
            "windows": len(rows),
            "scenes": len(scenes),
            "trailers": review,
        },
    )
    if config.get("require_trailer") and not review["selected"]:
        if not review["analysis"]:
            raise CoverageError(
                "No direct trailer critique. Add trailer observations and restart research, "
                "or edit the script and restart storyboard."
            )
        raise CoverageError(
            "No matching trailer excerpt. Import the trailer and check the reviewed interval."
        )
    if gaps:
        raise CoverageError(
            f"{len(gaps)} scenes need cleared visuals. First gap: scene {gaps[0]['scene']} · {gaps[0]['work']} · "
            f"{gaps[0].get('moment') or gaps[0].get('trailer_review') or 'missing media'}. "
            "See the source report, add matching files or clear images, then resume."
        )
    return scenes


def source(folder, config, scenes, log, estimate=False):
    report, catalog = prepare(folder, config, scenes, log)
    return allocate(folder, config, scenes, report, catalog, log, estimate)
