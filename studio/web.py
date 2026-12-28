import io
import secrets
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor

import requests
from flask import Flask, abort, redirect, render_template, request, send_file, url_for
from waitress import serve

from . import assets, music_library, scout
from .assets import artwork
from .common import JOBS, RESOLUTIONS, ROOT, defaults, hardware, read, save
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
    "metadata.json",
    "description.txt",
    "script.md",
    "credits.txt",
    "quality.json",
    "sleep-timing.json",
    "render-stats.json",
    "script.json",
    "assets.json",
    "scout.json",
    "sources.html",
    "coverage.json",
    "characters.json",
    "clips.json",
    "trailer-audit.json",
    "trailer-audit.txt",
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


def submit(folder, task=run, **kwargs):
    with lock:
        if folder in active and not active[folder].done():
            abort(409)
        active[folder] = pool.submit(task, folder, **kwargs)


@app.before_request
def protect():
    if request.endpoint in ("trailers", "references"):
        request.max_content_length = 514 * 1024**2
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
        voices=tuple(v for v in VOICES if v.startswith("supertonic-")) if app.config.get("DESKTOP") else VOICES,
        music_tracks=[p.name for p, _ in music_library.tracks()],
        sizes=RESOLUTIONS,
        machine=hardware(),
        sources=sources(),
        jobs=[(p.name, read(p / "config.json"), read(p / "state.json")) for p in jobs],
    )


@app.route("/trailers", methods=["GET", "POST"])
def trailers():
    from .trailer_import import ingest

    if request.method == "POST":
        meta = {
            k: request.form.get(k, "").strip()
            for k in ("source", "license", "studio", "work", "edition", "audio_license", "notes")
        }
        meta.update(
            {key: request.form.get(key) == "on" for key in ("music_free", "approved", "dialogue_only")}
        )
        try:
            if request.form.get("start") or request.form.get("end"):
                meta["window"] = [float(request.form.get(k, "")) for k in ("start", "end")]
            ingest(
                meta,
                stream=request.files.get("video") or None,
                url=request.form.get("download", "").strip() or None,
                srt=request.files.get("captions") or None,
            )
        except (ValueError, RuntimeError, OSError, KeyError) as exc:
            abort(400, str(exc))
        return redirect(url_for("trailers"))
    return render_template(
        "trailers.html",
        token=token,
        work=request.args.get("work", ""),
        source=request.args.get("source", ""),
        imported=[m for _, m in assets.inventory() if m.get("kind") == "trailer"],
    )


@app.route("/media", methods=["GET", "POST"])
def references():
    from . import references as media

    fields = request.form if request.method == "POST" else request.args
    images, hint, error = [], "", ""
    saved = False
    job_name = request.args.get("job", "")
    if job_name:
        folder = lookup(job_name)
        if request.method == "GET" and request.args.get("scene"):
            report = read(folder / "scout.json")
            entry = next(
                (p for p in report["plan"] if str(p["scene"]) == request.args["scene"]), None
            )
            if entry is None:
                abort(404)
            fields = {
                "work": entry["work"],
                "moment": entry.get("moment", ""),
                "cue": entry["text"]
                if len(entry["text"]) <= 200
                else entry["text"][:200].rsplit(" ", 1)[0],
            }
    if request.method == "POST":
        try:
            if fields.get("action") == "lookup":
                images, hint = media.resolve_post(defaults(), fields.get("source", "").strip())
                if not images:
                    error = "No public media returned. Use a direct media link or local file."
            else:
                meta = {
                    k: fields.get(k, "").strip()
                    for k in ("work", "moment", "source", "kind", "cue", "license", "label")
                }
                meta["origin"] = "social"
                for key in ("music_free", "approved", "unverified", "push", "speech_only"):
                    meta[key] = fields.get(key) == "on"
                meta["characters"] = [
                    n.strip() for n in fields.get("characters", "").split(",") if n.strip()
                ]
                for key in ("focus", "circle"):
                    if fields.get(key):
                        meta[key] = [float(x) for x in fields[key].split(",")]
                if fields.get("start") or fields.get("end"):
                    meta["window"] = [float(fields.get(key, "")) for key in ("start", "end")]
                media.ingest(
                    defaults(),
                    meta,
                    request.files.get("media") or None,
                    fields.get("download", "").strip(),
                )
                saved = True
                fields = {"work": meta["work"]}
        except requests.RequestException:
            error = "Source unavailable. Use a direct file instead."
        except AttributeError:
            error = "Could not read public media data from this post."
        except (ValueError, OSError, KeyError, RuntimeError, IndexError, TypeError) as exc:
            error = str(exc)[:300]
    return render_template(
        "references.html",
        token=token,
        fields=fields,
        media_urls=images,
        hint=hint,
        error=error,
        video_url=media.video_url,
        moments=media.rules().get("moment", []),
        saved=saved,
        job_name=job_name,
    ), 400 if error and fields.get("action") != "lookup" else 200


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
    config["clip_audio"] = request.form.get("clip_audio", config.get("clip_audio", "mute"))
    if config["source"] and config["source"] not in sources():
        abort(400)
    try:
        config["preset"] = request.form.get("preset", config["preset"])
        if config["preset"] == "sleep":
            config["sleep_music"] = request.form.get("sleep_music", config["sleep_music"])
            config["sleep_wpm"] = int(request.form.get("sleep_wpm", config["sleep_wpm"]))
        config["require_trailer"] = request.form.get("require_trailer") == "on"
        config["minutes"] = int(request.form["minutes"])
        config["still_seconds"] = float(request.form.get("still_seconds", config["still_seconds"]))
        config["wpm"] = int(request.form.get("wpm", config["wpm"]))
        if request.form.get("scout") and config["visual"] not in ("Sourced", "Library"):
            abort(400, "Select Sourced or Library for a source report")
        folder = create(config)
    except ValueError as exc:
        abort(400, str(exc))
    submit(folder, scout.preview if request.form.get("scout") else run)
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
        audit=read(folder / "trailer-audit.json")
        if state["status"] in ("trailer review", "complete")
        and (folder / "trailer-audit.json").is_file()
        else None,
        review_id=read(folder / "quality.json")["trailer_review"]
        if state["status"] == "trailer review"
        else None,
        token=token,
        busy=busy,
        error=error,
        folder=folder,
        scouted=(folder / "scout.json").exists(),
        coverage=(folder / "coverage.json").exists(),
        log=log.read_text(encoding="utf-8").splitlines()[-6:] if log.exists() else [],
    )


