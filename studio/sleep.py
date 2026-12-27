"""Bedtime writing, visual grouping and sentence-level Supertonic timing."""

import hashlib
import wave

import numpy as np

from . import fast_voice, music_library, narration, voices
from .common import save


def enabled(config):
    return config.get("preset") == "sleep"


def configure(config):
    c = dict(config)
    if enabled(c):
        if c["sleep_music"] not in {"ambient", "off"}:
            _, c["music_record"] = music_library.select(c["sleep_music"])
        c.update(
            voice="supertonic-m1",
            wpm=c["sleep_wpm"],
            still_seconds=c["sleep_hold"],
            clip_audio="mute",
            stock_video=False,
            video_search=False,
            social_search=False,
        )
    return c


def validate(c):
    if c.get("preset", "standard") not in {"standard", "sleep"}:
        raise ValueError("Unknown production preset")
    if not enabled(c):
        return
    if c["visual"] not in ("Sourced", "Library") or c.get("require_trailer"):
        raise ValueError("Sleep documentaries use cleared stills in Sourced or Library mode.")
    if c["voice"] != "supertonic-m1" or c["clip_audio"] != "mute":
        raise ValueError("Sleep documentaries use M1 and muted source material.")
    if c["sleep_music"] not in {"ambient", "off"} and not c.get("music_record"):
        raise ValueError("Missing approved music record.")
    for key, lo, hi in (
        ("sleep_wpm", 100, 135),
        ("sleep_speed", 0.75, 0.95),
        ("sleep_sentence_pause", 0.4, 1.3),
        ("sleep_paragraph_pause", 1.4, 2.2),
        ("sleep_hold", 45, 120),
        ("sleep_late_hold", 90, 180),
        ("sleep_dissolve", 3, 5),
        ("sleep_music_gap", 15, 32),
    ):
        if not lo <= c[key] <= hi:
            raise ValueError(f"{key} must be between {lo} and {hi}")


def storyboard(config, chapters):
    """One picture per group of sentences. Balance the last group to avoid a short cut."""
    from .storyboard import sentences

    scenes = []
    elapsed = 0
    for chapter_id, chapter in enumerate(chapters):
        lines = []
        for p in chapter["passages"]:
            for line in sentences(p["text"]):
                lines.append(
                    {"text": line, "sources": p["sources"], "pause": config["sleep_sentence_pause"]}
                )
            if lines:
                lines[-1]["pause"] = config["sleep_paragraph_pause"]
        if not lines:
            continue
        lines[-1]["pause"] = min(2.35, config["sleep_paragraph_pause"] + 0.35)
        remaining = sum(len(s["text"].split()) for s in lines)
        while lines:
            hold = config["sleep_hold"] if elapsed < 600 else config["sleep_late_hold"]
            groups = max(1, round(remaining * 60 / (hold * config["wpm"])))
            target = remaining / groups
            count = words = 0
            for line in lines:
                n = len(line["text"].split())
                if count and words + n / 2 > target:
                    break
                count += 1
                words += n
            block, lines = lines[:count], lines[count:]
            remaining -= words
            elapsed += words * 60 / config["wpm"]
            scenes.append(
                {
                    "title": chapter["title"],
                    "chapter": chapter_id,
                    "lines": block,
                    "text": " ".join(x["text"] for x in block),
                    "sources": sorted({source for x in block for source in x["sources"]}),
                    "transition": "dissolve" if scenes else "fade",
                    "motion": "hold",
                    "prompt": chapter["title"] + ". " + block[0]["text"],
                }
            )
    if not scenes:
        raise ValueError("The script is empty")
    return scenes


def timing(config, scenes, tts):
    """Reserve room for pauses, then gently adapt synthesis speed within a narrow band."""
    speech = gaps = internal = 0
    for scene in scenes:
        for line in scene["lines"]:
            seconds, pause = tts.predicted_seconds(line["text"])
            speech += seconds
            internal += pause
            gaps += line["pause"]
    target = config["minutes"] * 60
    preferred = config["sleep_speed"]
    natural = speech / preferred + internal + gaps
    speed = round(
        float(
            np.clip(
                speech / max(1, target - gaps - internal),
                max(0.72, preferred - 0.07),
                min(1, preferred + 0.07),
            )
        ),
        4,
    )
    scale = float(np.clip((target - speech / speed - internal) / gaps, 0.8, 1.15))
    estimate = speech / speed + internal + gaps * scale
    if abs(estimate / target - 1) > 0.03:
        raise narration.TimingError(natural, target, config["wpm"])
    return speed, scale


def record(path, lines, tts, rate, speed, scale):
    temp = path.with_suffix(".tmp")
    with wave.open(str(temp), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        for line in lines:
            result = tts.generate(line["text"], speed=speed)
            audio = np.asarray(result.samples, dtype=np.float32)
            if (
                result.sample_rate != rate
                or not audio.size
                or not np.isfinite(audio).all()
                or np.std(audio) < 0.001
            ):
                raise ValueError("Silent or damaged sleep narration")
            # Match sentence RMS while reserving headroom for plosives.
            audio *= min(0.09 / np.std(audio), 0.87 / np.abs(audio).max())
            out.writeframesraw((audio * 32767).astype("<i2").tobytes())
            out.writeframesraw(bytes(2 * round(rate * line["pause"] * scale)))
    temp.replace(path)


def narrate(folder, config, scenes, log):
    rate = voices.SAMPLE_RATES[config["voice"]]
    tts = voices.speaker(config["voice"])
    speed, scale = timing(config, scenes, tts)
    log(f"Sleep narration · M1 speed {speed:.3f} · pause multiplier {scale:.3f}")
    cache = folder / "speech"
    cache.mkdir(exist_ok=True)
    total = 0
    for i, scene in enumerate(scenes):
        settings = ("sleep-v1", config["voice"], fast_voice.REVISION, speed, scale, scene["lines"])
        key = hashlib.sha256(repr(settings).encode()).hexdigest()
        path = cache / (key + ".wav")
        try:
            frames = narration.inspect_audio(path, rate, check_gaps=True)
        except (OSError, EOFError, wave.Error, ValueError):
            record(path, scene["lines"], tts, rate, speed, scale)
            frames = narration.inspect_audio(path, rate, check_gaps=True)
        scene.update(audio=str(path.relative_to(folder)), samples=frames)
        total += frames
        log(f"Sleep narration {i + 1}/{len(scenes)}")
    target = config["minutes"] * 60
    tempo = total / rate / target
    if abs(tempo - 1) > 0.03:
        raise narration.TimingError(total / rate, target, config["wpm"])
    save(
        folder / "sleep-timing.json",
        {
            "speed": speed,
            "pause_scale": scale,
            "tempo": tempo,
            "wpm": round(sum(len(s["text"].split()) for s in scenes) / config["minutes"], 1),
            "backgrounds": len(scenes),
        },
    )
    return narration.align(config, scenes, total, rate, log)
