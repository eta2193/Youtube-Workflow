import hashlib
import json
import textwrap
import wave

from .assets import VIDEOS
from .common import ROOT, command
from .narration import inspect_audio
from .voices import SAMPLE_RATES


def stamp(t):
    seconds, ms = divmod(round(t * 1000), 1000)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def captions(scenes):
    cues = []
    for scene in scenes:
        lines = textwrap.wrap(scene["text"], 41)
        groups = ["\n".join(lines[i : i + 2]) for i in range(0, len(lines), 2)]
        length = sum(map(len, groups))
        start = scene["start"]
        for group in groups:
            end = start + (scene["end"] - scene["start"]) * len(group) / length
            cues.append(f"{len(cues) + 1}\n{stamp(start)} --> {stamp(end)}\n{group}\n")
            start = end
    return "\n".join(cues)


def probe(path):
    return json.loads(
        command("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path))
    )


def frames(path):
    return int(probe(path)["streams"][0]["nb_frames"])


def segment(folder, config, scene):
    path = ROOT / scene["asset"]
    w, h = map(int, config["resolution"].split("x"))
    fps, count = config["fps"], scene["frames"]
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
        "fit-v2",
    )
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
    else:
        if "offset" in scene:
            # Preserve complete panels and portraits against a defocused copy of the same still.
            fit = (
                f"split=2[bg][fg];[bg]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h},setsar=1,boxblur=18:2,eq=brightness=-0.18[back];"
                f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[front];"
                "[back][front]overlay=(W-w)/2:(H-h)/2,setsar=1"
            )
        progress = f"on/{max(1, count - 1)}"
        if scene["motion"] == "pull":
            progress = f"(1-{progress})"
        filters = (
            f"{fit},format=yuv444p,zoompan=z='1+0.075*{progress}':"
            f"x='(iw-iw/zoom)*0.55':y='(ih-ih/zoom)/2':d={count}:s={w}x{h}:fps={fps}"
        )
        if scene.get("credit", {}).get("kind") == "comic":
            filters = filters.replace("1+0.075*", "1+0*")
    if scene["transition"] == "fade":
        filters += f",fade=t=in:s=0:n={max(1, min(count // 3, round(fps * 0.35)))}"
    tmp = dest.with_suffix(".partial.mp4")
    command(
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-filter_threads",
        "1",
        *inputs,
        "-an",
        "-vf",
        filters,
        "-frames:v",
        str(count),
        "-c:v",
        "libx264",
        "-threads",
        "3",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-video_track_timescale",
        str(fps * 1000),
        str(tmp),
    )
    if frames(tmp) != count:
        raise ValueError(f"Incomplete segment for {path.name}")
    tmp.replace(dest)
    return name


def render(folder, config, scenes, log):
    parts = folder / "parts"
    parts.mkdir(exist_ok=True)
    entries = []
    for i, scene in enumerate(scenes):
        if i % 10 == 0:
            log(f"Rendering {i + 1}/{len(scenes)}")
        for shot in scene.get("shots", [scene]):
            entries.append(f"file '{segment(parts, config, shot)}'")
    manifest = parts / "concat.txt"
    manifest.write_text("\n".join(entries) + "\n", encoding="ascii")
    captions_path = folder / "subtitles.srt"
    captions_path.write_text(captions(scenes), encoding="utf-8")
    duration = config["minutes"] * 60
    rate = SAMPLE_RATES[config["voice"]]
    tempo = sum(s["samples"] for s in scenes) / rate / duration
    wav = folder / "speech.wav"
    with wave.open(str(wav), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        for scene in scenes:
            path = folder / scene["audio"]
            if inspect_audio(path, rate) != scene["samples"]:
                raise ValueError("Speech length changed. Retry narration.")
            with wave.open(str(path)) as source:
                out.writeframesraw(source.readframes(scene["samples"]))
    tmp = folder / "final.partial.mp4"
    log("Normalizing speech and muxing subtitles")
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
        "-i",
        str(captions_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-map",
        "2:s:0",
        "-c:v",
        "copy",
        "-c:s",
        "mov_text",
        "-metadata:s:s:0",
        "language=eng",
        "-af",
        f"atempo={tempo},loudnorm=I=-16:TP=-1.5:LRA=9,aresample=48000,apad,atrim=duration={duration}",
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
