import re
import time
from datetime import datetime
from uuid import uuid4

from filelock import FileLock

from . import (
    assets,
    broll,
    encoding,
    metadata,
    narration,
    quality,
    render,
    research,
    script,
    sleep,
    storyboard,
    trailers,
)
from .common import JOBS, RESOLUTIONS, doctor, installed_model, read, save
from .voices import VOICES

STAGES = (
    "research",
    "script",
    "storyboard",
    "narration",
    "assets",
    "render",
    "quality",
    "metadata",
)


def validate(c):
    sleep.validate(c)
    if not c["topic"].strip() or not 1 <= c["minutes"] <= 180:
        raise ValueError("Enter a topic and duration of 1–180 minutes.")
    if not 1 <= c["fps"] <= 60 or c["resolution"] not in RESOLUTIONS:
        raise ValueError("Invalid video dimensions or frame rate")
    if c.get("encoder", "auto") not in ("auto", encoding.CPU, *encoding.GPU):
        raise ValueError("Unknown FFmpeg encoder")
    if c.get("clip_audio", "mute") not in ("auto", "mute"):
        raise ValueError("Unknown clip audio setting")
    if c["voice"] not in VOICES or c["writer"] not in ("ollama", "extract"):
        raise ValueError("Invalid writer or voice")
    if c["visual"] not in (*broll.MODES, "Editorial", "Print", "Diffusion"):
        raise ValueError("Invalid visual style")
    if not sleep.enabled(c) and not 2 <= c.get("still_seconds", 5) <= 15:
        raise ValueError("Choose a still duration of 2 to 15 seconds.")
    if c.get("require_trailer") and c["visual"] not in broll.MODES:
        raise ValueError("Trailer reviews require Sourced or Library mode.")
    if c["attempts"] < 1 or c["wpm"] < 1:
        raise ValueError("Attempts and words per minute must be positive")
    for service in ("ollama", "diffusion"):
        if not re.fullmatch(r"http://(?:localhost|127\.0\.0\.1):\d+", c[service]):
            raise ValueError("Model services must run on loopback")


def create(config, name=None):
    c = sleep.configure(config)
    validate(c)
    if c["model"] == "auto":
        c["model"] = installed_model(c)
    name = name or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:6]
    folder = job(name)
    folder.mkdir(parents=True)
    save(folder / "config.json", c)
    save(folder / "state.json", {"done": [], "status": "created"})
    return folder


def job(name):
    if not re.fullmatch("[A-Za-z0-9_-]+", name):
        raise ValueError("Invalid job name")
    return JOBS / name


def execute(folder, c, stage, log):
    def load(key):
        return read(folder / (key + ".json"))

    if stage == "research":
        return research.research(c, log)
    if stage == "script":
        return script.write(folder, c, load("research"), log)
    if stage == "storyboard":
        return storyboard.storyboard(c, load("script"))
    if stage == "narration":
        return narration.narrate(folder, c, load("storyboard"), log)
    if stage == "assets":
        return assets.assets(folder, c, load("narration"), log)
    if stage == "render":
        scenes = load("assets")
        quality.inspect_scenes(folder, c, scenes)
        render.render(folder, c, scenes, log)
        return {"file": "final.mp4", "review_plan": trailers.fingerprint(scenes)}
    if stage == "quality":
        scenes = load("assets")
        rendered = load("render").get("review_plan")
        if (rendered and rendered != trailers.fingerprint(scenes)) or (
            not rendered and trailers.audit(c, scenes)
        ):
            raise ValueError("The shot plan changed or predates trailer review. Restart render.")
        return quality.check(folder, c, scenes, log)
    return metadata.create(folder, c, load("research"), load("assets"))


def clear_chapters(folder):
    for path in [folder / "outline.json", *folder.glob("chapter-*.json")]:
        path.unlink(missing_ok=True)


def run(folder, retry=None, approve=False, notify=print, approve_trailers=False):
    with FileLock(str(folder / ".lock"), timeout=0):
        state_path = folder / "state.json"
        state = read(state_path)
        config = read(folder / "config.json")
        validate(config)

        def log(message):
            with (folder / "execution.log").open("a", encoding="utf-8") as f:
                print(datetime.now().isoformat(timespec="seconds"), message, file=f)
            notify(message)

        if retry:
            index = STAGES.index(retry)
            if index > len(state["done"]):
                raise ValueError("Complete prerequisite stages first")
            state.pop("reviewed_trailers", None)
            state.update(done=state["done"][:index], status="retry")
            save(state_path, state)
            if index <= STAGES.index("script"):
                state.pop("retimed", None)
                clear_chapters(folder)
            if retry == "render":
                for path in (folder / "parts").glob("*.mp4"):
                    path.unlink()
        return continue_job(folder, config, state, state_path, approve, log, approve_trailers)


def continue_job(folder, config, state, state_path, approve, log, approve_trailers):
    if len(state["done"]) == len(STAGES):
        log("Already complete")
        return
    log(str(doctor()))
    while len(state["done"]) < len(STAGES):
        stage = STAGES[len(state["done"])]
        if stage == "metadata":
            checks = read(folder / "quality.json")
            review = checks.get("trailer_review")
            if review:
                trailers.verify_review(folder, checks)
                if state.get("reviewed_trailers") != review:
                    if state["status"] != "trailer review" or approve_trailers not in (
                        True,
                        review,
                    ):
                        state.update(status="trailer review", stage=stage)
                        save(state_path, state)
                        log(
                            f"Check the trailer excerpts in final.mp4 and {folder / 'trailer-audit.txt'} before approval."
                        )
                        return
                    state["reviewed_trailers"] = review
        if stage == "storyboard" and config["automation"] == "Review script" and not approve:
            state.update(status="review", stage=stage)
            save(state_path, state)
            log(f"Review {folder / 'script.json'} and approve to continue.")
            return
        for attempt in range(1, config["attempts"] + 1):
            state.update(status="running", stage=stage, attempt=attempt)
            state.pop("error", None)
            save(state_path, state)
            log(f"{stage} (attempt {attempt})")
            try:
                result = execute(folder, config, stage, log)
                save(folder / f"{stage}.json", result)
                done = [*state["done"], stage]
                status = "complete" if stage == STAGES[-1] else "running"
                save(state_path, state | {"done": done, "status": status})
                state.update(done=done, status=status)
                break
            except broll.CoverageError as exc:
                log(str(exc))
                state.update(status="needs visuals", error=str(exc))
                save(state_path, state)
                return
            except Exception as exc:
                log(f"{type(exc).__name__}: {exc}")
                if (
                    isinstance(exc, narration.TimingError)
                    and config["writer"] == "ollama"
                    and config["automation"] == "Automatic"
                    and not state.get("retimed")
                    and 100 <= exc.wpm <= 240
                ):
                    log(f"Rewriting once at {exc.wpm} wpm based on measured speech")
                    state.update(done=["research"], retimed=True, stage="script")
                    save(state_path, state)
                    config["wpm"] = exc.wpm
                    save(folder / "config.json", config)
                    clear_chapters(folder)
                    break
                if attempt == config["attempts"]:
                    state.update(status="failed", error=str(exc))
                    save(state_path, state)
                    raise
                time.sleep(attempt)
    log(f"Complete: {folder / 'final.mp4'}")
