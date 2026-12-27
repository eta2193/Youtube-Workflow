"""Select a working FFmpeg H.264 encoder for the whole job."""

import os
import subprocess
from pathlib import Path

from .common import command

CPU = "libx264"
GPU = {
    "h264_nvenc": ("-preset", "p5", "-rc", "vbr", "-cq", "19", "-b:v", "0"),
    "h264_qsv": ("-preset", "medium", "-global_quality", "19"),
    "h264_amf": ("-quality", "quality", "-rc", "cqp", "-qp_i", "18", "-qp_p", "20"),
}


def threads():
    count = os.cpu_count() or 4
    quota = Path("/sys/fs/cgroup/cpu.max")
    if quota.is_file():
        limit, period = quota.read_text().split()
        if limit.isdigit():
            count = min(count, max(1, int(limit) // int(period)))
    return max(1, min(count, 12))


def options(encoder, fps):
    if encoder == CPU:
        args = ("-threads", str(threads()), "-preset", "veryfast", "-crf", "19")
    else:
        args = GPU[encoder]
    pix = "nv12" if encoder in ("h264_qsv", "h264_amf") else "yuv420p"
    return ("-c:v", encoder, *args, "-pix_fmt", pix, "-g", str(2 * fps))


def select(config, log):
    requested = config.get("encoder", "auto")
    if requested == CPU:
        return CPU
    if requested != "auto" and requested not in GPU:
        raise ValueError(f"Unknown encoder: {requested}")
    available = command("ffmpeg", "-hide_banner", "-encoders")
    fps = config["fps"]
    for codec in GPU if requested == "auto" else (requested,):
        if codec not in available:
            continue
        # Being compiled into FFmpeg says nothing about available devices or drivers.
        try:
            test = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=size={config['resolution']}:rate={fps}",
                    "-frames:v",
                    "4",
                    *options(codec, fps),
                    "-f",
                    "null",
                    "-",
                ],
                timeout=15,
                capture_output=True,
                check=False,
            )
        except subprocess.TimeoutExpired:
            log(f"{codec} timed out during encoder check")
            continue
        if test.returncode == 0:
            return codec
        log(f"{codec} unavailable at {config['resolution']} / {fps} fps")
    if requested != "auto":
        raise RuntimeError(f"Cannot run {requested}. Check the driver or select auto.")
    return CPU
