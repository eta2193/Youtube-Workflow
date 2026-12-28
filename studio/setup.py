"""One-time prerequisites for the default workflow."""

import json
import shutil
import subprocess
import time

import requests

from .common import ROOT, defaults, doctor
from .voices import install
from .workflow import validate


def prepare():
    config = defaults()
    validate(config | {"topic": "Setup"})
    info = doctor()
    print(info, flush=True)
    for directory in ("library", "sources", "jobs"):
        (ROOT / directory).mkdir(exist_ok=True)
    install(config["voice"])
    if config["writer"] == "extract":
        return
    writer(config, info, print)


def writer(config, info, log):
    validate(config | {"topic": "Setup"})
    if not shutil.which("ollama"):
        raise RuntimeError("Install Ollama for the local writer, then rerun setup.")
    model = info["model"] if config["model"] == "auto" else config["model"]
    url = config["ollama"]
    for attempt in range(15):
        try:
            response = requests.get(url + "/api/tags", timeout=3)
            response.raise_for_status()
            break
        except requests.ConnectionError:
            if attempt == 0:
                subprocess.Popen(
                    ["ollama", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
            time.sleep(1)
    else:
        raise RuntimeError("Start Ollama, then rerun setup.")
    installed = {item["name"] for item in response.json()["models"]}
    if model not in installed:
        log(f"Downloading {model} with Ollama")
        with requests.post(
            url + "/api/pull", json={"model": model}, stream=True, timeout=(10, 900)
        ) as response:
            response.raise_for_status()
            progress = ""
            for line in response.iter_lines():
                if line:
                    status = json.loads(line)
                    if status.get("error"):
                        raise RuntimeError(status["error"])
                    line = status["status"]
                    if status.get("total") and status.get("completed"):
                        line += f" · {status['completed'] * 100 // status['total']}%"
                    if line != progress:
                        progress = line
                        log(progress)
            if not progress.startswith("success"):
                raise RuntimeError("Incomplete Ollama download")
    requests.post(url + "/api/show", json={"model": model}, timeout=30).raise_for_status()
    log(f"Local writer ready · {model}")
