import hashlib
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from studio import atlas, narration, voices
from studio.__main__ import main
from studio.common import defaults
from studio.web import app


class AtlasTest(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(defaults()["voice"], "supertonic-m1")
        html = app.test_client().get("/").get_data(as_text=True)
        self.assertIn('<option value="atlas">Atlas</option>', html)
        self.assertIn('<option value="supertonic-m1" selected>Supertonic M1</option>', html)
        for name in voices.FAST:
            self.assertIn(f'src="/static/{name}.mp3"', html)
        self.assertIn('src="/static/atlas.mp3"', html)
        with app.test_client().get("/static/atlas.mp3") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "audio/mpeg")
        self.assertNotIn("voice:'ljspeech'", html)
        with (
            patch("sys.argv", ["studio", "demo"]),
            patch("studio.__main__.create") as create,
            patch("studio.__main__.run"),
        ):
            main()
        self.assertEqual(create.call_args.args[0]["voice"], "supertonic-m1")

    def test_breath_reduction(self):
        with wave.open(str(atlas.REFERENCE)) as f:
            self.assertEqual((f.getframerate(), f.getnchannels(), f.getsampwidth()), (24000, 1, 2))
            before = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype("float32") / 32768
        after = atlas.soften_breath(before)
        self.assertEqual(before.shape, after.shape)
        self.assertTrue(np.isfinite(after).all())
        hz = np.fft.rfftfreq(len(before), 1 / atlas.RATE)
        original = abs(np.fft.rfft(before)) ** 2
        adjusted = abs(np.fft.rfft(after)) ** 2

        def change(band):
            return 10 * np.log10(adjusted[band].sum() / original[band].sum())

        self.assertAlmostEqual(change(hz < 1500), 0, delta=0.05)
        self.assertTrue(-2 < change(hz > 4000) < -0.5)

    def test_install_offline_and_corruption(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("huggingface_hub.hf_hub_download") as fetch,
            patch.object(atlas, "WEIGHTS", {"model.safetensors": hashlib.sha256(b"model").hexdigest()}),
        ):

            def download(repo, name, revision, local_dir):
                self.assertEqual(repo, "Qwen/" + atlas.MODEL)
                self.assertEqual(revision, atlas.REVISION)
                file = local_dir / name
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(b"model")

            fetch.side_effect = download
            folder = atlas.install_model(Path(tmp))
            self.assertEqual(fetch.call_count, len(atlas.FILES))
            fetch.reset_mock()
            self.assertEqual(atlas.install_model(Path(tmp)), folder)
            fetch.assert_not_called()
            (folder / "model.safetensors").write_bytes(b"broken")
            with self.assertRaisesRegex(ValueError, "checksum"):
                atlas.install_model(Path(tmp))

    def test_reference_is_encoded_once_for_multiple_lines(self):
        model = Mock()
        model.generate_voice_clone.return_value = ([np.zeros(1024)], 24000)
        factory = Mock()
        factory.from_pretrained.return_value = model
        torch = Mock()
        torch.cuda.is_available.return_value = False
        torch.get_num_threads.return_value = 4
        with (
            patch.dict(
                "sys.modules", {"qwen_tts": SimpleNamespace(Qwen3TTSModel=factory), "torch": torch}
            ),
            patch.object(voices, "install", return_value=Path("fixture")),
        ):
            speaker = voices.speaker("atlas")
            for line in ("Look up.", "See the crescent?"):
                self.assertEqual(speaker.generate(line).sample_rate, 24000)
                args = model.generate_voice_clone.call_args.kwargs
                self.assertIs(args["voice_clone_prompt"], model.create_voice_clone_prompt.return_value)
                self.assertEqual(args["text"], line)
        model.create_voice_clone_prompt.assert_called_once_with(
            ref_audio=str(atlas.REFERENCE), ref_text=atlas.TRANSCRIPT
        )

    def test_voice_specific_pcm_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(narration, "speaker") as speaker:
            folder = Path(tmp)
            paths = set()
            for name in ("atlas", "ljspeech", *voices.FAST):
                rate = voices.SAMPLE_RATES[name]
                config = defaults() | {"voice": name, "minutes": 1 / 60, "visual": "Editorial"}
                tts = Mock()
                speaker.return_value = tts
                tts.generate.return_value = SimpleNamespace(
                    samples=np.sin(np.arange(int(0.81 * rate)) * 0.08), sample_rate=rate
                )
                for _ in range(2):
                    (scene,) = narration.narrate(folder, config, [{"text": "The Moon."}], Mock())
                    path = folder / scene["audio"]
                    paths.add(path)
                    self.assertEqual(narration.inspect_audio(path, rate), scene["samples"])
                    self.assertEqual(scene["end"], 1)
                tts.generate.assert_called_once_with("The Moon.")
            self.assertEqual(len(paths), 2 + len(voices.FAST))
