import io
import subprocess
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
    narration,
    promos,
    quality,
    references,
    render,
    scout,
)
from studio.common import ROOT, command, defaults, read, save


class StudioClipTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = defaults() | {
            "topic": "5 things you need to know before watching Avengers Secret Wars in 2027",
            "writer": "extract",
            "visual": "Library",
            "vision": False,
        }

    def test_studio_results_are_review_only_and_scoped_to_work(self):
        works = scout.resolve(self.config, [], [])
        film = next(w for w in works if w["name"] == "Avengers: Doomsday")
        sample = (
            '<a href="https://giphy.com/gifs/marvelstudios-avengers-doomsday-Q0" '
            'data-giphy-id="Q0"><img alt="Team Assemble GIF by Marvel Studios"/></a>'
        )
        others = (
            sample.replace("marvelstudios-", "fan-")
            + sample.replace("doomsday", "endgame")
            + sample.replace("Team Assemble", "Official Trailer")
        )
        with patch.object(scout, "request", return_value=others + sample):
            results = list(promos.discover(self.config, film))
        self.assertEqual(len(results), 1)
        record = results[0]
        self.assertEqual((record["kind"], record["status"]), ("promo", "review"))
        with self.assertRaises(PermissionError):
            scout.acquire(self.config, record, self.folder)
        with self.assertRaises(ValueError):
            scout.acquire(
                self.config,
                record | {"image": "https://example.org/o.gif"},
                self.folder,
                "Owned",
            )
        line = {
            "title": "Setting",
            "text": "In Avengers Doomsday the team starts to assemble.",
        }
        self.assertEqual(max(works, key=lambda w: scout.affinity(line, w)), film)

    def test_import_takes_one_silent_pass_of_looping_media(self):
        item = {"name": "Demo", "publisher": "Test", "match": ["demo"]}
        record = scout.candidate(
            item,
            "https://giphy.com/gifs/test-demo-ab12",
            promos.CDN.format("ab12"),
            "Window opening",
            "promo",
            author="Test",
        ) | {"id": "9123456789abcdef"}
        buf = io.BytesIO()
        frames = [Image.new("RGB", (320, 180), color) for color in ("red", "green", "blue")]
        frames[0].save(buf, "GIF", append_images=frames[1:], save_all=True, duration=400, loop=0)
        with patch.object(promos.requests, "get") as get:
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.headers = {"Content-Type": "image/gif"}
            response.iter_content.return_value = [buf.getvalue()]
            path = scout.acquire(self.config, record, self.folder, "Owned")
            self.assertEqual(path, scout.acquire(self.config, record, self.folder, "Owned"))
            get.assert_called_once()
        tracks = render.probe(path)["streams"]
        self.assertEqual([t["codec_type"] for t in tracks], ["video"])
        self.assertAlmostEqual(float(tracks[0]["duration"]), 1.2, delta=0.02)

    def test_promo_needs_specific_evidence_and_plays_only_once(self):
        work = "Avengers: Doomsday"
        scenes = [
            {"text": text, "frames": 240, "motion": "hold", "transition": "cut"}
            for text in [
                "Avengers Doomsday",
                "The team starts to assemble.",
                "The team again.",
            ]
        ]
        plan = [{"work": work, "choices": []}] * 3
        report = {"works": [{"name": work}], "plan": plan}
        credit = {"work": work, "tags": [work], "source": "fixture", "license": "Owned"}
        path = self.folder / "test.mp4"
        command(
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=320x180:d=2",
            str(path),
        )
        catalog = [(path, credit | {"kind": "promo", "tags": [work, "Team Assemble"]})]
        for i in range(3):
            image = self.folder / f"{i}.jpg"
            Image.new("RGB", (320, 180), (100 + i, 10, 30)).save(image)
            catalog.append((image, credit))
        broll.allocate(self.folder, self.config, scenes, report, catalog, Mock())
        self.assertEqual([c["scene"] for c in read(self.folder / "clips.json")["clips"]], [2])

    def test_approved_speech_reserves_real_time_and_resumes_narration(self):
        config = self.config | {
            "topic": "Train departure",
            "voice": "atlas",
            "minutes": 5 / 60,
            "resolution": "640x360",
            "encoder": "libx264",
        }
        media = self.folder / "library"
        media.mkdir()
        source = self.folder / "fixture.mp4"
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=320x180:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1100:d=2",
            "-c:v",
            "libx264",
            str(source),
        )
        meta = {
            "kind": "footage",
            "work": config["topic"],
            "label": "Station announcement",
            "cue": "the station announcement",
            "source": "https://example.org/sample",
            "license": "Owned",
            "approved": True,
            "music_free": True,
            "speech_only": True,
            "window": [0.5, 1.5],
        }
        scenes = [
            {"title": "Train", "text": t, "motion": "hold", "transition": "cut"}
            for t in (
                "Listen to the station announcement.",
                "The passengers walk down the platform.",
            )
        ]
        with patch.object(assets, "LIBRARY", media), source.open("rb") as stream:
            for change in (
                {"cue": ""},
                {"window": None},
                {"music_free": False},
                {"unverified": True},
            ):
                with self.assertRaises(ValueError):
                    references.ingest(config, meta | change, stream)
            path = references.ingest(config, meta, stream)
            credit = read(path.with_suffix(".mkv.json"))
            self.assertEqual(clip_audio.mode(config, scenes[1]["text"], credit, True), "mute")
            for i in range(2):
                image = media / f"{i}.jpg"
                Image.new("RGB", (320, 180), ("red", "green")[i]).save(image)
                save(
                    image.with_suffix(".jpg.json"),
                    {
                        **meta,
                        "tags": ["train"],
                        "kind": "photo",
                        "cue": "",
                        "window": None,
                    },
                )
            with patch.object(narration, "speaker") as voice:
                voice.return_value.generate.side_effect = [
                    SimpleNamespace(
                        sample_rate=24000,
                        samples=np.sin(2 * np.pi * hz * np.arange(43440) / 24000),
                    )
                    for hz in (350, 510)
                ]
                narration.narrate(self.folder, config, scenes, Mock())
            broll.source(self.folder, config, scenes, Mock())
        self.assertEqual(scenes[0]["end"], 3)
        self.assertEqual(scenes[0]["shots"][-1]["clip_audio"], "speech")
        render.render(self.folder, config, scenes, Mock())
        self.assertEqual(quality.check(self.folder, config, scenes, Mock())["frames"], 300)
        audio = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(self.folder / "final.mp4"),
                "-ar",
                "8000",
                "-ac",
                "1",
                "-f",
                "f32le",
                "-",
            ]
        )
        pcm = np.frombuffer(audio, dtype="<f4")
        for second, frequency in ((1, 350), (2, 1100), (3, 510)):
            window = pcm[8000 * second + 2000 : 8000 * second + 6000]
            magnitude = abs(np.fft.rfft(window))
            self.assertEqual(2 * magnitude.argmax(), frequency)
            if second == 2:
                self.assertLess(max(magnitude[175], magnitude[255]), magnitude[550] * 0.001)
        scenes[0]["shots"][-1]["offset"] += 0.1
        with self.assertRaises(ValueError):
            clip_audio.bed(self.folder, config, scenes)
