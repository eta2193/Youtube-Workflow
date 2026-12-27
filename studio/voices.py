import hashlib
import tarfile
import tempfile
from pathlib import Path

import requests
from filelock import FileLock

MODELS = Path(__file__).resolve().parents[1] / "models"
PIPER = {
    "ljspeech": "3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba",
    "lessac": "9e3febfacf0abf4270172d2958bcec246032b7e88efc2720840cc80c93de334e",
}
FAST = {"supertonic-m1": "M1", "supertonic-m3": "M3", "supertonic-m5": "M5"}
SAMPLE_RATES = {**dict.fromkeys(FAST, 44100), "atlas": 24000, **dict.fromkeys(PIPER, 22050)}
VOICES = tuple(SAMPLE_RATES)


def install(name):
    if name in FAST:
        from .fast_voice import install_model

        return install_model(MODELS)

    if name == "atlas":
        from .atlas import install_model

        return install_model(MODELS)
    if name not in PIPER:
        raise ValueError(f"Unknown voice: {name}")
    folder = f"vits-piper-en_US-{name}-medium"
    dest = MODELS / folder
    MODELS.mkdir(exist_ok=True)
    with FileLock(str(dest) + ".lock"):
        if dest.is_dir():
            return dest
        with tempfile.TemporaryDirectory(dir=MODELS) as tmp:
            archive = Path(tmp) / "voice.tar.bz2"
            url = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{folder}.tar.bz2"
            with requests.get(url, stream=True, timeout=90) as response:
                response.raise_for_status()
                with archive.open("wb") as out:
                    for block in response.iter_content(1024 * 1024):
                        out.write(block)
            with archive.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != PIPER[name]:
                    raise ValueError("Voice checksum mismatch")
            with tarfile.open(archive) as tar:
                tar.extractall(tmp, filter="data")
            (Path(tmp) / folder).rename(dest)
    return dest


def speaker(name):
    if name in FAST:
        from .fast_voice import FastVoice

        return FastVoice(install(name), FAST[name])

    if name == "atlas":
        from .atlas import Atlas

        return Atlas(install(name))

    import sherpa_onnx as s

    folder = install(name)
    vits = s.OfflineTtsVitsModelConfig(
        model=str(next(folder.glob("*.onnx"))),
        tokens=str(folder / "tokens.txt"),
        data_dir=str(folder / "espeak-ng-data"),
    )
    config = s.OfflineTtsConfig(model=s.OfflineTtsModelConfig(vits=vits, num_threads=2))
    if not config.validate():
        raise ValueError(f"Invalid Piper voice in {folder}")
    return s.OfflineTts(config)
