import hashlib
import json
import shutil
import time
import wave

from . import ambience, clip_audio, encoding, sleep_visuals, trailers
from .assets import IMAGES, VIDEOS
from .common import ROOT, command, save
from .narration import inspect_audio
from .voices import SAMPLE_RATES


def stamp(t):
    seconds, ms = divmod(round(t * 1000), 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def probe(path):
    return json.loads(
        command("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path))
    )


def frames(path):
    return int(probe(path)["streams"][0]["nb_frames"])


def focus(shot):
    return shot.get("focus", shot.get("credit", {}).get("focus"))


def photo_filter(shot, width, height):
    """Frame one photograph around a normalized point, clamping crops at the edges."""
    point = focus(shot)
    if point is None:
        point = (0.5, 0.5, 1)
    if (
        not isinstance(point, (list, tuple))
        or len(point) != 3
        or not all(type(v) in (int, float) for v in point)
    ):
        raise ValueError("Photo focus requires [x, y, zoom]")
    x, y, zoom = point
    if not (0 <= x <= 1 and 0 <= y <= 1 and 1 <= zoom <= 10):
        raise ValueError("Photo focus must be within the frame and zoom within 1–10")
    return (
        f"crop=w='min(iw,ih*{width}/{height})/{zoom}':h='min(ih,iw*{height}/{width})/{zoom}':"
        f"x='iw*{x}-ow/2':y='ih*{y}-oh/2',scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p"
    )


def paired_photo(shot):
    from .broll import cleared

    other = shot.get("beside")
    if other is None:
        return None
    for item in (shot, other):
        meta = item.get("credit", {})
        if (
            (ROOT / item["asset"]).suffix.lower() not in IMAGES
            or trailers.is_trailer(meta)
            or not cleared(meta)
            or not meta.get("source")
            or not meta.get("license")
            or item.get("source_label")
        ):
            raise ValueError("Comparisons require two credited, permitted still images")
    return ROOT / other["asset"]


def draw_circle(point, width, height, fps, count):
    """Draw the stroke on a small transparent layer, then place it in screen coordinates."""
    x, y, radius = point
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0.02 <= radius <= 0.45):
        raise ValueError("Invalid circle coordinates")
    size = max(16, round(radius * height * 1.1) * 2)
    delay = min(round(fps * 0.45), count // 6)
    stroke = max(1, min(round(fps * 0.7), count // 3))
    return (
        "[base];color=c=black:s=256x256:r=" + str(fps) + ",format=rgba,"
        "geq=r=255:g=195:b=48:a='245*between(hypot(X-128,Y-128),111,119)"
        f"*lte(mod(atan2(Y-128,X-128)+2.5*PI,2*PI),2*PI*(N-{delay})/{stroke})',"
        f"scale={size}:{size},format=yuva420p[ring];[base][ring]"
        f"overlay=x={round(x * width) - size // 2}:y={round(y * height) - size // 2}:shortest=1"
    )


def slow_move(count, w, h, fps, pull=False):
    # Ease both ends. Work at full chroma resolution to avoid two-pixel jumps.
    t = f"on/{max(1, count - 1)}"
    ease = f"(1-cos(PI*{t}))/2"
    if pull:
        ease = f"(1-{ease})"
    return (
        f"format=yuv444p,zoompan=z='1+0.045*{ease}':"
        f"x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={count}:s={w}x{h}:fps={fps}"
    )


def segment(folder, config, scene, encoder=encoding.CPU):
    path = ROOT / scene["asset"]
    w, h = map(int, config["resolution"].split("x"))
    fps, count = config["fps"], scene["frames"]
    other = paired_photo(scene)
    meta = scene.get("credit", {})
    circle = meta.get("circle")
    push = meta.get("push")
    resting = "sleep_transition" in scene
    if resting:
        circle = push = None
    if circle and (other or path.suffix.lower() not in IMAGES):
        raise ValueError("Circle annotations need a single still")
    key = (
        scene["asset"],
        path.stat().st_mtime_ns,
        path.stat().st_size,
        w,
        h,
        fps,
        count,
        scene["motion"],
        scene["transition"],
        scene.get("offset"),
        scene.get("credit", {}).get("kind"),
        scene.get("source_label"),
        "fit-v3",
        encoding.options(encoder, fps),
    )
    if other or focus(scene) is not None or scene["motion"] == "hold":
        right = None
        if other:
            stat = other.stat()
            right = (str(other), stat.st_mtime_ns, stat.st_size, focus(scene["beside"]))
        key = (focus(scene), right, *key)
    if circle or push or (path.suffix.lower() in IMAGES and scene["motion"] != "hold"):
        key += ("gentle-v1", circle, push)
    if resting:
        key += sleep_visuals.key(scene)
    name = hashlib.sha256(str(key).encode()).hexdigest() + ".mp4"
    dest = folder / name
    if dest.exists():
        try:
            if frames(dest) == count:
                return name
        except (RuntimeError, ValueError, KeyError, IndexError):
            pass
    inputs = ["-i", str(path)]
    fit = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
    if path.suffix.lower() in VIDEOS:
        if "offset" in scene:
            if count > 5 * fps:
                raise ValueError("Video excerpts must be five seconds or shorter")
            inputs = ["-ss", str(scene["offset"]), *inputs]
        else:
            inputs = ["-stream_loop", "-1", *inputs]
        filters = f"fps={fps},{fit}"
    elif other or focus(scene) is not None or scene["motion"] == "hold" or circle or push:
        if other:
            inputs.extend(["-i", str(other)])
            left = w // 4 * 2
            filters = (
                f"[0:v]{photo_filter(scene, left, h)}[left];"
                f"[1:v]{photo_filter(scene['beside'], w - left, h)}[right];"
                "[left][right]hstack=inputs=2"
            )
        else:
            filters = photo_filter(scene, w, h)
        if push and not other and not circle:
            filters += "," + slow_move(count, w, h, fps)
        else:
            filters += f",loop=loop=-1:size=1:start=0,settb=1/{fps},setpts=N"
            if circle:
                filters += draw_circle(circle, w, h, fps, count)
    else:
        if "offset" in scene:
            # Preserve complete panels and portraits against a defocused copy of the same still.
            fit = (
                f"split=2[bg][fg];[bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},setsar=1,boxblur=18:2,eq=brightness=-0.18[back];"
                f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[front];"
                "[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1"
            )
        filters = fit + "," + slow_move(count, w, h, fps, scene["motion"] == "pull")
        if scene.get("credit", {}).get("kind") == "comic":
            # Cache the fitted panel once instead of scaling it for every output frame.
            filters = f"{fit},format=yuv420p,loop=loop=-1:size=1:start=0,settb=1/{fps},setpts=N"
    if scene["transition"] == "fade":
        filters += f",fade=t=in:s=0:n={max(1, min(count // 3, round(fps * 0.35)))}"
    video_filters = ["-vf", filters]
    if resting:
        inputs, video_filters = sleep_visuals.filters(scene, w, h, fps)
    elif other:
        video_filters = [
            "-filter_complex_threads",
            "2",
            "-filter_complex",
            filters + "[v]",
            "-map",
            "[v]",
        ]
    elif scene.get("source_label"):
        card = dest.with_suffix(".credit.png")
        trailers.credit_card(card, scene["source_label"], w, h)
        inputs.extend(["-i", str(card)])
        video_filters = [
            "-filter_complex_threads",
            "2",
            "-filter_complex",
            f"[0:v]{filters}[base];[base][1:v]overlay=x={w // 40}:y={h // 25}:eof_action=repeat[v]",
            "-map",
            "[v]",
        ]
    tmp = dest.with_suffix(".partial.mp4")
    command(
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-filter_threads",
        "2",
        *inputs,
        "-an",
        *video_filters,
        "-frames:v",
        str(count),
        "-r",
        str(fps),
        *encoding.options(encoder, fps),
        "-movie_timescale",
        str(fps * 1000),
        "-video_track_timescale",
        str(fps * 1000),
        str(tmp),
    )
    if frames(tmp) != count:
        raise ValueError(f"Incomplete segment for {path.name}")
    tmp.replace(dest)
    return name


def timeline(entries, fps):
    """FFmpeg concat durations use microseconds. Round boundaries, not individual clips."""
    lines = []
    elapsed = start = 0
    for name, count in entries:
        elapsed += count
        end = round(elapsed * 1_000_000 / fps)
        lines.extend([f"file '{name}'", f"duration {(end - start) / 1_000_000:.6f}"])
        start = end
    return "\n".join(lines) + "\n"


def render_track(parts, config, shots, encoder, log):
    entries = []
    fps = config["fps"]
    total = sum(shot["frames"] for shot in shots)
    done = size = 0
    start = last = time.monotonic()
    log(f"Rendering {len(shots)} shots at {config['resolution']} / {fps} fps with {encoder}")
    for i, shot in enumerate(shots, 1):
        name = segment(parts, config, shot, encoder)
        entries.append((name, shot["frames"]))
        size += (parts / name).stat().st_size
        done += shot["frames"]
        now = time.monotonic()
        if i == 1 or i == len(shots) or now - last >= 30:
            last = now
            speed = done / max(now - start, 0.001)
            log(
                f"Video {i}/{len(shots)} shots · {done / total:.0%} · {speed:.1f} frames/s including cache · "
                f"about {(total - done) / speed / 60:.1f} min of encoding left"
            )
    manifest = parts / "concat.txt"
    manifest.write_text(timeline(entries, fps), encoding="ascii")
    return manifest, size


def render(folder, config, scenes, log):
    trailers.audit(config, scenes)
    parts = folder / "parts"
    parts.mkdir(exist_ok=True)
    shots = [shot for scene in scenes for shot in scene.get("shots", [scene])]
    if config.get("preset") == "sleep":
        shots = sleep_visuals.timeline(shots, config)
    fps = config["fps"]
    duration = config["minutes"] * 60
    if sum(shot["frames"] for shot in shots) != round(fps * duration):
        raise ValueError("Shot duration does not match the requested frame count")
    started = time.monotonic()
    encoder = encoding.select(config, log)
    try:
        manifest, size = render_track(parts, config, shots, encoder, log)
    except RuntimeError as exc:
        if (
            encoder == encoding.CPU
            or config.get("encoder", "auto") != "auto"
            or "No space left" in str(exc)
        ):
            raise
        # Never concatenate segments with different H.264 encoding parameters.
        log(f"{encoder} failed ({exc}). Rebuilding the video track with {encoding.CPU}.")
        encoder = encoding.CPU
        manifest, size = render_track(parts, config, shots, encoder, log)
    encoded = time.monotonic()
    assemble(folder, config, scenes, manifest, size, log)
    stats = {
        "encoder": encoder,
        "resolution": config["resolution"],
        "fps": fps,
        "shots": len(shots),
        "frames": round(fps * duration),
        "track_seconds": round(encoded - started, 3),
        "assembly_seconds": round(time.monotonic() - encoded, 3),
        "track_bytes": size,
        "output_bytes": (folder / "final.mp4").stat().st_size,
    }
    save(folder / "render-stats.json", stats)
    return stats


def assemble(folder, config, scenes, manifest, size, log):
    """Join encoded shots without re-encoding video or buffering an entire show."""
    fps = config["fps"]
    duration = config["minutes"] * 60
    rate = SAMPLE_RATES[config["voice"]]
    samples = sum(s["samples"] for s in scenes)
    sound = clip_audio.audible(shot for scene in scenes for shot in scene.get("shots", []))
    required = (
        (duration * clip_audio.RATE * 2 if sound else 0)
        + size
        + samples * 2
        + duration * 16_000
        + 64 * 1024**2
    )
    if config.get("preset") == "sleep" and config.get("music_record"):
        required += 1200 * 48000 * 4
    if shutil.disk_usage(folder).free < required:
        raise OSError(
            f"Need {required / 2**30:.2f} GiB free to assemble the MP4. Free space and resume to reuse encoded shots."
        )
    tempo = samples / rate / duration
    resting = config.get("preset") == "sleep"
    if resting and (abs(tempo - 1) > 0.03 or sound):
        raise ValueError("Sleep timing or sound changed. Restart narration.")
    timed = any(scene.get("pause") for scene in scenes)
    wav = folder / "speech.wav"
    with wave.open(str(wav), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        for scene in scenes:
            path = folder / scene["audio"]
            if inspect_audio(path, rate) != scene["samples"]:
                raise ValueError("Speech length changed. Retry narration.")
            if timed:
                out.writeframesraw(clip_audio.timed_speech(path, scene, fps, rate))
            else:
                with wave.open(str(path)) as source:
                    out.writeframesraw(source.readframes(scene["samples"]))
    tmp = folder / "final.partial.mp4"
    log("Normalizing speech and muxing video and audio")
    retime = "" if timed else f"atempo={tempo},"
    speech = f"{retime}loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000,apad,atrim=duration={duration}"
    if resting:
        dual_mono = "true" if config["sleep_music"] != "off" else "false"
        speech = (
            f"atempo={tempo},loudnorm=I=-18:TP=-2:LRA=6:dual_mono={dual_mono},"
            f"aresample=48000,apad,atrim=duration={duration}"
        )
    inputs = []
    filters = ["-af", speech]
    track = "1:a:0"
    if resting and config["sleep_music"] != "off":
        inputs, filters, track = ambience.mix(folder, config, speech, duration, log)
    elif sound:
        effects = clip_audio.bed(folder, config, scenes)
        inputs = ["-f", "s16le", "-ar", str(clip_audio.RATE), "-ac", "1", "-i", str(effects)]
        track = "[mixed]"
        filters = [
            "-filter_complex",
            f"[1:a]{speech}[voice];[voice][2:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.90:level=false:latency=true,atrim=duration={duration}[mixed]",
        ]

    command(
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "1",
        "-i",
        str(manifest),
        "-i",
        str(wav),
        *inputs,
        "-map",
        "0:v:0",
        "-map",
        track,
        "-c:v",
        "copy",
        "-movie_timescale",
        str(fps * 1000),
        "-sn",
        *filters,
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(tmp),
    )
    tmp.replace(folder / "final.mp4")
    wav.unlink()
    if sound:
        effects.unlink()
