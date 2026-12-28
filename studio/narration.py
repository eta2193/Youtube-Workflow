import hashlib
import time
import wave

import numpy as np

from . import trailers
from .voices import SAMPLE_RATES, speaker


class TimingError(ValueError):
    def __init__(self, natural, seconds, wpm):
        self.wpm = round(wpm * seconds / natural)
        super().__init__(
            f"Natural duration {natural:.1f}s vs {seconds}s. "
            f"Adjust script length or set wpm near {self.wpm} and retry script."
        )


def inspect_audio(path, rate=22050, *, check_gaps=False):
    with wave.open(str(path)) as f:
        frames = f.getnframes()
        raw = f.readframes(frames)
        if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1, rate, 2):
            raise ValueError("Unexpected PCM format")
        if len(raw) != frames * 2 or not frames:
            raise ValueError("Truncated or missing narration")
        pcm = np.frombuffer(raw, dtype="<i2")
        if np.std(pcm) < 30:
            raise ValueError(f"Silent narration in {path}")
        if check_gaps:
            # Check the dry speech before ambience can mask a missing passage.
            window = rate // 10
            blocks = pcm[: frames // window * window].reshape(-1, window)
            active = (blocks.max(axis=1) > 100) | (blocks.min(axis=1) < -100)
            edges = np.flatnonzero(np.r_[True, active, True])
            if np.any(np.diff(edges) > 40):
                raise ValueError(f"Unexpected gap in narration in {path}")
    return frames


def narrate(folder, config, scenes, log):
    from . import broll, sleep

    planned = []
    if config["visual"] in broll.MODES:
        log("Checking visual coverage before speech synthesis")
        planned = broll.source(folder, config, [s.copy() for s in scenes], log, estimate=True)
    if sleep.enabled(config):
        return sleep.narrate(folder, config, scenes, log)
    cache = folder / "speech"
    cache.mkdir(exist_ok=True)
    rate = SAMPLE_RATES[config["voice"]]
    tts = None
    total = 0
    for i, scene in enumerate(scenes):
        cue = trailers.dialogue(config, scene, planned[i]["shots"][0]) if planned else None
        if planned and planned[i].get("pause"):
            scene["pause"] = planned[i]["pause"]
        line = cue["lead"] if cue else scene["text"]
        key = hashlib.sha256((config["voice"] + "|" + line).encode()).hexdigest()
        path = cache / (key + ".wav")
        try:
            frames = inspect_audio(path, rate)
        except (OSError, EOFError, wave.Error, ValueError):
            if tts is None:
                log(f"Loading narrator {config['voice']}")
                tts = speaker(config["voice"])
            started = time.monotonic()
            result = tts.generate(line)
            audio = np.asarray(result.samples, dtype=np.float32)
            if (
                result.sample_rate != rate
                or not audio.size
                or not np.isfinite(audio).all()
                or np.std(audio) < 0.001
            ):
                raise ValueError(f"Failed speech synthesis for scene {i + 1}")
            audio = audio * (0.91 / np.abs(audio).max())
            tmp = path.with_suffix(".tmp")
            with wave.open(str(tmp), "wb") as out:
                out.setparams((1, 2, rate, 0, "NONE", ""))
                out.writeframes((audio * 32767).astype("<i2").tobytes())
                out.writeframes(bytes(2 * int(rate * 0.19)))
            tmp.replace(path)
            frames = inspect_audio(path, rate)
            if config["voice"] == "atlas" or i % 10 == 0:
                log(
                    f"{config['voice']} generated {frames / rate:.1f}s of speech in {time.monotonic() - started:.1f}s"
                )
        if cue:
            # Replace just the quoted words. The narrator never competes with the source line.
            data = trailers.extract_line(cue, rate)
            scene.update(dialogue=cue, quote_start=frames, quote_end=frames + len(data) // 2)
            with wave.open(str(path)) as source:
                intro = source.readframes(frames)
            path = cache / f"dialogue-{i}.wav"
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, rate, 0, "NONE", ""))
                out.writeframes(intro + data + bytes(2 * int(rate * 0.14)))
            frames = inspect_audio(path, rate)
        scene.update(audio=str(path.relative_to(folder)), samples=frames)
        total += frames
        if config["voice"] == "atlas" or i % 10 == 0:
            log(f"Speech {i + 1}/{len(scenes)}")
    seconds = speaking_time(config, scenes)
    tempo = total / rate / seconds
    if not 0.75 <= tempo <= 1.30:
        raise TimingError(total / rate, seconds, config["wpm"])
    return align(config, scenes, total, rate, log)


def speaking_time(config, scenes):
    seconds = (
        config["minutes"] * 60
        - sum(s.get("pause", {}).get("frames", 0) for s in scenes) / config["fps"]
    )
    if seconds <= 0:
        raise ValueError("Clip speech exceeds the target duration.")
    return seconds


def align(config, scenes, total, rate, log):
    seconds = speaking_time(config, scenes)
    tempo = total / rate / seconds
    fps = config["fps"]
    elapsed = frame = reserved = 0
    for scene in scenes:
        elapsed += scene["samples"]
        reserved += scene.get("pause", {}).get("frames", 0)
        end = round(elapsed * seconds * fps / total) + reserved
        scene.update(start=frame / fps, frames=end - frame, end=end / fps)
        frame = end
    log(f"Natural duration {total / rate:.1f}s, tempo {tempo:.3f}")
    return scenes
