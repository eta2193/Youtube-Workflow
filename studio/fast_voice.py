"""Supertonic 3 English narration using the local CPU."""

import hashlib
from types import SimpleNamespace

from filelock import FileLock

REVISION = "724fb5abbf5502583fb520898d45929e62f02c0b"
FILES = {
    "LICENSE": "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f",
    "onnx/duration_predictor.onnx": "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db",
    "onnx/text_encoder.onnx": "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff",
    "onnx/tts.json": "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09",
    "onnx/unicode_indexer.json": "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f",
    "onnx/vector_estimator.onnx": "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
    "onnx/vocoder.onnx": "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba",
    "voice_styles/M1.json": "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b",
    "voice_styles/M3.json": "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b",
    "voice_styles/M5.json": "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2",
}


def install_model(models):
    from huggingface_hub import hf_hub_download

    folder = models / "supertonic3"
    models.mkdir(exist_ok=True)
    with FileLock(str(folder) + ".lock"):
        for name, expected in FILES.items():
            path = folder / name
            if not path.is_file():
                print(f"Downloading Supertonic 3 {name}", flush=True)
                hf_hub_download("Supertone/supertonic-3", name, revision=REVISION, local_dir=folder)
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    raise ValueError(
                        f"Supertonic checksum mismatch. Remove {path} and retry setup."
                    )
    return folder


class FastVoice:
    def __init__(self, folder, style):
        from supertonic import TTS

        self.engine = TTS(
            model="supertonic-3",
            model_dir=folder,
            auto_download=False,
            intra_op_num_threads=2,
            inter_op_num_threads=1,
        )
        self.style = self.engine.get_voice_style(style)

    def predicted_seconds(self, text):
        """Use the pinned Supertonic duration model before doing expensive synthesis."""
        from supertonic.pipeline import DEFAULT_MAX_CHUNK_LENGTH, chunk_text

        model = self.engine.model
        chunks = chunk_text(text, DEFAULT_MAX_CHUNK_LENGTH)
        total = 0.0
        for chunk in chunks:
            ids, mask = model.text_processor([chunk], "en")
            duration = model.dp_ort.run(
                None, {"text_ids": ids, "style_dp": self.style.dp, "text_mask": mask}
            )[0]
            total += float(duration.reshape(-1)[0])
        return total, 0.22 * (len(chunks) - 1)

    def generate(self, text, speed=1.0):
        audio, _ = self.engine.synthesize(
            text,
            voice_style=self.style,
            lang="en",
            speed=speed,
            total_steps=8,
            silence_duration=0.22,
        )
        return SimpleNamespace(samples=audio.reshape(-1), sample_rate=self.engine.sample_rate)
