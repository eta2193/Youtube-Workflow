"""Editorial checks for trailer criticism. Human review is still required."""

import hashlib
import json
import re
import subprocess

import numpy as np

from . import moments
from .common import ROOT, read, save

MAX_VISUAL = 3
MAX_LINE = 2
TRAILER = re.compile(r"\b(?:trailer|teaser)\b", re.IGNORECASE)
QUOTE = re.compile(r'["“]([^"“”]+)["”]\s*[.?!]?\s*$')
DEVICES = {
    "Dialogue analysis": r"line|dialogue|wording|delivery|phrase",
    "Costume and design": r"armou?r|costume|mask|design|silhouette|helmet|wardrobe",
    "Composition": r"camera|angle|close[- ]up|framing|composition|shot|perspective|focus",
    "Light and colour": r"lighting|light|colou?r|palette|shadow|contrast",
    "Editing": r"cut|editing|edit|pacing|montage|transition",
    "Performance": r"gesture|performance|expression|pause|gaze",
    "Source comparison": r"comic|panel|adaptation|novel|original",
}
ANALYSIS = re.compile(
    r"\b(?:makes?|suggests?|implies?|turns?|frames?|contrasts?|compares?|compared|"
    r"unlike|differs?|changes?|replaces?|undercuts?|echoes?|reinforces?|emphasizes?|emphasises?|"
    r"reveals?|creates?|hides?|exaggerates?|signals?|mirrors?|reverses?|weakens?|evokes?|betrays?|"
    r"reduces?|distorts?|heightens?|conveys?|subverts?|foreshadows?|transforms?)\b",
    re.IGNORECASE,
)


def purpose(line):
    """Reject ordinary mentions, plot summary and mixed multi-sentence narration."""
    match = QUOTE.search(line)
    lead = line[: match.start()].strip() if match else line
    if (
        not TRAILER.search(lead)
        or len(lead.split()) < 7
        or not ANALYSIS.search(lead)
        or re.search(r"[.!?]\s+\w", lead)
    ):
        return None
    for label, pattern in DEVICES.items():
        found = re.search(rf"\b(?:{pattern})s?\b", lead, re.IGNORECASE)
        if found:
            return f"{label} · {found.group().lower()}"
    return None


def is_trailer(credit):
    return str(credit.get("kind", "")).casefold() in {"trailer", "teaser"} or any(
        TRAILER.search(str(tag)) for tag in credit.get("tags", [])
    )


def valid(credit):
    from .broll import cleared

    return (
        is_trailer(credit)
        and credit.get("approved") is True
        and cleared(credit)
        and all(str(credit.get(k) or "").strip() for k in ("work", "edition", "studio", "source"))
    )


def source_label(credit):
    return f"Source: {credit['work']} {credit['edition']} — {credit['studio']}"


def attribution(credit):
    line = f"{source_label(credit)} · {credit['source']} · {credit['license']}"
    if credit.get("author"):
        line += " · " + credit["author"]
    if credit.get("link"):
        line += " · " + credit["link"]
    return line


def words(line):
    return re.findall(r"\w+", line.casefold())


def dialogue(config, scene, shot):
    from .broll import cleared

    credit = shot.get("credit", {})
    audio = credit.get("audio") or {}
    match = QUOTE.search(scene["text"])
    if (
        config.get("clip_audio") != "auto"
        or not match
        or not valid(credit)
        or not (purpose(scene["text"]) or "").startswith("Dialogue analysis")
        or audio.get("kind") != "dialogue"
        or not cleared(audio)
        or not all(audio.get(key) is True for key in ("music_free", "approved", "dialogue_only"))
    ):
        return None
    path = ROOT / shot["asset"]
    cues = moments.subtitles(path)
    for start, end, text in cues:
        if (
            abs(start - shot["offset"]) <= 0.001
            and 0.3 <= end - start <= MAX_LINE
            and end <= shot["cut_end"] + 0.001
            and len(words(text)) >= 2
            and words(text) == words(match[1])
            and sum(x < end and y > start for x, y, _ in cues) == 1
        ):
            return {
                "asset": shot["asset"],
                "start": start,
                "end": end,
                "quote": match[1],
                "lead": scene["text"][: match.start()].strip(),
                "license": audio["license"],
            }
    return None


def extract_line(cue, rate):
    """Decode only the approved interval, with short edge fades and no audio bed."""
    length = cue["end"] - cue["start"]
    if not 0.3 <= length <= MAX_LINE:
        raise ValueError("Invalid dialogue interval")
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(cue["start"]),
            "-t",
            str(length),
            "-i",
            str(ROOT / cue["asset"]),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(rate),
            "-af",
            f"afade=t=in:d=0.012,afade=t=out:st={length - 0.02}:d=0.02",
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    pcm = np.frombuffer(result.stdout, "<f4")[: round(length * rate)]
    if len(pcm) < (length - 0.05) * rate or not np.isfinite(pcm).all() or np.std(pcm) < 0.001:
        raise ValueError("Silent or incomplete trailer dialogue. Mute clips and retry narration.")
    return (pcm * (0.78 / np.abs(pcm).max()) * 32767).astype("<i2").tobytes()


def spans(scene):
    cue = scene.get("dialogue")
    if not cue:
        return [scene]
    scale = (scene["end"] - scene["start"]) / scene["samples"]
    start = scene["start"] + scene["quote_start"] * scale
    return [
        {"start": scene["start"], "end": start, "text": cue["lead"]},
        {"start": start, "end": scene["end"], "text": f"“{cue['quote']}”"},
    ]


