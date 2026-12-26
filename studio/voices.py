import hashlib
import tarfile
import tempfile
from pathlib import Path

import requests
from filelock import FileLock

MODELS = Path(__file__).resolve().parents[1] / "models"
VOICES = {
    "ljspeech": "3dfb4b759d8be032a4903a9538d128b0fda2a06ab1de6cbc2d93a97e2dd83dba",
    "lessac": "9e3febfacf0abf4270172d2958bcec246032b7e88efc2720840cc80c93de334e",
}


def install(name):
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
                if hashlib.file_digest(f, "sha256").hexdigest() != VOICES[name]:
                    raise ValueError("Voice checksum mismatch")
            with tarfile.open(archive) as tar:
                tar.extractall(tmp, filter="data")
            (Path(tmp) / folder).rename(dest)
    return dest


def speaker(name):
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
