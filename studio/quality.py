import hashlib
import re
import subprocess
from collections import Counter
from fractions import Fraction

from . import clip_audio, moments, trailers
from .assets import IMAGES, VIDEOS
from .common import ROOT, save
from .narration import inspect_audio
from .render import paired_photo, probe
from .voices import SAMPLE_RATES


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inspect_scenes(folder, config, scenes):
    reviews = trailers.audit(config, scenes)
    resting = config.get("preset") == "sleep"
    transitions = ("fade", "dissolve") if resting else ("cut", "fade")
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
            scene["transition"] not in transitions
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
        if (
            inspect_audio(wav, SAMPLE_RATES[config["voice"]], check_gaps=resting)
            != scene["samples"]
            or key in audio
        ):
            raise ValueError(f"Changed or duplicated audio at scene {i + 1}")
        audio.add(key)
        shots = scene.get("shots", [scene])
        if resting and (
            len(shots) != 1
            or shots[0]["transition"] != ("dissolve" if i else "fade")
            or (ROOT / shots[0]["asset"]).suffix.lower() not in IMAGES
            or shots[0].get("clip_audio", "mute") != "mute"
            or shots[0].get("beside")
        ):
            raise ValueError("Sleep mode requires one muted background per group.")
        if sum(shot["frames"] for shot in shots) != scene["frames"]:
            raise ValueError("Shots do not cover narration")
        speech = [shot for shot in shots if shot.get("clip_audio") == "speech"]
        if len(speech) != int(bool(scene.get("pause"))):
            raise ValueError("Speech reservation does not match the edit. Retry narration.")
        for shot in speech:
            if clip_audio.mode(config, scene["text"], shot["credit"], True) != "speech":
                raise ValueError("Unapproved source speech")
            clip_audio.validate_pause(scene, shot, config["fps"])
        for shot in shots:
            path = ROOT / shot["asset"]
            if shot["frames"] < 1 or shot["transition"] not in transitions:
                raise ValueError("Broken shot transition")
            meta = shot.get("credit", {})
            if not trailers.is_trailer(meta) and meta.get("moment") != scene.get("moment"):
                raise ValueError(f"Wrong visual moment at scene {i + 1}")
            if meta.get("window"):
                low, high = meta["window"]
                if (
                    shot["offset"] < low
                    or shot["offset"] + shot["frames"] / config["fps"] > high + 1e-5
                ):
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
    info, tracks = verify_tracks(path, config)
    video = tracks["video"]
    if int(video["nb_frames"]) != sum(s["frames"] for s in scenes):
        raise ValueError("Missing video frames")
    log("Decoding final video and checking for black frames and silence")
    resting = config.get("preset") == "sleep"
    vf = "scale=320:-2:flags=fast_bilinear,blackdetect=d=0.65:pix_th=0.05"
    af = "silencedetect=n=-50dB:d=3"
    if resting:
        vf += (
            ",scale=64:36,signalstats,"
            "metadata=mode=print:key=lavfi.signalstats.YDIF:value=12:function=greater"
        )
        af = "silencedetect=n=-50dB:d=4,ebur128=framelog=verbose:peak=true"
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
            vf,
            "-fps_mode",
            "passthrough",
            "-af",
            af,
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
    if resting:
        # A very dark opening image can take over 650 ms to emerge from the initial fade.
        def opening_fade(message):
            match = re.search(r"black_start:0(?:\.0+)?\s+black_end:([\d.]+)", message)
            return match and float(match[1]) <= min(2, config["sleep_dissolve"] / 2)

        faults = [msg for msg in faults if not opening_fade(msg)]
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
    if resting:
        if "lavfi.signalstats.YDIF=" in result.stderr:
            raise ValueError("Abrupt brightness change in sleep background")
        loudness = re.findall(r"I:\s+(-?[\d.]+) LUFS", result.stderr)
        peaks = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", result.stderr)
        if not loudness or not peaks:
            raise ValueError("Missing loudness analysis")
        report.update(lufs=float(loudness[-1]), true_peak_db=float(peaks[-1]))
        if not -24 <= report["lufs"] <= -14 or report["true_peak_db"] > -0.5:
            raise ValueError(
                f"Check sleep mix levels: {report['lufs']} LUFS, {report['true_peak_db']} dBTP"
            )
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
    if "subtitle" in tracks:
        raise ValueError("Unexpected subtitle track. Restart render for a caption-free export.")
    for name in ("audio", "video"):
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
