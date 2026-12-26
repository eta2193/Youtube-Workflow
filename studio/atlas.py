"""Local Qwen3-TTS narration using our synthetic Atlas audition as the reference."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from filelock import FileLock
from scipy import ndimage, signal

from .voices import SAMPLE_RATES

REFERENCE = Path(__file__).with_suffix(".wav")
TRANSCRIPT = (
    "Here's something you can try tonight. Find the Moon, and look closely at its dark side. "
    "See that faint glow? That's sunlight bouncing off the Earth."
)
RATE = SAMPLE_RATES["atlas"]
MODEL = "Qwen3-TTS-12Hz-1.7B-Base"
REVISION = "fd4b254389122332181a7c3db7f27e918eec64e3"
WEIGHTS = {
    "model.safetensors": "38fc7fc51c5e776e840414b6fd443962e9411b9654888fd7913e4da643cb857c",
    "speech_tokenizer/model.safetensors": "836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258",
}
FILES = (
    *WEIGHTS,
    "config.json",
    "generation_config.json",
    "merges.txt",
    "preprocessor_config.json",
    "tokenizer_config.json",
    "vocab.json",
    "speech_tokenizer/config.json",
    "speech_tokenizer/configuration.json",
    "speech_tokenizer/preprocessor_config.json",
)


def install_model(models):
    """Fetch the pinned checkpoint once. Completed installs need no network."""
    from huggingface_hub import hf_hub_download

    folder = models / MODEL
    folder.mkdir(parents=True, exist_ok=True)
    with FileLock(str(folder) + ".lock"):
        for name in FILES:
            path = folder / name
            if not path.is_file():
                print(f"Downloading Atlas {name}", flush=True)
                hf_hub_download("Qwen/" + MODEL, name, revision=REVISION, local_dir=folder)
            if name in WEIGHTS:
                marker = path.with_suffix(".verified")
                stat = path.stat()
                stamp = f"{WEIGHTS[name]} {stat.st_size} {stat.st_mtime_ns}"
                if marker.is_file() and marker.read_text() == stamp:
                    continue
                with path.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != WEIGHTS[name]:
                        raise ValueError(f"Atlas checksum mismatch. Remove {path} and retry setup.")
                marker.write_text(stamp)
    return folder


def soften_breath(audio):
    """Lightly reduce diffuse treble, leaving harmonics and the original timing intact."""
    if audio.size < 768:
        return audio
    freq, _, spectrum = signal.stft(audio, fs=RATE, nperseg=768, noverlap=576)
    mag = np.abs(spectrum)
    # Narrow harmonic peaks stand above the local noise floor. Protect those peaks.
    floor = ndimage.median_filter(mag, size=(11, 1))
    diffuse = np.minimum(1, floor / (mag + 1e-9))
    treble = np.clip((freq - 1600) / 2300, 0, 1)
    level = ndimage.gaussian_filter1d(np.linalg.norm(mag, axis=0), 2)
    quiet = np.clip(1 - level / (0.12 * level.max() + 1e-9), 0, 1)
    reduction_db = treble[:, None] * diffuse * (1.8 + 1.5 * quiet)
    spectrum *= 10 ** (-reduction_db / 20)
    _, result = signal.istft(spectrum, fs=RATE, nperseg=768, noverlap=576)
    return result[: audio.size]


class Atlas:
    def __init__(self, folder):
        import torch
        from qwen_tts import Qwen3TTSModel

        gpu = torch.cuda.is_available() and torch.cuda.mem_get_info()[0] >= 6 * 1024**3
        if not gpu:
            torch.set_num_threads(min(4, torch.get_num_threads()))
        self.model = Qwen3TTSModel.from_pretrained(
            str(folder.resolve()),
            device_map="cuda:0" if gpu else "cpu",
            dtype=torch.float16 if gpu and not torch.cuda.is_bf16_supported() else torch.bfloat16,
            attn_implementation="sdpa",
        )
        self.prompt = self.model.create_voice_clone_prompt(ref_audio=str(REFERENCE), ref_text=TRANSCRIPT)

    def generate(self, text):
        samples, rate = self.model.generate_voice_clone(
            text=text,
            language="English",
            voice_clone_prompt=self.prompt,
            max_new_tokens=480,
            temperature=0.75,
            subtalker_temperature=0.8,
        )
        if rate != RATE:
            raise ValueError(f"Unexpected Atlas sample rate {rate}")
        return SimpleNamespace(samples=soften_breath(samples[0]), sample_rate=rate)
