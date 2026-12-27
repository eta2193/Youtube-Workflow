import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from studio import assets, broll, clip_audio, moments, quality, render, scout
from studio.common import ROOT, command, defaults, read, save


class MomentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = defaults() | {
            "topic": "Train departure",
            "writer": "extract",
            "visual": "Library",
            "vision": False,
            "resolution": "640x360",
            "fps": 60,
            "voice": "atlas",
            "encoder": "libx264",
        }
        self.media = self.folder / "media"
        self.media.mkdir()
        self.path = self.media / "stock.mp4"
        self.audio = {
            "approved": True,
            "music_free": True,
            "kind": "effects",
            "license": "Own recording",
        }
        self.credit = {
            "tags": ["train"],
            "source": "Test",
            "license": "Own",
            "work": "Train departure",
            "audio": self.audio,
        }
        self.scene = {
            "text": "Listen to the whistle before departure.",
            "title": "Train",
            "start": 0,
            "end": 2,
            "frames": 120,
            "motion": "pull",
            "transition": "cut",
        }

    def test_sound_requires_both_rights_and_cue(self):
        def decide(line="Listen to the train", audio=None, stream=True, policy="auto"):
            return clip_audio.mode(
                self.config | {"clip_audio": policy},
                line,
                self.credit | {"audio": audio if audio is not None else self.audio},
                stream,
            )

        self.assertEqual(decide(), "effects")
        self.assertEqual(decide("It's silent. Listen."), "mute")
        self.assertEqual(decide("The train leaves."), "mute")
        self.assertEqual(decide(stream=False), "mute")
        self.assertEqual(decide(policy="mute"), "mute")
        for change in (
            {"approved": False},
            {"license": "unknown"},
            {"kind": "dialogue"},
            {"music_free": False},
        ):
            self.assertEqual(decide(audio=self.audio | change), "mute")
        save(self.media / "collection.json", self.credit)
        self.path.touch()
        with patch.object(assets, "LIBRARY", self.media):
            self.assertNotIn("audio", assets.inventory()[0][1])

    def test_cut_detection_subtitle_selection_and_sound(self):
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=320x180:r=30:d=2.4[a];color=blue:s=320x180:r=30:d=4[b];[a][b]concat=n=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1100:d=6.4",
            "-c:v",
            "libx264",
            str(self.path),
        )
        self.assertEqual(moments.cuts(self.path), [2.4])
        self.path.with_suffix(".srt").write_text(
            "1\n00:00:02,750 --> 00:00:04,700\nWhistle before departure\n", encoding="utf8"
        )
        save(self.path.with_suffix(".mp4.json"), self.credit)
        config = self.config | {"minutes": 4 / 60}
        scenes = [
            self.scene,
            self.scene | {"start": 2, "end": 4, "text": "The train appears in the trailer."},
        ]
        with patch.object(assets, "LIBRARY", self.media):
            assets.assets(self.folder, config, scenes, Mock())
        clips = read(self.folder / "clips.json")["clips"]
        self.assertEqual([c["source_start"] for c in clips], [2.75, 0])
        self.assertEqual([c["sound"] for c in clips], ["effects", "mute"])
        for i, scene in enumerate(scenes):
            path = self.folder / f"{i}.wav"
            command(
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"sine=frequency={280 + i * 50}:d=2:r=24000",
                str(path),
            )
            scene.update(audio=path.name, samples=48000)
        render.render(self.folder, config, scenes, Mock())
        self.assertEqual(quality.check(self.folder, config, scenes, Mock())["frames"], 240)
        self.assertFalse((self.folder / "subtitles.srt").exists())
        streams = render.probe(self.folder / "final.mp4")["streams"]
        self.assertEqual([s["codec_type"] for s in streams], ["video", "audio"])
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
        effect, muted = [abs(np.fft.rfft(pcm[n : n + 8000]))[1100] for n in (4000, 20000)]
        self.assertGreater(effect, 10)
        self.assertGreater(effect, muted * 10)
        scenes[1]["shots"][0].update(offset=3, cut_end=6.4)
        with self.assertRaisesRegex(ValueError, "Repeated video"):
            quality.inspect_scenes(self.folder, config, scenes)

    def test_shortened_window_cannot_include_the_next_character(self):
        row = {"sample_times": [0.1, 0.6, 1.1], "evidence": {"film": [{}, {}, {"A": "visual"}]}}
        self.assertEqual(broll.characters.evidence(row, "film", ["A"], 60, 60), {})
        self.assertEqual(broll.characters.evidence(row, "film", ["A"], 75, 60), {"A": "visual"})

    def test_remote_footage_gate(self):
        info = {
            "mime": "video/webm",
            "width": 1920,
            "height": 1080,
            "duration": 12,
            "size": 2000000,
            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Station.webm",
            "url": "https://upload.wikimedia.org/source.webm",
            "extmetadata": {"LicenseShortName": {"value": "CC0"}},
        }
        pages = [
            {"title": "File:Station.webm", "imageinfo": [info | change]}
            for change in (
                {},
                {"url": "https://example.com/x.webm"},
                {"duration": 500},
                {"size": 100000000},
                {"extmetadata": {"LicenseShortName": {"value": "Unknown"}}},
            )
        ]
        with patch.object(scout, "request", return_value={"query": {"pages": pages}}):
            clips = list(scout.footage(self.config, scout.work("Trains", "subject", "")))
        self.assertEqual([c["kind"] for c in clips], ["footage"])
