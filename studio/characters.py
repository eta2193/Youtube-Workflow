"""Character cues for the shot planner. Evidence is scoped to one work and one frame."""

import re

import numpy as np

from .vision import normalized

COMPARE = re.compile(
    r"\b(unlike|versus|vs|compared|comparison|contrast|different|whereas|while|then|instead|opposite|"
    r"but|on the other hand|rather than|separately)\b",
    re.IGNORECASE,
)
INTERACT = re.compile(
    r"\b(together|meet\w*|met|face[sd]?|confront\w*|fight\w*|fought|battle[sd]?|argu\w*|"
    r"talk\w*|alongside|side by side|rival\w*|team\w*|both|between)\b",
    re.IGNORECASE,
)


def mentions(cast, text):
    hits = []
    for name, info in cast.items():
        for alias in [name, *info.get("aliases", [])]:
            if not isinstance(alias, str) or not alias.strip():
                continue
            match = re.search(r"(?<!\w)" + re.escape(alias.strip()) + r"(?!\w)", text, re.IGNORECASE)
            if match:
                hits.append((match.start(), -len(alias), name))
    names = []
    end = 0
    for pos, negative, name in sorted(hits):
        if pos >= end:
            end = pos - negative
            if name not in names:
                names.append(name)
    return names


def intent(cast, text):
    names = mentions(cast, text)
    if len(names) < 2:
        mode = "single" if names else "context"
    elif COMPARE.search(text) or (
        not INTERACT.search(text)
        and re.search(r"[.!?]\s+[A-Z]", text.replace("Mr. ", "Mr ").replace("Dr. ", "Dr "))
    ):
        mode = "sequence"
    else:
        mode = "together"
    return {"characters": names, "intent": mode}


def annotated(row, cast):
    """An episode synopsis, title, tags or collection cannot assert who is on screen."""
    meta = row["credit"]
    if row["limit"] is None or (
        (meta.get("window") or meta.get("kind") == "promo") and "characters" in meta
    ):
        labels = meta.get("characters")
    else:
        labels = meta.get("character_windows", {}).get(str(row.get("anchor", row["offset"])))
    if labels is None:
        return None
    if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
        raise ValueError("Character annotations must be a list of names")
    return list(dict.fromkeys(n for label in labels for n in mentions(cast, label)))


def classify(frames, names, prompts, references, threshold):
    """Compare center/full and two side crops independently. Never pool identities over time."""
    text_scores = frames @ prompts.T
    guesses = []
    for frame, scores in zip(frames, text_scores, strict=True):
        candidates = []
        for region, values in zip(frame, scores, strict=True):
            # A known solo reference has precedence over the weaker text similarity.
            matches = [(float(np.max(refs @ region)), name) for name, refs in references.items()]
            matches.sort(reverse=True)
            if (
                matches
                and matches[0][0] >= 0.82
                and (len(matches) == 1 or matches[0][0] - matches[1][0] >= 0.04)
            ):
                candidates.append((matches[0][1], "reference"))
                continue
            best = int(values.argmax())
            if values[best] >= threshold and (
                len(names) == 1 or values[best] - np.partition(values, -2)[-2] >= 0.025
            ):
                candidates.append((names[best], "visual"))
            else:
                candidates.append(None)
        full, left, right = candidates
        # A two-person hypothesis needs distinct spatial evidence in the same sample.
        if left and right and left[0] != right[0]:
            guesses.append(dict([left, right]))
        else:
            hit = full or left or right
            guesses.append(dict([hit]) if hit else {})
    return guesses


def identify(model, rows, report, config):
    for item in report["works"]:
        cast = item.get("cast", {})
        if not cast or not any(
            plan.get("characters") and plan["work"] == item["name"] for plan in report["plan"]
        ):
            continue
        group = [row for row in rows if item["name"] in row["works"]]
        references = {}
        unknown = []
        for row in group:
            known = annotated(row, cast)
            if known is None:
                unknown.append(row)
                continue
            row["annotated"] = True
            row.setdefault("evidence", {})[item["name"]] = [dict.fromkeys(known, "annotated")]
            if model and len(known) == 1 and row["limit"] is None:
                references.setdefault(known[0], []).append(row["vector"])
        if not model or not unknown:
            continue
        references = {name: np.stack(vectors) for name, vectors in references.items()}
        prompts = np.stack(
            [
                normalized(
                    np.mean(
                        [
                            model.query(prefix + " " + info.get("visual", name))
                            for prefix in ("a shot of", "a photo of a", "a close up of a")
                        ],
                        axis=0,
                    )
                )
                for name, info in cast.items()
            ]
        )
        for row in unknown:
            # For comparisons, prefer subjects that stand out across the frame.
            scores = row["regions"] @ prompts.T
            names = list(cast)
            if len(names) > 1:
                margins = {}
                for index, name in enumerate(names):
                    other = np.delete(scores, index, axis=-1).max(axis=-1)
                    margins[name] = (scores[:, :, index] - other).mean(axis=-1)
                row.setdefault("isolation", {})[item["name"]] = margins
            row.setdefault("evidence", {})[item["name"]] = classify(
                row["regions"], list(cast), prompts, references, config.get("character_min", 0.25)
            )


def evidence(row, work, names, frames, fps):
    samples = row.get("evidence", {}).get(work, [])
    # A shortened edit cannot claim a later appearance.
    times = row.get("sample_times")
    shown = (
        [s for s, t in zip(samples, times) if t < frames / fps]
        if times is not None and not row.get("annotated")
        else samples[: max(1, frames // fps)]
    )

    def strength(sample):
        return sum(
            {"annotated": 4, "reference": 2, "visual": 1}[sample[n]] for n in names if n in sample
        )

    return max(shown, key=strength, default={})


def choose(choices, plan, left, fps, covered):
    """Prefer a shared frame for interaction, or allocate ordered shots to each speaker."""
    names = plan.get("characters", [])
    if not names:
        points, row = max(choices, key=lambda c: c[0])
        return points, row, min(left, row["limit"] or left), {}
    missing = [n for n in names if n not in covered]
    target = missing or names
    sequence = plan["intent"] == "sequence"
    candidates = []
    for points, row in choices:
        length = min(left, row["limit"] or left)
        frame = evidence(row, plan["work"], target, length, fps)
        together = all(n in frame for n in target)
        if (
            set(frame).intersection(missing)
            and len(missing) > 1
            and (sequence or not together)
            and left >= len(missing)
            and any(
                (other["asset"], other.get("cut")) != (row["asset"], row.get("cut"))
                for _, other in choices
            )
        ):
            length = min(length, left // len(missing))
            frame = evidence(row, plan["work"], target, length, fps)
        hits = [n for n in target if n in frame]
        confidence = sum({"annotated": 3, "reference": 2, "visual": 1}[frame[n]] for n in hits)
        if sequence and missing:
            # A solo shot of the next named character beats a group shot.
            priority = (target[0] in hits, len(frame) == 1 and bool(hits), len(hits))
        else:
            priority = (len(hits), target[0] in hits, len(frame) == 1 and len(names) == 1)
        if sequence and missing:
            margins = row.get("isolation", {}).get(plan["work"], {}).get(target[0])
            if margins is not None and len(margins):
                # Favor the named subject over the other cast members, then use the line as a tiebreaker.
                separation = float(margins[: max(1, length // fps)].mean())
                points = 100 * separation + 0.15 * points
        candidates.append(((*priority, confidence, points), points, row, length, frame))
    return max(candidates, key=lambda c: c[0])[1:]
