import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from studio import (
    assets,
    broll,
    quality,
    references,
    render,
    scout,
    trailer_import,
    watch,
    web,
)
from studio.common import ROOT, command, defaults, save

PAGE = "https://www.youtube.com/watch?v=abcXYZ_1234"
WORK = "Avengers: Doomsday"
META = {
    "work": WORK,
    "source": PAGE,
    "license": "Owned",
    "approved": True,
    "kind": "footage",
    "label": "Hall H presentation",
}


class WatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.library = self.folder / "library"
        self.library.mkdir()
        lib = patch.object(assets, "LIBRARY", self.library)
        lib.start()
        self.addCleanup(lib.stop)
        self.c = defaults() | {
            "writer": "extract",
            "topic": "Doom and Tony Stark",
            "vision": False,
            "visual": "Sourced",
            "social_search": False,
        }

    def silent(self, url, raw, music_free):
        self.assertEqual(url, PAGE)
        self.assertFalse(music_free)
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=160x90:r=24:d=6",
            "-threads",
            "1",
            "-f",
            "mp4",
            str(raw),
        )

    def test_canonical_urls_and_denied_hosts(self):
        for link in (
            "https://youtu.be/abcXYZ_1234?t=17",
            PAGE + "&list=abc",
            "https://youtube.com/shorts/abcXYZ_1234?tracking=abc",
        ):
            self.assertEqual(watch.canonical(link), PAGE)
        for link in (
            "https://x.com/user/status/123",
            "https://www.reddit.com/r/film/comments/abc/hello",
            "https://www.instagram.com/reel/ex_123",
            "https://video.disney.com/watch/trailer-123",
        ):
            self.assertEqual(watch.canonical(link + "?tracking=abc"), link)
        for url in (
            "https://youtube.com.evil.example/watch?v=abcXYZ_1234",
            "https://127.0.0.1/",
            PAGE.replace("www.", "user@www."),
            "https://youtube.com/playlist?list=abc",
            "file:///etc/hosts",
            "ytsearch:query",
        ):
            with self.assertRaises(ValueError):
                watch.canonical(url)

    def test_downloader_is_silent_by_default_and_sanitizes_errors(self):
        raw = self.folder / "input"

        def run(args, **kw):
            self.assertEqual(kw["cwd"], self.folder)
            self.assertNotIn("shell", kw)
            self.assertIn("--no-plugin-dirs", args)
            self.assertIn("--ignore-config", args)
            selector = args[args.index("--format") + 1]
            self.assertIn("[acodec=none]", selector)
            self.assertIn(f"[filesize<=?{trailer_import.LIMIT}]", selector)
            self.assertNotIn("/", selector)
            self.assertEqual(args[-1], PAGE)
            raw.with_suffix(".webm").write_bytes(b"ok")
            return subprocess.CompletedProcess(args, 0, "", "")

        with patch.object(subprocess, "run", side_effect=run):
            watch.download(PAGE, raw)
        self.assertEqual(raw.read_bytes(), b"ok")
        with patch.object(
            subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 1, "", "HTTP Error 403: sensitive"),
        ):
            with self.assertRaisesRegex(ValueError, "HTTP 403") as cm:
                watch.download(PAGE, raw)
            self.assertNotIn("sensitive", str(cm.exception))

    def test_search_is_metadata_only_and_routes_trailers_separately(self):
        rows = [
            {"id": "abcXYZ_1234", "title": "SDCC reveal", "channel": "Test"},
            {"id": "Z1234567890", "title": "Official trailer"},
            {"id": "bad", "title": "bad id"},
            {"id": "Y1234567890", "is_live": True},
            {"id": "X1234567890", "duration": 1000},
        ]
        with patch.object(
            watch, "_run", return_value="\n".join(json.dumps(x) for x in rows)
        ) as run:
            result = list(watch.search("Comic-Con"))
            self.assertEqual(len(result), 2)
            self.assertIn("--skip-download", run.call_args.args[0])
            self.assertEqual(result[0]["source"], PAGE)
        works = [{"name": WORK, "kind": "film"}]
        with (
            patch.object(watch, "search", return_value=result) as get,
            patch("studio.archive_video.search", return_value=[]),
        ):
            references.add_leads(self.c | {"visual": "Library"}, works, [], [])
            get.assert_not_called()
            _, leads = references.add_leads(self.c, works, [], [])
            self.assertEqual(
                {c["kind"] for c in leads if c["source"].startswith("https://www.youtube.com")},
                {"watch", "trailer_candidate"},
            )
            self.assertTrue(all(c["status"] == "review" for c in leads))

    def test_auto_import_is_scoped_cached_and_planned(self):
        save(
            self.library / "clip-sources.json",
            [
                META | {"approved": False},
                META | {"work": "Different"},
                META | {"cue": "unrelated"},
                META | {"cue": "Hall H", "window": [1.25, 5.25]},
            ],
        )
        scene = {
            "text": "The Hall H audience applauds.",
            "title": "Stage",
            "frames": 240,
            "transition": "cut",
            "motion": "hold",
        }
        report = scout.discover(self.folder, self.c | {"visual": "Library"}, [scene], Mock())
        with (
            patch.object(watch, "download", side_effect=self.silent) as download,
            patch.object(scout, "discover", return_value=report),
        ):
            watch.acquire_registered(report, self.c | {"visual": "Library"}, Mock())
            download.assert_not_called()
            for _ in range(2):
                shots = broll.source(self.folder, self.c, [scene.copy()], Mock())[0]["shots"]
                self.assertEqual(len(shots), 1)
                self.assertEqual(shots[0]["offset"], 1.25)
                self.assertEqual(shots[0]["frames"], 240)
                self.assertEqual(shots[0]["clip_audio"], "mute")
            download.assert_called_once()
        config = self.c | {"minutes": 4 / 60, "resolution": "320x180", "encoder": "libx264"}
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=d=4:r=44100",
            str(self.folder / "audio.wav"),
        )
        scene.update(shots=shots, start=0, end=4, audio="audio.wav", samples=4 * 44100)
        render.render(self.folder, config, [scene], Mock())
        report = quality.check(self.folder, config, [scene], Mock())
        self.assertEqual(report["streams"], ["video", "audio"])
        self.assertEqual(report["frames"], 240)
        self.assertFalse((self.folder / "subtitles.srt").exists())

    def test_local_model_selects_matching_window(self):
        with patch.object(watch, "download", side_effect=self.silent):
            path = references.ingest(self.c | {"vision": True}, META | {"cue": "Hall H"})
        model = Mock()
        model.query.return_value = np.array([0.0, 1.0])
        model.index.return_value = np.array([[0.0, 1.0]] * 4 + [[1.0, 0.0]] * 8)
        report = {"works": [{"name": WORK, "kind": "film"}], "plan": [{"work": WORK}]}
        with patch("studio.vision.Clip", return_value=model):
            _, rows = broll.build_index(
                report, assets.inventory(), self.c | {"vision": True}, Mock()
            )
        self.assertEqual([r["offset"] for r in rows], [0, 1])
        self.assertEqual(broll.build_index(report, assets.inventory(), self.c, Mock())[1], [])
        self.assertEqual([s["codec_type"] for s in render.probe(path)["streams"]], ["video"])

    def test_web_watch_page_only(self):
        with patch.object(watch, "download", side_effect=self.silent) as get:
            data = META | {"action": "save", "token": web.token, "approved": "on"}
            response = web.app.test_client().post("/media", data=data)
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Saved in the local library", response.data)
            get.assert_called_once()
        self.assertEqual(assets.inventory()[0][1]["acquisition"], "yt-dlp")

    def test_trailer_watch_page_preserves_review(self):
        meta = META | {
            "edition": "Official Trailer",
            "source": "https://youtu.be/abcXYZ_1234?t=20",
            "studio": "Studio",
            "notes": "A close up",
            "window": [1, 3],
        }
        save(self.library / "trailer-sources.json", [meta])
        with patch.object(watch, "download", side_effect=self.silent) as get:
            for _ in range(2):
                trailer_import.acquire_registered({"plan": [{"work": WORK}]}, self.c, Mock())
            get.assert_called_once()
        _, credit = assets.inventory()[0]
        self.assertEqual(credit["kind"], "trailer")
        self.assertEqual(credit["window"], [1, 3])
        self.assertNotIn("audio", credit)