@app.route("/jobs/<name>/sources", methods=["GET", "POST"])
def source_review(name):
    folder = lookup(name)
    if not (folder / "scout.json").is_file():
        abort(404)
    data = read(folder / "scout.json")
    index = {item["id"]: item for item in data["candidates"]}
    selected = request.form.getlist("item")
    if request.method == "POST":
        basis = request.form.get("basis", "").strip()
        if (
            not selected
            or not basis
            or not request.form.get("confirm")
            or not all(
                i in index and index[i]["image"] and index[i]["kind"] != "footage" for i in selected
            )
        ):
            abort(400, "Select media and record your permission or license.")
        config = read(folder / "config.json")
        try:
            for key in set(selected):
                candidate = index[key]
                path = scout.acquire(config, candidate, assets.LIBRARY, basis)
                if candidate["kind"] == "promo":
                    cue = request.form.get("cue-" + key, "").strip()[:200]
                    details = request.form.get("details-" + key, "").strip()[:300]
                    if cue or details:
                        sidecar = path.with_suffix(".mp4.json")
                        credit = read(sidecar)
                        if cue:
                            credit["cue"] = cue
                        if details and details not in credit["tags"]:
                            credit["tags"].append(details)
                        save(sidecar, credit)
                labels = request.form.getlist("cast-" + key)
                if labels:
                    allowed = next(
                        w.get("cast", {}) for w in data["works"] if w["name"] == candidate["work"]
                    )
                    if not set(labels) <= set(allowed):
                        abort(400, "Unknown character")
                    sidecar = path.with_suffix(path.suffix + ".json")
                    save(sidecar, read(sidecar) | {"characters": labels})
        except (OSError, ValueError, RuntimeError, requests.RequestException) as exc:
            abort(400, f"Import failed: {exc}")
        return redirect(url_for("source_review", name=name))
    imported = {m.get("candidate") for _, m in assets.inventory()}
    choices = {key for scene in data["plan"] for key in scene["choices"]}
    return render_template(
        "sources.html",
        name=name,
        token=token,
        data=data,
        index=index,
        imported=imported,
        choices=choices,
        audit=read(folder / "characters.json") if (folder / "characters.json").exists() else None,
        clips=read(folder / "clips.json") if (folder / "clips.json").exists() else None,
        coverage=read(folder / "coverage.json") if (folder / "coverage.json").exists() else None,
        complete=read(folder / "state.json")["status"] == "complete",
    )


@app.post("/jobs/<name>")
def resume(name):
    stage = request.form.get("retry") or None
    if stage and stage not in STAGES:
        abort(400)
    submit(
        lookup(name),
        retry=stage,
        approve=request.form.get("approve") == "yes",
        approve_trailers=request.form.get("approve_trailers"),
    )
    return redirect(url_for("detail", name=name))


@app.get("/jobs/<name>/<filename>")
def output(name, filename):
    folder = lookup(name)
    if filename not in FILES or not (folder / filename).is_file():
        abort(404)
    if filename == "final.mp4" and read(folder / "state.json")["status"] not in (
        "complete",
        "trailer review",
    ):
        abort(409)
    return send_file(folder / filename, as_attachment=filename.endswith(".html"))


@app.get("/health")
def health():
    return "Fieldnotes"


def _healthy(address):
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.get(address + "/health", timeout=1, allow_redirects=False)
            return response.status_code == 200 and response.text == "Fieldnotes"
    except requests.RequestException:
        return False


def _open_when_ready(address, page):
    for _ in range(60):
        if _healthy(address):
            print("Studio running at", address)
            webbrowser.open(address + page)
            return
        time.sleep(0.25)
    print("Fieldnotes did not respond. Check the console before opening", address + page)


def start(page=""):
    address = "http://127.0.0.1:8765"
    if _healthy(address):
        webbrowser.open(address + page)
        return
    threading.Thread(target=_open_when_ready, args=(address, page), daemon=True).start()
    serve(app, host="127.0.0.1", port=8765)
