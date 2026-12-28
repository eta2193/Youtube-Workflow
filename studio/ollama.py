"""Local Ollama lifecycle and recovery for the exact model saved with a production."""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import requests

from .common import ROOT

BUNDLED = ("qwen2.5:7b", "qwen2.5:1.5b", "qwen2.5:0.5b")
_LOCK = threading.Lock()
_LOCAL = {"allow_redirects": False, "proxies": {"http": "", "all": ""}}


def _check_url(url):
    if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):\d+", url):
        raise ValueError("Ollama must use a local HTTP address.")


def installed(url):
    """Return an empty set for a healthy server with no models."""
    _check_url(url)
    response = requests.get(url + "/api/tags", timeout=3, **_LOCAL)
    try:
        response.raise_for_status()
        models = response.json()["models"]
        if not isinstance(models, list):
            raise TypeError
        return {item["name"] for item in models}
    except (requests.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise RuntimeError(
            f"{url} did not return an Ollama model list. Check the local port."
        ) from exc


def executable():
    for key in ("LOCALAPPDATA", "ProgramFiles"):
        if base := os.environ.get(key):
            directory = Path(base) / "Programs" if key == "LOCALAPPDATA" else Path(base)
            candidate = directory / "Ollama" / "ollama.exe"
            if candidate.is_file():
                return str(candidate)
    return shutil.which("ollama")


def _connect(url, log, install):
    try:
        return installed(url)
    except requests.ConnectionError:
        pass
    binary = executable()
    if not binary and install:
        install()
        try:
            return installed(url)
        except requests.ConnectionError:
            binary = executable()
    if not binary:
        raise RuntimeError(
            "Ollama was not found. Open Setup & diagnostics and choose Repair Ollama."
        )
    log("Starting the local Ollama server")
    host = url.removeprefix("http://").replace("localhost", "127.0.0.1")
    with (ROOT / "ollama-server.log").open("ab") as output:
        process = subprocess.Popen(
            [binary, "serve"],
            env={**os.environ, "OLLAMA_HOST": host},
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    for attempt in range(60):
        try:
            return installed(url)
        except (requests.ConnectionError, requests.Timeout):
            # The Windows tray app can win the race for the listening port.
            if attempt >= 4 and process.poll() is not None:
                break
            time.sleep(1)
    raise RuntimeError(
        f"Ollama did not start at {url}. Check ollama-server.log in the Fieldnotes folder."
    )


def _pull(url, model, log):
    log(f"Downloading {model} with Ollama")
    with requests.post(
        url + "/api/pull", json={"model": model}, stream=True, timeout=(10, 900), **_LOCAL
    ) as response:
        response.raise_for_status()
        progress = ""
        status = {}
        for raw in response.iter_lines():
            if not raw:
                continue
            status = json.loads(raw)
            if status.get("error"):
                raise RuntimeError(f"Ollama could not download {model}. Try ollama pull {model}.")
            line = status["status"]
            if status.get("total") and status.get("completed"):
                line += f" · {status['completed'] * 100 // status['total']}%"
            if line != progress:
                log(line)
                progress = line
        if status.get("status") != "success":
            raise RuntimeError(f"Incomplete Ollama download. Retry ollama pull {model}.")


def ensure(url, model, log, *, install=None, setup=False):
    """Serialise startup and downloads. Only explicit setup can install a custom model."""
    with _LOCK:
        try:
            names = _connect(url, log, install)
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Local Ollama did not respond at {url}. Check Setup & diagnostics."
            ) from exc
        if model not in names and not setup and model not in BUNDLED:
            raise RuntimeError(
                f"Model {model} is unavailable. Install it in Ollama before retrying."
            )
        try:
            if model not in names:
                _pull(url, model, log)
            requests.post(
                url + "/api/show", json={"model": model}, timeout=30, **_LOCAL
            ).raise_for_status()
        except (requests.RequestException, KeyError, ValueError) as exc:
            raise RuntimeError(
                f"Ollama could not prepare {model}. Try ollama pull {model}."
            ) from exc
        log(f"Local writer ready · {model}")


def generate(config, payload, log):
    url, model = config["ollama"], config["model"]
    _check_url(url)
    for attempt in range(2):
        try:
            response = requests.post(
                url + "/api/generate", timeout=(5, 900), json=payload, **_LOCAL
            )
            if response.status_code == 404:
                try:
                    message = response.json().get("error", "").lower()
                except (ValueError, AttributeError):
                    message = ""
                if attempt or "model" not in message or "not found" not in message:
                    raise RuntimeError(
                        f"Ollama /api/generate returned 404 at {url}. Check the server and {model} in Setup & diagnostics."
                    )
                log(f"Ollama could not find {model}. Checking installed models.")
            else:
                response.raise_for_status()
                return response.json()["response"]
        except requests.ConnectionError as exc:
            if attempt:
                raise RuntimeError(
                    f"Cannot connect to Ollama at {url}. Use Repair Ollama."
                ) from exc
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Ollama generation failed for {model}. Check Ollama's server log."
            ) from exc
        ensure(url, model, log)
