import io
import secrets
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, abort, redirect, render_template, request, send_file, url_for
from waitress import serve

from .assets import artwork
from .common import JOBS, RESOLUTIONS, ROOT, defaults, hardware, read
from .voices import VOICES
from .workflow import STAGES, create, job, run

app = Flask(__name__)
app.config.update(TRUSTED_HOSTS=["127.0.0.1", "localhost"], MAX_CONTENT_LENGTH=65536)
token = secrets.token_urlsafe()
pool = ThreadPoolExecutor(max_workers=1)
active = {}
lock = threading.Lock()
FILES = {
    "final.mp4",
    "subtitles.srt",
    "metadata.json",
    "quality.json",
    "script.json",
    "assets.json",
    "research.json",
    "thumbnail-1.jpg",
    "thumbnail-2.jpg",
}


def sources():
    return ["examples/moon.txt"] + [
        p.relative_to(ROOT).as_posix()
        for p in sorted((ROOT / "sources").glob("*"))
        if p.suffix == ".txt" or p.is_dir()
    ]


def submit(folder, **kwargs):
    with lock:
        if folder in active and not active[folder].done():
            abort(409)
        active[folder] = pool.submit(run, folder, **kwargs)


@app.before_request
def protect():
    if request.method == "POST" and request.form.get("token") != token:
        abort(403)


@app.after_request
def secure(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    jobs = sorted((p.parent for p in JOBS.glob("*/state.json")), reverse=True)
    return render_template(
        "index.html",
        config=defaults(),
        token=token,
        voices=VOICES,
        sizes=RESOLUTIONS,
        machine=hardware(),
        sources=sources(),
        jobs=[(p.name, read(p / "config.json"), read(p / "state.json")) for p in jobs],
    )


@app.get("/cover")
def cover():
    image = artwork(
        {"topic": "Why the Moon changes shape", "visual": "Editorial"},
        {"text": "moon", "title": "Borrowed light"},
        1,
        True,
    )
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    out.seek(0)
    return send_file(out, mimetype="image/jpeg")


@app.post("/create")
def make():
    config = defaults()
    for field in ("topic", "style", "voice", "visual", "resolution", "automation", "writer", "source"):
        config[field] = request.form[field].strip()
    if config["source"] and config["source"] not in sources():
        abort(400)
    try:
        config["minutes"] = int(request.form["minutes"])
        folder = create(config)
    except ValueError:
        abort(400)
    submit(folder)
    return redirect(url_for("detail", name=folder.name))


def lookup(name):
    try:
        folder = job(name)
    except ValueError:
        abort(404)
    if not (folder / "state.json").exists():
        abort(404)
    return folder


@app.get("/jobs/<name>")
def detail(name):
    folder = lookup(name)
    future = active.get(folder)
    busy = future and not future.done()
    error = str(future.exception()) if future and future.done() and future.exception() else None
    state = read(folder / "state.json")
    log = folder / "execution.log"
    return render_template(
        "detail.html",
        name=name,
        config=read(folder / "config.json"),
        state=state,
        stages=STAGES,
        token=token,
        busy=busy,
        error=error,
        folder=folder,
        log=log.read_text(encoding="utf-8").splitlines()[-6:] if log.exists() else [],
    )


@app.post("/jobs/<name>")
def resume(name):
    stage = request.form.get("retry") or None
    if stage and stage not in STAGES:
        abort(400)
    submit(lookup(name), retry=stage, approve=request.form.get("approve") == "yes")
    return redirect(url_for("detail", name=name))


@app.get("/jobs/<name>/<filename>")
def output(name, filename):
    folder = lookup(name)
    if filename not in FILES or not (folder / filename).is_file():
        abort(404)
    if filename == "final.mp4" and read(folder / "state.json")["status"] != "complete":
        abort(409)
    return send_file(folder / filename, as_attachment=filename.endswith(".srt"))


def start():
    address = "http://127.0.0.1:8765"
    print("Studio running at", address)
    threading.Timer(1, webbrowser.open, args=[address]).start()
    serve(app, host="127.0.0.1", port=8765)
