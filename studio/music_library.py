"""Local, credited WAV recordings for the sleep music bed."""

import hashlib
import wave

import numpy as np

from . import assets
from .common import read


def tracks():
    from .broll import cleared

    folder = assets.LIBRARY / "music"
    for path in sorted(folder.glob("*.wav")):
        sidecar = path.with_suffix(".wav.json")
        if any(p.is_symlink() or not p.is_file() for p in (path, sidecar)):
            continue
        try:
            info = read(sidecar)
        except (OSError, ValueError):
            continue
        if not isinstance(info, dict) or info.get("approved") is not True:
            continue
        fields = ("title", "author", "source", "license")
        if all(isinstance(info.get(k), str) and info[k].strip() for k in fields) and cleared(info):
            yield path, " — ".join(info[k].strip() for k in fields)


def select(name):
    for path, credit in tracks():
        if path.name == name:
            try:
                with wave.open(str(path), "rb") as src:
                    if (
                        src.getnchannels() in (1, 2)
                        and src.getsampwidth() == 2
                        and src.getframerate() in (44100, 48000)
                        and 30 <= src.getnframes() / src.getframerate() <= 1200
                    ):
                        with path.open("rb") as file:
                            fingerprint = hashlib.file_digest(file, "sha256").hexdigest()
                        return path, {"credit": credit, "sha256": fingerprint}
            except (EOFError, wave.Error, OSError):
                pass
            raise ValueError(
                "Choose a 30 second to 20 minute 16-bit 44.1/48 kHz mono or stereo PCM WAV."
            )
    raise ValueError("Choose an approved WAV from library/music, ambient or off.")


def loop(folder, config):
    path, info = select(config["sleep_music"])
    if info != config["music_record"]:
        raise ValueError("Music file or credits changed. Restore them or create a new job.")
    dest = folder / "music-loop.wav"
    with wave.open(str(path), "rb") as src, wave.open(str(dest), "wb") as out:
        channels, _, rate, count, *_ = src.getparams()
        overlap = 12 * rate
        out.setparams((channels, 2, rate, 0, "NONE", ""))

        def take(frames):
            data = src.readframes(frames)
            if len(data) != frames * channels * 2:
                raise ValueError("Truncated music file.")
            return data

        head = take(overlap)
        # Start after the overlap. Stream the middle without holding the entire track.
        middle = count - 2 * overlap
        while middle:
            n = min(rate, middle)
            out.writeframesraw(take(n))
            middle -= n
        tail = take(overlap)
        fade = np.linspace(0, 1, overlap, dtype=np.float32)[:, None]
        a, b = [np.frombuffer(data, dtype="<i2").reshape(-1, channels) for data in (tail, head)]
        out.writeframesraw(((1 - fade) * a + fade * b).astype("<i2").tobytes())
    return dest
