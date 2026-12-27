"""Resolve and allocate cleared media independently of narration timing."""

import math
from collections import Counter

import numpy as np
import requests

from . import assets, characters, scout, vision
from .common import ROOT, read, save
from .render import probe

MODES = ("Sourced", "Library")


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
    inventory = assets.inventory()
    catalog = [(p, m) for p, m in inventory if cleared(m)]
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
        candidates.sort(key=lambda c: c["id"] not in priority)
        for c in candidates:
            if count >= max(6, 2 * wanted[name]) and c["id"] not in priority:
                break
            try:
                path = scout.acquire(config, c, assets.LIBRARY)
                meta = read(path.with_suffix(".jpg.json"))
                if not cleared(meta):
                    continue
                catalog.append((path, meta))
                count += 1
            except (ValueError, requests.RequestException, OSError) as e:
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
        vectors = regions = None
        detailed = bool(detailed_works.intersection(works))
        if model:
            try:
                if detailed:
                    regions = model.index(path, video, detailed=True)
                    vectors = np.stack(
                        [
                            vision.normalized(regions[i : i + 5, 0].mean(axis=0))
                            for i in range(0, len(regions), 5)
                        ]
                    )
                else:
                    vectors = model.index(path, video)
            except (OSError, RuntimeError, ValueError) as exc:
                log(f"Could not index {path.name}: {exc}")
                continue
        duration = 0
        if video:
            info = probe(path)
            stream = next(t for t in info["streams"] if t["codec_type"] == "video")
            duration = float(stream.get("duration") or info["format"]["duration"])
        for i in range(math.ceil(duration / 5) if video else 1):
            remaining = duration - 5 * i
            if video and remaining < 0.5:
                continue
            rows.append(
                {
                    "asset": path.relative_to(ROOT).as_posix(),
                    "credit": meta,
                    "works": works,
                    "tags": scout.words(" ".join(meta["tags"]) + " " + path.stem),
                    "offset": i * 5,
                    "regions": regions[i * 5 : i * 5 + 5] if regions is not None else None,
                    "vector": vectors[min(i, len(vectors) - 1)] if vectors is not None else None,
                    "limit": math.floor(min(remaining, 5) * config["fps"]) if video else None,
                }
            )
    characters.identify(model, rows, report, config)
    return model, rows


def allocate(folder, config, scenes, report, catalog, log, estimate=False):
    model, rows = build_index(report, catalog, config, log)
    matrix = np.stack([row["vector"] for row in rows]) if model and rows else None
    previous = None
    abundance = Counter(w for row in rows if row["limit"] is None for w in row["works"])
    needed = Counter(p["work"] for p in report["plan"])
    uses = Counter()
    gaps = []
    matches_log = []
    fps = config["fps"]
    for i, (scene, plan) in enumerate(zip(scenes, report["plan"], strict=True)):
        name = plan["work"]
        item = next(w for w in report["works"] if w["name"] == name)
        line = scene["text"]
        tags = scout.words(line)
        semantic = matrix @ model.query(f"{name}. {line}") if matrix is not None else None
        ranked = []
        for j, row in enumerate(rows):
            if name not in row["works"]:
                continue
            if scout.conflicts(item, line, " ".join(row["credit"]["tags"])):
                continue
            similarity = float(semantic[j]) if semantic is not None else 0
            has_character = any(
                set(sample).intersection(plan.get("characters", []))
                for sample in row.get("evidence", {}).get(name, [])
            )
            if not has_character and semantic is not None and similarity < config.get("clip_min", 0.17):
                continue
            points = similarity * 100 + min(6, len(tags & row["tags"])) * 2.5
            for group in item.get("distinctions", []):
                if tags & row["tags"] & set(group):
                    points += 15
            if row["credit"].get("candidate") in plan["choices"]:
                points += 2
            if row["limit"] and tags & {"trailer", "clip", "footage"}:
                points += 8
            ranked.append((points, row))
        left = scene.get("frames", round(fps * 60 * len(line.split()) / config["wpm"]))
        shots = []
        covered = set()
        targets = plan.get("characters", [])
        while left > 0:
            choices = []
            for points, row in ranked:
                key = (row["asset"], row["offset"])
                if row["asset"] == previous or uses[key] >= (1 if row["limit"] is not None else 2):
                    continue
                if row["limit"] == 0:
                    continue
                choices.append((points - 10 * uses[key], row))
            if not choices:
                gaps.append(
                    {
                        "scene": i + 1,
                        "work": name,
                        "missing_seconds": round(left / fps, 2),
                        "choices": plan["choices"],
                    }
                )
                break
            score, row, length, _ = characters.choose(choices, plan, left, fps, covered)
            if (
                not targets
                and not row["limit"]
                and left > 7 * fps
                and abundance[name] >= needed[name] * 2
                and len(choices) > 1
            ):
                length = min(7 * fps, (left + 1) // 2)
            # Avoid a flash of another shot just to fill the last few frames.
            if not targets and 0 < left - length < fps and length >= 2 * fps:
                length -= fps - (left - length)
            previous = row["asset"]
            uses[previous, row["offset"]] += 1
            shot = {
                "asset": previous,
                "credit": row["credit"],
                "frames": length,
                "offset": row["offset"],
                "work": name,
                "score": round(score, 2),
                "transition": scene["transition"] if not shots else "cut",
                "motion": scene["motion"],
            }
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
    save(folder / "characters.json", {"estimated": estimate, "fps": fps, "scenes": matches_log})
    if matches_log:
        incomplete = sum(bool(m["unmatched"]) for m in matches_log)
        log(f"Character matching: {len(matches_log)} scenes, {incomplete} with incomplete evidence")
    save(
        folder / "coverage.json",
        {"estimated": estimate, "gaps": gaps, "windows": len(rows), "scenes": len(scenes)},
    )
    if gaps:
        raise CoverageError(
            f"{len(gaps)} scenes need cleared visuals. First gap: scene {gaps[0]['scene']} · {gaps[0]['work']}. See the source report, add matching files or clear images, then resume."
        )
    return scenes


def source(folder, config, scenes, log, estimate=False):
    report, catalog = prepare(folder, config, scenes, log)
    return allocate(folder, config, scenes, report, catalog, log, estimate)
