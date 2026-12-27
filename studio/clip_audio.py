"""Select and mix only explicitly cleared, music-free location sound or effects."""

import re
import subprocess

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
    from .broll import cleared
    from .trailers import is_trailer

    audio = credit.get("audio")
    if (
        is_trailer(credit)
        or not has_audio
        or config.get("clip_audio") != "auto"
        or not isinstance(audio, dict)
        or audio.get("approved") is not True
        or audio.get("music_free") is not True
        or audio.get("kind") not in ("effects", "ambience")
        or not cleared(audio)
        or not cleared(credit)
        or not LISTEN.search(line)
        or MUTE.search(line)
    ):
        return "mute"
    return audio["kind"]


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
                fade = min(0.12, seconds / 3)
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
                        f"loudnorm=I=-28:TP=-8:LRA=7,afade=t=in:d={fade},afade=t=out:st={seconds - fade}:d={fade}",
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
                out.seek(start * 2)
                out.write(result.stdout[: length * 2])
        out.truncate(round(frame * RATE / fps) * 2)
    return path