def audit(config, scenes):
    """Rebuild the audit from actual frame counts, independent of scouting estimates."""
    fps = config["fps"]
    seen = set()
    last = -fps
    frame = 0
    rows = []
    for number, scene in enumerate(scenes, 1):
        cue = scene.get("dialogue")
        matched = False
        for index, shot in enumerate(scene.get("shots", [scene])):
            start = frame
            frame += shot["frames"]
            credit = shot.get("credit", {})
            if not is_trailer(credit):
                continue
            reason = purpose(scene["text"])
            if (
                not valid(credit)
                or not reason
                or index
                or shot.get("purpose") != reason
                or shot.get("work") != credit["work"]
                or shot.get("clip_audio") != "mute"
                or "offset" not in shot
                or start - last < fps
                or scene["frames"] - shot["frames"] < fps
                or not fps <= shot["frames"] <= MAX_VISUAL * fps
            ):
                raise ValueError(f"Invalid trailer review at scene {number}. Restart at narration.")
            last = frame
            key = credit["source"], credit["edition"]
            label = source_label(credit) if key not in seen else None
            if shot.get("source_label") != label:
                raise ValueError("Missing or stale first-use trailer credit")
            seen.add(key)
            if cue:
                if (
                    dialogue(config, scene, shot) != cue
                    or not 0 < scene["quote_start"] < scene["quote_end"] <= scene["samples"]
                ):
                    raise ValueError("Unverified trailer dialogue. Restart at narration.")
                matched = True
            talk = spans(scene)[0]
            if start / fps < talk["start"] - 0.001 or frame / fps > talk["end"] + 0.001:
                raise ValueError("Trailer outside its commentary")
            row = {
                "scene": number,
                "start": start / fps,
                "end": frame / fps,
                "purpose": reason,
                "analysis": talk["text"],
                "source": attribution(credit),
                "asset": shot["asset"],
                "in": credit.get("source_window", [0])[0] + shot["offset"],
                "out": credit.get("source_window", [0])[0] + shot["offset"] + shot["frames"] / fps,
                "on_screen_credit": label,
                "audio": "muted",
            }
            if cue:
                row.update(
                    audio="isolated dialogue",
                    line=cue["quote"],
                    line_start=talk["end"],
                    line_end=scene["start"]
                    + scene["quote_end"] * (scene["end"] - scene["start"]) / scene["samples"],
                    line_in=cue["start"],
                    line_out=cue["end"],
                    audio_license=cue["license"],
                )
            rows.append(row)
        if cue and not matched:
            raise ValueError("Dialogue lost its matching trailer shot. Restart at narration.")
    return rows


def write_log(folder, rows, sha):
    from .render import stamp

    data = {"video_sha256": sha, "clips": rows}
    save(folder / "trailer-audit.json", data)
    lines = ["Trailer review log", f"Video SHA-256 {sha}", ""]
    for r in rows:
        lines.extend(
            [
                f"{stamp(r['start'])} – {stamp(r['end'])} · Scene {r['scene']} · {r['purpose']}",
                r["analysis"],
                r["source"],
                f"{r['asset']} · {r['in']:.3f}–{r['out']:.3f}s · Picture track muted",
            ]
        )
        if "line" in r:
            lines.extend(
                [
                    f"{stamp(r['line_start'])} – {stamp(r['line_end'])} · Dialogue · “{r['line']}”",
                    f"Audio source {r['line_in']:.3f}–{r['line_out']:.3f}s · {r['audio_license']}",
                ]
            )
        lines.append("")
    (folder / "trailer-audit.txt").write_text("\n".join(lines), encoding="utf-8")
    return fingerprint(data)


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def credit_card(path, text, width, height):
    """Rasterize the title as text, never as an FFmpeg filter expression."""
    import textwrap

    from PIL import Image, ImageDraw

    from .assets import font

    size = max(14, round(height * 0.035))
    face = font(size, True)
    pad = round(size * 0.65)
    available = width - 4 * pad
    count = max(10, int(available / size * 1.7))
    while count >= 5:
        lines = textwrap.wrap(text, count)
        if max(face.getlength(s) for s in lines) <= available:
            break
        count -= 1
    if len(lines) > 4 or count < 5:
        raise ValueError("Shorten the on-screen trailer credit to fit four lines.")
    box = Image.new(
        "RGBA",
        (
            round(max(face.getlength(s) for s in lines)) + pad * 2,
            int(size * 1.35 * len(lines)) + pad * 2,
        ),
        (10, 18, 28, 222),
    )
    draw = ImageDraw.Draw(box)
    for i, line in enumerate(lines):
        draw.text((pad, pad + int(i * size * 1.35)), line, font=face, fill="white")
    box.save(path)


def verify_review(folder, quality):
    """Tie the acknowledgement to the exact preview, source intervals and commentary."""
    data = read(folder / "trailer-audit.json")
    if quality.get("trailer_review") != fingerprint(data) or data["video_sha256"] != quality["sha256"]:
        raise ValueError("Trailer review changed. Restart quality.")
    if data["clips"] != audit(read(folder / "config.json"), read(folder / "assets.json")):
        raise ValueError("Trailer plan changed. Restart at assets.")
    return data
