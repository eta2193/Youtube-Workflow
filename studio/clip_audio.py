"""Select and mix only explicitly cleared, music-free speech, location sound or effects."""

import re
import subprocess
import wave

import numpy as np

from .common import ROOT

LISTEN = re.compile(
    r"\b(listen|hear|heard|sound|sounds|noise|roar|rumble|crash|echo|thunder)\b", re.IGNORECASE
)
MUTE = re.compile(
    r"\b(silent|silence|silently|muted?|no sound|without sound|inaudible|can.t hear|cannot hear|don.t listen|do not listen)\b",
    re.IGNORECASE,
)
RATE = 48000


def mode(config, line, credit, has_audio):
    from .broll import cleared, matches_cue
    from .trailers import is_trailer

    audio = credit.get("audio")
    if (
        is_trailer(credit)
        or not has_audio
        or config.get("clip_audio") != "auto"
        or not isinstance(audio, dict)
        or audio.get("approved") is not True
        or audio.get("music_free") is not True
        or audio.get("kind") not in ("effects", "ambience", "speech")
        or not cleared(audio)
        or not cleared(credit)
        or MUTE.search(line)
    ):
        return "mute"
    if audio["kind"] == "speech":
        if (
            audio.get("speech_only") is True
            and credit.get("approved") is True
            and not credit.get("unverified")
            and credit.get("window")
            and credit.get("cue")
            and matches_cue(line, credit["cue"])
        ):
            return "speech"
        return "mute"
    return audio["kind"] if LISTEN.search(line) else "mute"


def audible(shots):
    return any(s.get("clip_audio", "mute") != "mute" for s in shots)


def bed(folder, config, scenes):
    """Write a sparse mono PCM track on the final frame clock, one excerpt in memory."""
    fps = config["fps"]
    path = folder / "effects.pcm"
    frame = 0
    with path.open("wb") as out:
        for scene in scenes:
            for shot in scene.get("shots", [scene]):
                start = round(frame * RATE / fps)
                frame += shot["frames"]
                if not audible([shot]):
                    continue
                if mode(config, scene["text"], shot["credit"], True) != shot["clip_audio"]:
                    raise ValueError("Clip audio is not cleared for this scene. Retry assets.")
                seconds = shot["frames"] / fps
                if not 0 < seconds <= 5 or shot["offset"] < 0:
                    raise ValueError("Invalid sound excerpt")
                length = round(frame * RATE / fps) - start
                speech = shot["clip_audio"] == "speech"
                if speech:
                    validate_pause(scene, shot, fps)
                target = "I=-17:TP=-2" if speech else "I=-28:TP=-8"
                fade = 0.015 if speech else min(0.12, seconds / 3)
                result = subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-ss",
                        str(shot["offset"]),
                        "-t",
                        str(seconds),
                        "-i",
                        str(ROOT / shot["asset"]),
                        "-map",
                        "0:a:0",
                        "-vn",
                        "-ac",
                        "1",
                        "-ar",
                        str(RATE),
                        "-af",
                        f"loudnorm={target}:LRA=7,afade=t=in:d={fade},afade=t=out:st={seconds - fade}:d={fade}",
                        "-f",
                        "s16le",
                        "-",
                    ],
                    capture_output=True,
                    check=False,
                )
                if result.returncode:
                    raise RuntimeError(
                        "FFmpeg clip audio: " + result.stderr.decode(errors="replace")[-500:]
                    )
                if len(result.stdout) < max(2, (length - RATE // 10) * 2):
                    raise ValueError(f"Truncated sound excerpt in {shot['asset']}")
                if speech and np.std(np.frombuffer(result.stdout, dtype="<i2")) < 30:
                    raise ValueError("Silent speech excerpt. Check the selected interval.")
                out.seek(start * 2)
                out.write(result.stdout[: length * 2])
        out.truncate(round(frame * RATE / fps) * 2)
    return path


def validate_pause(scene, shot, fps):
    start, end = shot["credit"]["window"]
    if (
        scene["shots"][-1] is not shot
        or shot["offset"] != start
        or not -1e-6 <= (end - start) * fps - shot["frames"] < 1.00001
        or scene.get("pause") != {"asset": shot["asset"], "offset": start, "frames": shot["frames"]}
        or scene.get("dialogue")
    ):
        raise ValueError("Speech no longer matches its reserved frames. Retry narration.")


def timed_speech(source, scene, fps, rate):
    """Fit only this narrator passage to its own frames. Never stretch source speech."""
    pause = scene.get("pause", {})
    count = round(scene["end"] * rate) - round(scene["start"] * rate)
    silent = round(pause.get("frames", 0) * rate / fps)
    active = count - silent
    if active <= 0 or not 0.70 <= scene["samples"] / active <= 1.35:
        raise ValueError("Invalid narration timing around source speech.")
    if pause and scene["shots"][-1].get("clip_audio") != "speech":
        raise ValueError("Missing reserved speech excerpt. Retry narration.")
    with wave.open(str(source)) as wav:
        data = wav.readframes(scene["samples"])
    if len(data) != active * 2:
        data = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "s16le",
                "-ar",
                str(rate),
                "-ac",
                "1",
                "-i",
                "-",
                "-af",
                f"atempo={scene['samples'] / active}",
                "-f",
                "s16le",
                "-",
            ],
            input=data,
            capture_output=True,
            check=True,
        ).stdout
        if abs(len(data) / 2 - active) > rate * 0.1:
            raise ValueError("Narration retiming failed.")
    return data[: active * 2].ljust(count * 2, b"\0")
