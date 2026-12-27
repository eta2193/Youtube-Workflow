import copy
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

from studio import (
    assets,
    broll,
    clip_audio,
    metadata,
    narration,
    publishing,
    quality,
    render,
    storyboard,
    trailer_import,
    trailers,
    web,
    workflow,
)
from studio.common import ROOT, command, defaults, read, save

REVIEW = "The trailer turns a routine announcement into a warning with one line, “Last train home.”"
SRT = b"1\n00:00:01,000 --> 00:00:02,250\nLast train home.\n"
SOURCE = "https://studio.example/official"
META = {
    "work": "Last Train",
    "edition": "Official Trailer",
    "studio": "Studio",
    "source": SOURCE,
    "license": "Original",
    "approved": True,
}


class TrailerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.library = self.folder / "imports"
        patcher = patch.object(assets, "LIBRARY", self.library)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.c = defaults() | {
            "resolution": "640x360",
            "writer": "extract",
            "visual": "Library",
            "vision": False,
            "topic": "Last Train",
            "encoder": "libx264",
            "minutes": 6 / 60,
        }
        self.scenes = storyboard.storyboard(
            self.c, [{"title": "Reading", "passages": [{"text": REVIEW, "sources": [1]}]}]
        )

    def film(self):
        path = self.folder / "input.mp4"
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=320x180:r=30:d=7",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=900:d=7",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(path),
        )
        return io.BytesIO(path.read_bytes())

    def test_ingestion_and_music_free_gate(self):
        client = web.app.test_client()
        self.assertEqual(client.get("/trailers").status_code, 200)
        response = client.post(
            "/trailers",
            data={**META, "token": web.token, "approved": "on", "video": (self.film(), "x.mp4")},
        )
        self.assertEqual(response.status_code, 302)
        [(path, credit)] = assets.inventory()
        self.assertEqual([s["codec_type"] for s in render.probe(path)["streams"]], ["video"])
        self.assertNotIn("audio", credit)
        with self.assertRaises(ValueError):
            trailer_import.ingest(META, url=SOURCE)
        with self.assertRaises(ValueError):
            trailer_import.download("https://127.0.0.1/video", io.BytesIO())
        with self.assertRaises(ValueError):
            trailer_import.ingest(META | {"dialogue_only": True}, stream=io.BytesIO(b"invalid"))

    def test_catalogue_direct_download_is_scoped_and_cached(self):
        media = self.film().read()
        self.library.mkdir()
        save(
            self.library / "trailer-sources.json",
            [META | {"music_free": True, "download": "https://media.example/video.mp4"}],
        )
        with (
            patch(
                "studio.trailer_import.socket.getaddrinfo",
                return_value=[(None, None, None, None, ("8.8.8.8", 443))],
            ),
            patch("urllib3.HTTPSConnectionPool") as pool,
        ):
            response = (
                pool.return_value.__enter__.return_value.urlopen.return_value.__enter__.return_value
            )
            response.status = 200
            response.headers = {"Content-Type": "video/mp4"}
            response.stream.return_value = [media]
            report = {"plan": [{"work": META["work"]}]}
            trailer_import.acquire_registered(report, self.c, Mock())
            pool.assert_not_called()
            for _ in range(2):
                trailer_import.acquire_registered(report, self.c | {"visual": "Sourced"}, Mock())
            self.assertEqual(len(assets.inventory()), 1)
            pool.assert_called_once()
            self.assertEqual(pool.call_args.kwargs["assert_hostname"], "media.example")

    def test_untagged_trailer_filename_cannot_bypass_review(self):
        self.library.mkdir()
        (self.library / "release_trailer_2.mp4").touch()
        save(self.library / "collection.json", META | {"tags": ["station"]})
        self.assertTrue(trailers.is_trailer(assets.inventory()[0][1]))

    def test_no_decorative_trailer(self):
        trailer_import.ingest(META, stream=self.film())
        self.assertIsNone(trailers.purpose("The train is in the trailer."))
        self.assertIsNone(trailers.purpose("The trailer shows a mask and a train."))
        self.assertTrue(trailers.purpose("The trailer’s mask design contrasts with the comic panel."))
        self.assertEqual(
            list(storyboard.split("First. " + REVIEW + " Then the credits.", 38)),
            ["First.", REVIEW, "Then the credits."],
        )
        self.scenes[0].update(text="This train station appears in the trailer.", frames=120)
        with self.assertRaises(broll.CoverageError):
            assets.assets(self.folder, self.c, self.scenes, Mock())
        effects = {"approved": True, "music_free": True, "license": "Original", "kind": "effects"}
        self.assertEqual(
            clip_audio.mode(self.c, "Listen", META | {"kind": "trailer", "audio": effects}, True), "mute"
        )

    def test_full_dialogue_review(self):
        p = trailer_import.ingest(
            META | {"dialogue_only": True, "audio_license": "Our voices"},
            stream=self.film(),
            srt=io.BytesIO(SRT),
        )
        notes = list(trailer_import.review_evidence(self.c, Mock()))
        self.assertIn("Last train home.", notes[0][1])
        self.assertFalse(list(trailer_import.review_evidence(self.c | {"topic": "Rivers"}, Mock())))
        still = self.library / "panel.png"
        Image.new("RGB", (320, 180), "green").save(still)
        save(
            still.with_suffix(".png.json"),
            {"work": "Last Train", "source": "Panel", "tags": ["train"], "license": "Owned"},
        )
        voice = Mock()
        voice.generate.return_value = SimpleNamespace(
            sample_rate=44100, samples=np.sin(np.arange(44100 * 4) * 0.05)
        )
        with patch.object(narration, "speaker", return_value=voice):
            narration.narrate(self.folder, self.c, self.scenes, Mock())
        self.assertNotIn("Last train home", voice.generate.call_args.args[0])
        assets.assets(self.folder, self.c, self.scenes, Mock())
        scene = self.scenes[0]
        shot = scene["shots"][0]
        self.assertEqual(shot["frames"], 180)
        self.assertEqual(shot["source_label"], "Source: Last Train Official Trailer — Studio")
        self.assertEqual(shot["clip_audio"], "mute")
        self.assertEqual(shot["offset"], 1)
        self.assertEqual(scene["dialogue"]["quote"], "Last train home.")
        self.assertIsNone(trailers.dialogue(self.c | {"clip_audio": "mute"}, scene, shot))
        self.assertIsNone(
            trailers.dialogue(self.c, scene | {"text": REVIEW.replace("home", "away")}, shot)
        )
        for change in (
            {"source_label": "wrong"},
            {"frames": 181},
            {"purpose": "decorative"},
            {"clip_audio": "effects"},
        ):
            altered = copy.deepcopy(self.scenes)
            altered[0]["shots"][0].update(change)
            with self.assertRaises(ValueError):
                trailers.audit(self.c, altered)
        save(self.folder / "assets.json", self.scenes)
        save(self.folder / "config.json", self.c)
        render.render(self.folder, self.c, self.scenes, Mock())
        checks = quality.check(self.folder, self.c, self.scenes, Mock())
        self.assertEqual(checks["frames"], 360)
        self.assertEqual(checks["streams"], ["video", "audio"])
        self.assertFalse((self.folder / "subtitles.srt").exists())
        audit = trailers.verify_review(self.folder, checks)
        self.assertGreater(audit["clips"][0]["line_start"], 3)
        self.assertIn("Last train home", (self.folder / "trailer-audit.txt").read_text(encoding="utf8"))
        data = metadata.create(self.folder, self.c, {"sources": []}, self.scenes)
        self.assertIn("Sources & Attribution", data["description"])
        self.assertIn("Our voices", data["description"])
        save(self.folder / "state.json", {"status": "running", "done": list(workflow.STAGES[:-1])})
        with patch.object(workflow, "validate"), patch.object(workflow, "doctor"):
            workflow.run(self.folder, notify=Mock(), approve=True)
            self.assertEqual(read(self.folder / "state.json")["status"], "trailer review")
            with patch.object(workflow, "JOBS", self.folder.parent):
                html = web.app.test_client().get(f"/jobs/{self.folder.name}")
                self.assertIn(b"Approve edit", html.data)
            save(self.folder / "research.json", {"sources": []})
            workflow.run(self.folder, notify=Mock(), approve_trailers=checks["trailer_review"])
        self.assertEqual(read(self.folder / "state.json")["status"], "complete")
        save(self.folder / "metadata.json", data | {"description": "missing"})
        with self.assertRaisesRegex(ValueError, "Restore trailer"):
            publishing.upload(self.folder)
        p.with_suffix(".srt").write_bytes(SRT.replace(b"home", b"away"))
        with self.assertRaisesRegex(ValueError, "dialogue"):
            trailers.verify_review(self.folder, checks)
