"""Local CLIP ranking for cleared files. The cache contains vectors, never audio."""

import hashlib
import subprocess

import numpy as np
from PIL import Image, ImageOps

from .common import ROOT

MODEL = ROOT / "models" / "clip"
REVISION = "6b7c523703ae26e39be4b03774966f8571c7f523"


def normalized(value):
    return value / np.maximum(np.linalg.norm(value, axis=-1, keepdims=True), 1e-8)


class Clip:
    def __init__(self, offline=False):
        import onnxruntime as rt
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        def file(name):
            path = MODEL / name
            if not path.is_file():
                if offline:
                    raise FileNotFoundError("Run the visual model setup first")
                hf_hub_download("Xenova/clip-vit-base-patch32", name, revision=REVISION, local_dir=MODEL)
            return str(path)

        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 2
        self.tokenizer = Tokenizer.from_file(file("tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=77)
        self.vision, self.text = [
            rt.InferenceSession(
                file(f"onnx/{name}_model_quantized.onnx"), opts, providers=["CPUExecutionProvider"]
            )
            for name in ("vision", "text")
        ]

    def query(self, text):
        tokens = np.asarray([self.tokenizer.encode(text).ids], dtype=np.int64)
        return normalized(self.text.run(None, {"input_ids": tokens})[0])[0]

    def embed(self, pixels):
        x = pixels.astype(np.float32) / 255
        x = (x - [0.48145466, 0.4578275, 0.40821073]) / [0.26862954, 0.26130258, 0.27577711]
        x = x.transpose(0, 3, 1, 2).astype("float32")
        return normalized(self.vision.run(None, {"pixel_values": x})[0])

    def index(self, path, video):
        stat = path.stat()
        key = hashlib.sha256(f"{REVISION}/{path}/{stat.st_size}/{stat.st_mtime_ns}".encode()).hexdigest()
        cache = ROOT / ".cache" / "vision" / (key + ".npy")
        if cache.exists():
            return np.load(cache, allow_pickle=False)
        if video:
            # Five-second windows, at most one feature vector per window, no soundtrack.
            cmd = [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-an",
                "-vf",
                "fps=1/5:round=up,scale=224:224:force_original_aspect_ratio=increase,crop=224:224",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ]
            rows = []
            with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
                try:
                    while data := proc.stdout.read(224 * 224 * 3 * 8):
                        rows.append(
                            self.embed(np.frombuffer(data, dtype=np.uint8).reshape(-1, 224, 224, 3))
                        )
                finally:
                    if proc.poll() is None and not proc.stdout.closed:
                        proc.stdout.close()
                if proc.wait() or not rows:
                    raise ValueError(f"Unable to sample {path.name}")
            vectors = np.concatenate(rows)
        else:
            with Image.open(path) as image:
                pixels = ImageOps.fit(
                    ImageOps.exif_transpose(image).convert("RGB"),
                    (224, 224),
                    method=Image.Resampling.BICUBIC,
                )
                vectors = self.embed(np.asarray(pixels)[None])
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.save(cache, vectors, allow_pickle=False)
        return vectors
