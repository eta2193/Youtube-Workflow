import hashlib
import re
import subprocess
from collections import Counter

from .common import ROOT, save
from .narration import inspect_audio
from .render import captions, probe
from .voices import SAMPLE_RATES


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inspect_scenes(folder, config, scenes):
    end = 0
    spoken = set()
    audio = set()
    assets = {}
    uses = Counter()
    previous = None
    for i, scene in enumerate(scenes):
        if (
            scene["transition"] not in ("cut", "fade")
            or scene["start"] != end
            or scene["frames"] <= 0
            or abs(scene["end"] - end - scene["frames"] / config["fps"]) > 0.001
        ):
            raise ValueError(f"Broken transition at scene {i + 1}")
        end = scene["end"]
        line = " ".join(re.findall(r"\w+", scene["text"].lower()))
        if not line or (line in spoken and len(line.split()) >= 5):
            raise ValueError(f"Repeated or missing narration at scene {i + 1}")
        spoken.add(line)
        wav = folder / scene["audio"]
        key = digest(wav)
        if inspect_audio(wav, SAMPLE_RATES[config["voice"]]) != scene["samples"] or key in audio:
            raise ValueError(f"Changed or duplicated audio at scene {i + 1}")
        audio.add(key)
        path = ROOT / scene["asset"]
        if path not in assets:
            assets[path] = digest(path)
        key = assets[path]
        uses[key] += 1
        if key == previous or uses[key] > 2:
            raise ValueError(f"Excessive visual repetition at scene {i + 1}")
        previous = key
    if abs(end - config["minutes"] * 60) > 0.01:
        raise ValueError("Storyboard misses duration target")


def check(folder, config, scenes, log):
    inspect_scenes(folder, config, scenes)
    path = folder / "final.mp4"
    if (folder / "subtitles.srt").read_text(encoding="utf-8") != captions(scenes):
        raise ValueError("Missing or stale subtitles")
    info = probe(path)
    tracks = {s["codec_type"]: s for s in info["streams"]}
    target = config["minutes"] * 60
    for name in ("audio", "video", "subtitle"):
        if name not in tracks or abs(float(tracks[name]["duration"]) - target) > 0.15:
            raise ValueError(f"Missing {name} or duration mismatch")
    video = tracks["video"]
    if f"{video['width']}x{video['height']}" != config["resolution"]:
        raise ValueError("Wrong resolution")
    if int(video["nb_frames"]) != sum(s["frames"] for s in scenes):
        raise ValueError("Missing video frames")
    log("Decoding final video and checking for black frames and silence")
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-xerror",
            "-nostats",
            "-threads",
            "3",
            "-i",
            str(path),
            "-vf",
            "blackdetect=d=0.65:pix_th=0.05",
            "-af",
            "silencedetect=n=-50dB:d=3",
            "-f",
            "null",
            "-",
        ],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        raise ValueError("Decode error: " + result.stderr[-1000:])
    faults = [s for s in result.stderr.splitlines() if "black_start:" in s or "silence_start:" in s]
    if faults:
        raise ValueError("Possible broken transition or silent audio: " + str(faults[:5]))
    report = {
        "seconds": float(info["format"]["duration"]),
        "scenes": len(scenes),
        "resolution": config["resolution"],
        "frames": int(video["nb_frames"]),
        "streams": list(tracks),
        "sha256": digest(path),
    }
    save(folder / "quality.json", report)
    return report
