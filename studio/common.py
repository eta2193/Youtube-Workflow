import json
import os
import platform
import shutil
import subprocess
import tomllib
import uuid
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
JOBS = ROOT / "jobs"
RESOLUTIONS = ("640x360", "1280x720", "1920x1080", "3840x2160")


def defaults():
    return tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    tmp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def command(*args):
    result = subprocess.run(args, check=False, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed: {result.stderr[-1800:]}")
    return result.stdout.strip()


def hardware():
    memory = psutil.virtual_memory().available
    limit = Path("/sys/fs/cgroup/memory.max")
    if limit.exists() and limit.read_text().strip().isdigit():
        memory = min(memory, int(limit.read_text()))
    vram = 0
    if shutil.which("nvidia-smi"):
        try:
            free = command("nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits")
            vram = max(map(int, free.splitlines())) // 1024
        except (RuntimeError, ValueError):
            pass
    ram = memory // 2**30
    size = "7b" if vram >= 7 or ram >= 14 else "1.5b" if ram >= 5 else "0.5b"
    return {
        "system": platform.platform(),
        "cpu": os.cpu_count(),
        "available_gib": ram,
        "nvidia_free_gib": vram,
        "model": "qwen2.5:" + size,
        "disk_free_gib": shutil.disk_usage(ROOT).free // 2**30,
    }


def installed_model(config):
    """Prefer an already downloaded Qwen variant that fits today's free memory."""
    import requests

    proposed = hardware()["model"]
    sizes = ["qwen2.5:7b", "qwen2.5:1.5b", "qwen2.5:0.5b"]
    if config["writer"] == "ollama":
        try:
            response = requests.get(config["ollama"] + "/api/tags", timeout=3)
            response.raise_for_status()
            choices = {m["name"] for m in response.json()["models"]}
            for model in sizes[sizes.index(proposed) :]:
                if model in choices:
                    return model
        except (requests.RequestException, KeyError, ValueError):
            pass
    return proposed


def doctor():
    info = hardware()
    info["ffmpeg"] = command("ffmpeg", "-version").splitlines()[0]
    info["ffprobe"] = command("ffprobe", "-version").splitlines()[0]
    if "libx264" not in command("ffmpeg", "-hide_banner", "-encoders"):
        raise RuntimeError("Install FFmpeg with libx264")
    for name in ("zoompan", "loudnorm", "atempo"):
        if name not in command("ffmpeg", "-hide_banner", "-filters"):
            raise RuntimeError("Missing FFmpeg filter " + name)
    return info
