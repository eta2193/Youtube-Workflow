import hashlib
import wave

import numpy as np

from .voices import speaker

RATE = 22050


class TimingError(ValueError):
    def __init__(self, natural, seconds, wpm):
        self.wpm = round(wpm * seconds / natural)
        super().__init__(
            f"Natural duration {natural:.1f}s vs {seconds}s. "
            f"Adjust script length or set wpm near {self.wpm} and retry script."
        )


def inspect_audio(path):
    with wave.open(str(path)) as f:
        frames = f.getnframes()
        raw = f.readframes(frames)
        if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1, RATE, 2):
            raise ValueError("Unexpected PCM format")
        if len(raw) != frames * 2 or not frames:
            raise ValueError("Truncated or missing narration")
        if np.std(np.frombuffer(raw, dtype="<i2")) < 30:
            raise ValueError(f"Silent narration in {path}")
    return frames


def narrate(folder, config, scenes, log):
    cache = folder / "speech"
    cache.mkdir(exist_ok=True)
    tts = None
    total = 0
    for i, scene in enumerate(scenes):
        key = hashlib.sha256((config["voice"] + "|" + scene["text"]).encode()).hexdigest()
        path = cache / (key + ".wav")
        try:
            frames = inspect_audio(path)
        except (OSError, EOFError, wave.Error, ValueError):
            if tts is None:
                tts = speaker(config["voice"])
            result = tts.generate(scene["text"])
            audio = np.asarray(result.samples, dtype=np.float32)
            if result.sample_rate != RATE or not audio.size or np.std(audio) < 0.001:
                raise ValueError(f"Failed speech synthesis for scene {i + 1}")
            audio = audio * (0.91 / np.abs(audio).max())
            tmp = path.with_suffix(".tmp")
            with wave.open(str(tmp), "wb") as out:
                out.setparams((1, 2, RATE, 0, "NONE", ""))
                out.writeframes((audio * 32767).astype("<i2").tobytes())
                out.writeframes(bytes(2 * int(RATE * 0.19)))
            tmp.replace(path)
            frames = inspect_audio(path)
        scene.update(audio=str(path.relative_to(folder)), samples=frames)
        total += frames
        if i % 10 == 0:
            log(f"Speech {i + 1}/{len(scenes)}")
    seconds = config["minutes"] * 60
    tempo = total / RATE / seconds
    if not 0.75 <= tempo <= 1.30:
        raise TimingError(total / RATE, seconds, config["wpm"])
    fps = config["fps"]
    elapsed = frame = 0
    for scene in scenes:
        elapsed += scene["samples"]
        end = round(elapsed * seconds * fps / total)
        scene.update(start=frame / fps, frames=end - frame, end=end / fps)
        frame = end
    log(f"Natural duration {total / RATE:.1f}s, tempo {tempo:.3f}")
    return scenes
