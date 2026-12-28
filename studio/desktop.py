"""First-run tools for the installed Windows edition. Only the launcher enables these routes."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
import zipfile
from collections import deque
from pathlib import Path

import requests
from flask import abort, redirect, render_template, request

from .common import ROOT, defaults, doctor, hardware, read, save

FFMPEG = (
    "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip"
)
SHA256 = "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd"
BIN = ROOT / "video-tools"
STATE = ROOT / "desktop-state.json"


def ready():
    return STATE.is_file() and all(shutil.which(p) for p in ("ffmpeg", "ffprobe"))


def paths():
    local = Path(os.environ["LOCALAPPDATA"])
    for path in (BIN, local / "Programs/Ollama"):
        if path.is_dir() and str(path) not in os.environ["PATH"].split(os.pathsep):
            os.environ["PATH"] = str(path) + os.pathsep + os.environ["PATH"]


def install_tools(log):
    try:
        return doctor()
    except (OSError, RuntimeError):
        pass
    log("Downloading FFmpeg and ffprobe")
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        archive = Path(tmp) / "ffmpeg.zip"
        digest = hashlib.sha256()
        with requests.get(FFMPEG, timeout=(10, 120), stream=True) as response:
            response.raise_for_status()
            with archive.open("wb") as out:
                for i, chunk in enumerate(response.iter_content(1024**2)):
                    if out.tell() + len(chunk) > 180 * 1024**2:
                        raise ValueError("FFmpeg archive exceeds the expected size.")
                    out.write(chunk)
                    digest.update(chunk)
                    if i % 20 == 19:
                        log(f"FFmpeg · {out.tell() // 1024**2} MB received")
        if digest.hexdigest() != SHA256:
            raise ValueError("FFmpeg checksum mismatch. Retry the download.")
        BIN.mkdir(exist_ok=True)
        with zipfile.ZipFile(archive) as package:
            for name in ("ffmpeg.exe", "ffprobe.exe", "LICENSE"):
                source = "LICENSE" if name == "LICENSE" else "bin/" + name
                with (
                    package.open("ffmpeg-9.1-essentials_build/" + source) as src,
                    (Path(tmp) / name).open("wb") as out,
                ):
                    shutil.copyfileobj(src, out)
                (Path(tmp) / name).replace(BIN / name)
    paths()
    return doctor()


def winget(package, log):
    log(f"Installing {package} through Windows Package Manager. Check for a Windows prompt.")
    if os.name == "nt":
        import ctypes

        # Make any Package Manager questions visible in the launcher console.
        console = ctypes.windll.kernel32.GetConsoleWindow
        console.restype = ctypes.c_void_p
        ctypes.windll.user32.ShowWindow(ctypes.c_void_p(console()), 9)
    exe = shutil.which("winget")
    if (
        exe
        and subprocess.run(
            [exe, "install", "--id", package, "--exact", "--source", "winget", "--interactive"],
            check=False,
        ).returncode
        == 0
    ):
        paths()
        return
    raise RuntimeError(
        f"Install {package} using the link below, then restart Fieldnotes and retry."
    )


def prepare(mode, log):
    if mode == "youtube":
        from .watch import search

        results = list(search("Marvel Studios Avengers Endgame official trailer"))
        if not results:
            raise ValueError(
                "YouTube returned no eligible results. Archive and GIF search remain available."
            )
        log(f"Direct YouTube search returned {len(results)} results. No media downloaded.")
        return

    from . import setup, vision, voices

    def repair(info):
        log("Checking the local writer")
        setup.writer(defaults(), info, log, install=lambda: winget("Ollama.Ollama", log))

    if mode == "ollama":
        repair(hardware())
        return

    log("Checking local video tools")
    info = install_tools(log)
    log(info["ffmpeg"].split(" Copyright")[0])
    try:
        import onnxruntime  # noqa: F401
    except (ImportError, OSError):
        winget("Microsoft.VCRedist.2015+.x64", log)
        raise RuntimeError("Visual C++ runtime installed. Restart Fieldnotes and run setup again.")
    log("Preparing Supertonic M1 · about 400 MB on first use")
    voices.install("supertonic-m1")
    state = read(STATE) if STATE.exists() else {}
    state.update(core=True)
    save(STATE, state)
    log("Video tools and narration ready. You can now run the Moon example.")
    if mode == "full":
        log("Installing local visual matching · about 160 MB")
        vision.Clip()
        log("Visual matching ready")
        repair(info)
        save(STATE, state | {"writer": True})
    log("Setup complete. Open the studio to begin.")


def attach(app, pool, token):
    paths()
    app.config["DESKTOP"] = True
    app.jinja_env.globals["desktop_build"] = True
    progress = deque(maxlen=16)
    task = None
    guard = threading.RLock()

    def log(message):
        with guard:
            progress.append(message)
            print(message, flush=True)
            with (ROOT / "setup.log").open("a", encoding="utf-8") as handle:
                handle.write(message + "\n")

    def execute(mode):
        try:
            prepare(mode, log)
        except requests.RequestException:
            log("Download or service unavailable. Check your connection and retry.")
        except Exception as exc:  # noqa: BLE001 - surface task failures to the local user
            # Only expose short messages, never transient signed download URLs.
            message = str(exc).split("https://")[0].split("\n")[0][:200]
            log(f"Stopped · {message or type(exc).__name__}")

    @app.route("/setup", methods=["GET", "POST"])
    def desktop_setup():
        nonlocal task
        with guard:
            busy = task is not None and not task.done()
            if request.method == "POST":
                if request.form.get("token") != token:
                    abort(403)
                if busy:
                    abort(409)
                mode = request.form.get("mode")
                if mode not in {"basic", "full", "youtube", "ollama"}:
                    abort(400)
                progress.clear()
                progress.append("Queued behind any active production")
                task = pool.submit(execute, mode)
                return redirect("/setup")
            lines = list(progress)
        return render_template(
            "setup.html",
            busy=busy,
            messages=lines,
            machine=hardware(),
            token=token,
            ready=ready(),
            root=ROOT,
        )
