import base64
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from studio import assets, publishing, quality, research, script, workflow
from studio.common import ROOT, command, defaults, read, save
from studio.narration import inspect_audio
from studio.render import captions, frames, segment, stamp
from studio.storyboard import storyboard
from studio.web import app


class StudioTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / "jobs" if (ROOT / "jobs").exists() else ROOT)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.config = defaults() | {
            "topic": "Moon",
            "source": "examples/moon.txt",
            "minutes": 2,
            "writer": "extract",
            "automation": "Review script",
            "attempts": 1,
        }
        self.material = research.research(self.config, print)

    def test_review_and_resume(self):
        with patch.object(workflow, "JOBS", self.folder):
            folder = workflow.create(self.config)
            workflow.run(folder, notify=lambda line: None)
            self.assertEqual(read(folder / "state.json")["status"], "review")
            initial = read(folder / "research.json")
            with (
                patch.object(workflow.narration, "narrate", side_effect=ValueError("bad voice")),
                self.assertRaisesRegex(ValueError, "bad voice"),
            ):
                workflow.run(folder, approve=True, notify=lambda line: None)
            self.assertEqual(read(folder / "state.json")["done"], ["research", "script", "storyboard"])
            with (
                patch.object(workflow.narration, "narrate", side_effect=ValueError("retry")),
                self.assertRaisesRegex(ValueError, "retry"),
            ):
                workflow.run(folder, notify=lambda line: None)
            self.assertEqual(initial, read(folder / "research.json"))
            workflow.run(folder, retry="script", notify=lambda line: None)
            self.assertEqual(read(folder / "state.json")["status"], "review")

    def test_automatic_retiming(self):
        with patch.object(workflow, "JOBS", self.folder):
            folder = workflow.create(
                self.config
                | {"writer": "ollama", "model": "fixture", "automation": "Automatic", "wpm": 150}
            )
        stages = []

        def execute(folder, c, stage, log):
            stages.append(stage)
            if stage == "narration" and c["wpm"] == 150:
                raise workflow.narration.TimingError(90, 120, 150)
            return {}

        with patch.object(workflow, "execute", side_effect=execute):
            workflow.run(folder, notify=lambda line: None)
        self.assertEqual(stages.count("script"), 2)
        self.assertEqual(stages.count("research"), 1)
        self.assertEqual(read(folder / "config.json")["wpm"], 200)
        self.assertEqual(read(folder / "state.json")["status"], "complete")

    def test_long_chapters(self):
        for minutes in (10, 30, 60, 90):
            budget = minutes * self.config["wpm"]
            evidence = [
                {"id": i, "title": f"Chapter {i // 4}", "text": "Sunlight " * 100 + "returns."}
                for i in range(1, budget // 100 + 2)
            ]
            scenes = storyboard(self.config, script.extract(evidence, budget))
            self.assertTrue(all(0 < len(s["text"].split()) <= 38 for s in scenes))
            words = sum(len(s["text"].split()) for s in scenes)
            self.assertAlmostEqual(words, budget, delta=budget * 0.05)
        self.assertEqual(stamp(5400), "01:30:00,000")

    def test_insufficient_sources(self):
        with self.assertRaisesRegex(ValueError, "Supply more"):
            script.extract(self.material["evidence"], 10000)

    def test_citation_checks(self):
        for sources, text in [([], "Moon"), ([0], "Moon"), ([1], "Moon 2045"), ([1], "mountains")]:
            with self.assertRaises(ValueError):
                script.validate([{"text": text, "sources": sources}], self.material["evidence"], 1)

    @patch("studio.script.requests.post")
    def test_ollama_structured_chapters_and_cache(self, post):
        self.config.update(writer="ollama", model="fixture", wpm=225, minutes=4)
        entries = [{"id": i, "title": "Tides", "text": "Ocean tides. " * 60} for i in range(1, 9)]
        responses = [{"titles": ["First", "Second"]}]
        for i in (1, 5):
            responses.append({"passages": [{"text": "Ocean tides. " * 225, "sources": [i]}]})
        post.side_effect = [
            Mock(**{"json.return_value": {"response": json.dumps(r)}}) for r in responses
        ]
        for _ in range(2):
            result = script.write(self.folder, self.config, {"evidence": entries}, print)
            self.assertEqual(len(result), 2)
        self.assertEqual(post.call_count, 3)
        self.assertIn("passages", post.call_args.kwargs["json"]["format"]["properties"])

    @patch("studio.research.requests.Session")
    def test_research_revision(self, session):
        self.config.update(source="", minutes=1)
        session.return_value.get.side_effect = [
            Mock(**{"json.return_value": {"query": {"search": [{"title": "Moon", "pageid": 1}]}}}),
            Mock(
                **{
                    "json.return_value": {
                        "query": {
                            "pages": [
                                {"title": "Moon", "extract": "The Moon orbits Earth.", "lastrevid": 123}
                            ]
                        }
                    }
                }
            ),
        ]
        data = research.research(self.config, print)
        self.assertTrue(data["sources"][0]["url"].endswith("oldid=123"))
        self.assertEqual(data["evidence"][0]["source"], 1)

    def test_silence_corruption(self):
        path = self.folder / "silent.wav"
        with wave.open(str(path), "wb") as out:
            out.setparams((1, 2, 22050, 0, "NONE", ""))
            out.writeframes(bytes(44100))
        with self.assertRaisesRegex(ValueError, "Silent"):
            inspect_audio(path)
        path.write_bytes(path.read_bytes()[:100])
        with self.assertRaisesRegex(ValueError, "Truncated"):
            inspect_audio(path)

    def test_scene_guards_and_captions(self):
        s = {
            "text": "A sentence about the Moon.",
            "transition": "cut",
            "frames": self.config["fps"],
            "start": 0,
            "end": 1,
            "asset": "examples/moon.txt",
            "audio": "a",
            "samples": 2,
        }
        (self.folder / "a").write_bytes(b"a")
        (self.folder / "b").write_bytes(b"b")
        t = s | {"start": 1, "end": 2, "audio": "b"}
        self.assertIn("00:00:02,000", captions([s, t]))
        with patch.object(quality, "inspect_audio", return_value=2):
            for error, update in [
                ("transition", {"start": 0.5}),
                ("Repeated", {}),
                ("visual", {"text": "A different scene follows."}),
            ]:
                with self.assertRaisesRegex(ValueError, error):
                    quality.inspect_scenes(self.folder, self.config, [s, t | update])
            with self.assertRaises(FileNotFoundError):
                quality.inspect_scenes(self.folder, self.config, [s | {"asset": "missing.xyz"}])

    @patch("studio.assets.requests.post")
    @patch("studio.assets.requests.get")
    def test_diffusion_cache(self, get, post):
        img = io.BytesIO()
        Image.new("RGB", (32, 32)).save(img, format="PNG")
        get.return_value.json.return_value = {"sd_model_checkpoint": "fixture"}
        post.return_value.json.return_value = {"images": [base64.b64encode(img.getvalue())]}
        with patch.object(assets, "LIBRARY", self.folder):
            for _ in range(2):
                path, meta = assets.diffuse(self.config, {"prompt": "Ocean waves"})
                self.assertTrue(path.exists())
                self.assertIn("Ocean", meta["prompt"])
        post.assert_called_once()

    def test_stock_video_loop_and_credits(self):
        path = self.folder / "sea.mp4"
        command(
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=24:d=0.5",
            str(path),
        )
        save(path.with_suffix(".mp4.json"), {"tags": ["ocean"], "source": "test", "license": "fixture"})
        scene = {
            "text": "Ocean waves",
            "title": "Sea",
            "transition": "fade",
            "motion": "push",
            "frames": 48,
        }
        with patch.object(assets, "LIBRARY", self.folder):
            chosen = assets.assets(self.folder, self.config | {"visual": "Editorial"}, [scene], print)[0]
        self.assertEqual(chosen["credit"]["license"], "fixture")
        file = segment(self.folder, self.config, chosen)
        self.assertEqual(frames(self.folder / file), 48)

    @patch("studio.publishing.youtube")
    def test_upload_guard_default_and_duplicate(self, connect):
        with self.assertRaises(PermissionError):
            publishing.upload(self.folder, "public")
        connect.assert_not_called()
        video = self.folder / "final.mp4"
        video.write_bytes(b"mock")
        save(self.folder / "config.json", self.config)
        save(self.folder / "state.json", {"status": "complete"})
        save(self.folder / "quality.json", {"sha256": quality.digest(video)})
        save(self.folder / "metadata.json", {"titles": ["Test"], "description": "Test", "tags": []})
        insert = connect.return_value.videos.return_value.insert
        insert.return_value.next_chunk.return_value = (None, {"id": "mock"})
        self.assertEqual(publishing.upload(self.folder), "mock")
        self.assertEqual(insert.call_args.kwargs["body"]["status"]["privacyStatus"], "private")
        with self.assertRaises(RuntimeError):
            publishing.upload(self.folder)

    def test_interface_security(self):
        client = app.test_client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.post("/create").status_code, 403)
        self.assertEqual(client.get("/", headers={"Host": "invalid.example"}).status_code, 400)
        self.assertEqual(client.get("/jobs/absent/config.json").status_code, 404)
        with self.assertRaises(ValueError):
            workflow.job("../credentials")


if __name__ == "__main__":
    unittest.main()
