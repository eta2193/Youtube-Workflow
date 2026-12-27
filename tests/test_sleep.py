import subprocess
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from studio import (
    ambience,
    assets,
    broll,
    music_library,
    narration,
    quality,
    render,
    script,
    sleep,
    storyboard,
    web,
    workflow,
)
from studio.common import ROOT, defaults, read, save


class SleepTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.c = sleep.configure(
            defaults()
            | {
                "preset": "sleep",
                "topic": "Moon",
                "resolution": "640x360",
                "model": "fixture",
                "writer": "extract",
                "visual": "Library",
                "minutes": 2,
                "vision": False,
                "encoder": "libx264",
            }
        )

    def test_create_web_preset_without_modifying_defaults(self):
        form = {
            k: str(self.c[k])
            for k in ("topic", "style", "visual", "resolution", "automation", "writer")
        }
        form.update(
            token=web.token,
            source="examples/moon.txt",
            minutes="132",
            voice="atlas",
            preset="sleep",
            sleep_music="off",
            sleep_wpm="116",
            clip_audio="auto",
        )
        with (
            patch.object(workflow, "JOBS", self.folder),
            patch.object(web, "submit") as submit,
            patch.object(workflow, "installed_model", return_value="fixture"),
        ):
            client = web.app.test_client()
            self.assertIn(b"Sleep documentary", client.get("/").data)
            response = client.post("/create", data=form)
            self.assertEqual(response.status_code, 302)
            c = read(submit.call_args.args[0] / "config.json")
            self.assertEqual(
                (c["voice"], c["wpm"], c["clip_audio"], c["sleep_music"]),
                ("supertonic-m1", 116, "mute", "off"),
            )
            self.assertFalse(c["video_search"] or c["stock_video"])
            for invalid in (
                {"minutes": "181"},
                {"visual": "Editorial"},
                {"sleep_wpm": "70"},
                {"require_trailer": "on"},
                {"sleep_music": "external"},
            ):
                self.assertEqual(client.post("/create", data=form | invalid).status_code, 400)
        self.assertEqual(defaults()["preset"], "standard")

    def test_long_plans_keep_sentence_boundaries_and_citations(self):
        for minutes in (60, 90, 132, 180):
            c = self.c | {"minutes": minutes}
            workflow.validate(c)
            passage = "A quiet river flows between the fields and the hill. "
            paragraphs = [{"text": passage * 12, "sources": [i]} for i in range(minutes)]
            scenes = storyboard.storyboard(c, [{"title": "The river", "passages": paragraphs}])
            self.assertEqual(sum(len(s["text"].split()) for s in scenes), minutes * 120)
            self.assertEqual(len(scenes[0]["lines"]), 13)
            self.assertGreater(len(scenes[-1]["lines"]), 20)
            self.assertEqual(scenes[0]["transition"], "fade")
            self.assertTrue(all(s["transition"] == "dissolve" for s in scenes[1:]))
            self.assertEqual(
                sorted({i for s in scenes for i in s["sources"]}), list(range(minutes))
            )
            self.assertEqual(scenes[0]["lines"][11]["pause"], 1.8)
            self.assertEqual(scenes[0]["lines"][0]["pause"], 0.9)

    def test_prompt_keeps_citations_without_film_review(self):
        c = self.c | {"minutes": 1, "writer": "ollama"}
        evidence = [{"id": 1, "title": "Tides", "text": "Ocean tides. " * 60}]
        with patch.object(
            script,
            "ask",
            side_effect=[
                {"titles": ["Tides"]},
                {"passages": [{"text": "Ocean tides. " * 60, "sources": [1]}]},
            ],
        ) as ask:
            script.write(self.folder, c, {"evidence": evidence}, Mock())
            prompt = ask.call_args.args[1]
            self.assertIn("bedtime", prompt)
            self.assertIn("evidence IDs", prompt)
            self.assertNotIn("trailer", prompt)

    def test_timing_and_cache(self):
        c = self.c | {"minutes": 10 / 60}
        scenes = [{"lines": [{"text": "A quiet river.", "pause": 1.8}], "text": "A quiet river."}]
        tts = Mock()
        tts.predicted_seconds.return_value = (8.2 * 0.85, 0)
        tts.generate.return_value = SimpleNamespace(
            sample_rate=44100, samples=np.sin(np.arange(44100 * 82 // 10) * 0.03)
        )
        with patch.object(sleep.voices, "speaker", return_value=tts):
            for _ in range(2):
                timed = sleep.narrate(self.folder, c, scenes, Mock())
                self.assertEqual(timed[0]["frames"], 600)
            tts.generate.assert_called_once()
            self.assertAlmostEqual(tts.generate.call_args.kwargs["speed"], 0.85)
            scenes[0]["lines"][0]["pause"] = 1.81
            sleep.narrate(self.folder, c, scenes, Mock())
            self.assertEqual(tts.generate.call_count, 2)
            tts.predicted_seconds.return_value = (20, 0)
            with self.assertRaises(narration.TimingError):
                sleep.narrate(self.folder, c, scenes, Mock())
            self.assertEqual(tts.generate.call_count, 2)

    def test_approved_music_is_looped_credited_and_pinned(self):
        library = self.folder / "library"
        folder = library / "music"
        folder.mkdir(parents=True)
        path = folder / "quiet.wav"
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 44100, 0, "NONE", ""))
            signal = (
                (4000 * np.sin(np.arange(44100) * 2 * np.pi * 220 / 44100)).astype("<i2").tobytes()
            )
            for _ in range(30):
                out.writeframesraw(signal)
        info = {"title": "Quiet", "source": "Local", "author": "Test", "license": "Owned"}
        with patch.object(assets, "LIBRARY", library):
            save(path.with_suffix(".wav.json"), info)
            with self.assertRaises(ValueError):
                music_library.select(path.name)
            save(path.with_suffix(".wav.json"), info | {"approved": True})
            with self.assertRaises(ValueError):
                music_library.select("../quiet.wav")
            c = sleep.configure(self.c | {"sleep_music": path.name, "minutes": 8 / 60})
            self.assertIn("Quiet", c["music_record"]["credit"])
            scenes = self.fixture()
            render.render(self.folder, c, scenes, Mock())
            report = quality.check(self.folder, c, scenes, Mock())
            self.assertEqual(report["frames"], 480)
            with wave.open(str(self.folder / "music-loop.wav"), "rb") as src:
                self.assertEqual(src.getnframes(), 18 * 44100)
            save(path.with_suffix(".wav.json"), info | {"approved": True, "source": "new"})
            with self.assertRaisesRegex(ValueError, "changed"):
                music_library.loop(self.folder, c)

    def test_music_cannot_mask_dropped_narration(self):
        path = self.folder / "speech.wav"
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 44100, 0, "NONE", ""))
            out.writeframesraw((np.sin(np.arange(44100) * 0.06) * 8000).astype("<i2").tobytes())
            out.writeframesraw(bytes(5 * 44100 * 2))
        with self.assertRaisesRegex(ValueError, "Unexpected gap"):
            narration.inspect_audio(path, 44100, check_gaps=True)

    def test_ambient_period_and_stereo(self):
        a, b = ambience.block(0), ambience.block(ambience.PERIOD - 1)
        self.assertGreater(np.std(a[:, 0] - a[:, 1]), 10)
        self.assertLess(np.max(np.abs(b[-1].astype(float) - a[0])), 2000)
        self.assertTrue(np.allclose(a, ambience.block(ambience.PERIOD), atol=1))

    def test_images_only_no_extra_cuts_or_clip_imports(self):
        lib = self.folder / "library"
        lib.mkdir()
        for i in range(6):
            path = lib / f"image{i}.png"
            Image.new("RGB", (64, 64), (i * 40, 90, 170)).save(path)
        (lib / "clip.mp4").write_bytes(b"not a video")
        save(
            lib / "collection.json",
            {"work": "Moon", "license": "Original", "source": "fixture", "tags": ["moon"]},
        )
        scenes = [
            {
                "text": "Moon in the sky",
                "title": "Night",
                "motion": "hold",
                "transition": "fade",
                "frames": 160 * 60,
            }
        ]
        with patch.object(assets, "LIBRARY", lib), patch("studio.watch.acquire_registered") as get:
            result = broll.source(self.folder, self.c, scenes, Mock())
            get.assert_not_called()
        self.assertEqual(len(result[0]["shots"]), 1)
        self.assertTrue(result[0]["asset"].endswith(".png"))

    def fixture(self):
        scenes = []
        for i, color in enumerate(("#993333", "#337799")):
            img = self.folder / f"{i}.png"
            Image.new("RGB", (640, 360), color).save(img)
            audio = f"{i}.wav"
            with wave.open(str(self.folder / audio), "wb") as out:
                out.setparams((1, 2, 44100, 0, "NONE", ""))
                samples = np.arange(44100 * 4)
                signal = 4000 * np.sin(samples * (310 + i * 70) * np.pi * 2 / 44100)
                signal[2 * 44100 :] = 0
                out.writeframes(signal.astype("<i2").tobytes())
            scenes.append(
                {
                    "asset": img.relative_to(ROOT).as_posix(),
                    "audio": audio,
                    "credit": {},
                    "samples": 4 * 44100,
                    "frames": 240,
                    "start": i * 4,
                    "end": i * 4 + 4,
                    "text": "Night " + str(i),
                    "motion": "hold",
                    "transition": "dissolve" if i else "fade",
                }
            )
        return scenes

    def test_real_dissolve_music_and_muting(self):
        scenes = self.fixture()
        for music in ("ambient", "off"):
            c = self.c | {"minutes": 8 / 60, "sleep_music": music}
            render.render(self.folder, c, scenes, Mock())
            report = quality.check(self.folder, c, scenes, Mock())
            self.assertEqual(report["streams"], ["video", "audio"])
            self.assertEqual(report["frames"], 480)
            self.assertLess(report["true_peak_db"], -0.5)
            path = str(self.folder / "final.mp4")
            pcm = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    "3",
                    "-i",
                    path,
                    "-t",
                    "0.5",
                    "-ac",
                    "1",
                    "-f",
                    "s16le",
                    "-",
                ]
            )
            self.assertEqual(np.std(np.frombuffer(pcm, dtype="<i2")) > 10, music == "ambient")
            # Read three frames through the transition. No cut, no dip to black.
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    "4",
                    "-i",
                    path,
                    "-vf",
                    "select='not(mod(n,60))',scale=1:1",
                    "-fps_mode",
                    "passthrough",
                    "-frames:v",
                    "3",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            first, middle, last = np.frombuffer(raw, dtype=np.uint8).astype(float).reshape(3, 3)
            self.assertGreater(np.linalg.norm(first - last), 40)
            self.assertTrue(np.allclose(middle, (first + last) / 2, atol=8), (first, middle, last))
