import hashlib
import re
import subprocess
from collections import Counter
from fractions import Fraction

from . import moments, trailers
from .assets import VIDEOS
from .common import ROOT, save
from .narration import inspect_audio
from .render import captions, paired_photo, probe
from .voices import SAMPLE_RATES


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inspect_scenes(folder, config, scenes):
    reviews = trailers.audit(config, scenes)
    if config.get("require_trailer") and not reviews:
        raise ValueError("Missing required trailer review")
    end = 0
    spoken = set()
    audio = set()
    assets = {}
    uses = Counter()
    previous = set()
    durations = {}
    windows = {}
    previous_video = None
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
        shots = scene.get("shots", [scene])
        if sum(shot["frames"] for shot in shots) != scene["frames"]:
            raise ValueError("Shots do not cover narration")
        for shot in shots:
            path = ROOT / shot["asset"]
            if shot["frames"] < 1 or shot["transition"] not in ("cut", "fade"):
                raise ValueError("Broken shot transition")
            meta = shot.get("credit", {})
            if not trailers.is_trailer(meta) and meta.get("moment") != scene.get("moment"):
                raise ValueError(f"Wrong visual moment at scene {i + 1}")
            if meta.get("window"):
                low, high = meta["window"]
                if shot["offset"] < low or shot["offset"] + shot["frames"] / config["fps"] > high + 1e-5:
                    raise ValueError("Excerpt misses its reviewed interval")
            if path not in assets:
                assets[path] = digest(path)
            key = assets[path]
            if "shots" in scene and path.suffix.lower() in VIDEOS:
                if path not in durations:
                    info = probe(path)
                    stream = next(t for t in info["streams"] if t["codec_type"] == "video")
                    durations[path] = float(stream.get("duration") or info["format"]["duration"])
                offset = shot["offset"]
                duration = shot["frames"] / config["fps"]
                if (
                    offset < 0
                    or offset + duration > shot.get("cut_end", durations[path]) + 1e-5
                    or duration > 5
                    or offset + duration > durations[path] + 1e-5
                ):
                    raise ValueError("Invalid video excerpt")
                if moments.overlaps(windows.get(key, []), offset, offset + duration):
                    raise ValueError("Repeated video excerpt")
                windows.setdefault(key, []).append((offset, offset + duration))
                if key in previous and (
                    not previous_video
                    or previous_video[0] == shot.get("cut")
                    or abs(previous_video[1] - offset) < 0.1
                ):
                    raise ValueError("Adjacent video excerpts must show distinct moments")
                previous_video = (shot.get("cut"), offset + duration)
            else:
                previous_video = None
                uses[key] += 1
            current = {key}
            other = paired_photo(shot)
            if other:
                if other not in assets:
                    assets[other] = digest(other)
                if assets[other] == key:
                    raise ValueError("Both sides of the comparison show the same photo")
                current.add(assets[other])
                uses[assets[other]] += 1
            if (current & previous and previous_video is None) or any(uses[k] > 2 for k in current):
                raise ValueError(f"Excessive visual repetition at scene {i + 1}")
            previous = current
    if abs(end - config["minutes"] * 60) > 0.01:
        raise ValueError("Storyboard misses duration target")
    return reviews


def check(folder, config, scenes, log):
    reviews = inspect_scenes(folder, config, scenes)
    path = folder / "final.mp4"
    if (folder / "subtitles.srt").read_text(encoding="utf-8") != captions(scenes):
        raise ValueError("Missing or stale subtitles")
    info, tracks = verify_tracks(path, config)
    video = tracks["video"]
    if int(video["nb_frames"]) != sum(s["frames"] for s in scenes):
        raise ValueError("Missing video frames")
    log("Decoding final video and checking for black frames and silence")
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-xerror",
            "-nostats",
            "-progress",
            "pipe:1",
            "-threads",
            "4",
            "-i",
            str(path),
            "-vf",
            "scale=320:-2:flags=fast_bilinear,blackdetect=d=0.65:pix_th=0.05",
            "-fps_mode",
            "passthrough",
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
    decoded = re.findall(r"^frame=\s*(\d+)$", result.stdout, re.MULTILINE)
    if not decoded or int(decoded[-1]) != int(video["nb_frames"]):
        raise ValueError("Decoded frame count mismatch")
    faults = [s for s in result.stderr.splitlines() if "black_start:" in s or "silence_start:" in s]
    if faults:
        raise ValueError("Possible broken transition or silent audio: " + str(faults[:5]))
    report = {
        "seconds": float(info["format"]["duration"]),
        "scenes": len(scenes),
        "resolution": config["resolution"],
        "fps": config["fps"],
        "frames": int(video["nb_frames"]),
        "streams": list(tracks),
        "sha256": digest(path),
    }
    if reviews:
        report["trailer_review"] = trailers.write_log(folder, reviews, report["sha256"])
    else:
        for suffix in ("txt", "json"):
            (folder / f"trailer-audit.{suffix}").unlink(missing_ok=True)
    save(folder / "quality.json", report)
    return report


def verify_tracks(path, config):
    """Verify the final MP4 against the requested output, independently of the storyboard."""
    info = probe(path)
    tracks = {s["codec_type"]: s for s in info["streams"]}
    target = config["minutes"] * 60
    for name in ("audio", "video", "subtitle"):
        if name not in tracks or abs(float(tracks[name]["duration"]) - target) > 0.15:
            raise ValueError(f"Missing {name} or duration mismatch")
    video = tracks["video"]
    if f"{video['width']}x{video['height']}" != config["resolution"]:
        raise ValueError("Wrong resolution")
    fps = config["fps"]
    if Fraction(video["avg_frame_rate"]) != fps or int(video["nb_frames"]) != round(target * fps):
        raise ValueError("Incorrect frame rate or frame count")
    if abs(float(video["duration"]) - target) > 0.5 / fps:
        raise ValueError("Video duration exceeds half a frame of drift")
    return info, tracks
