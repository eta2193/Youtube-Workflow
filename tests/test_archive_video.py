"""Exercise the fallback completely offline, including exact MP4 sample boundaries."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from studio import archive_video, assets, references, render, trailer_import, watch
from studio.common import ROOT, command, read

ID = "abcXYZ_1234"
PAGE = "https://www.youtube.com/watch?v=" + ID
URL = f"https://archive.org/download/youtube-{ID}/{ID}.mp4"
RECORD = {
    "identifier": "youtube-" + ID,
    "originalurl": PAGE,
    "title": "Space | VFX Breakdown",
    "mediatype": "movies",
}
CREDIT = {"work": "Space", "source": PAGE, "license": "Owned", "approved": True}


class SearchTest(unittest.TestCase):
    @patch.dict(os.environ, {"YOUTUBE_DATA_API_KEY": ""})
    def test_blocked_search_continues_for_other_works(self):
        docs = [
            RECORD,
            RECORD | {"originalurl": PAGE[:-1] + "9"},
            RECORD | {"title": "Space concept trailer"},
            RECORD | {"title": "Space Official Trailer"},
        ]
        with (
            patch.object(watch, "search", side_effect=ValueError("HTTP 403")) as direct,
            patch("studio.scout.request", return_value={"response": {"docs": docs}}),
        ):
            warnings = []
            rows = list(
                watch.discover(
                    [("Space", "Space", {}), ("Space", "Space official trailer", None)], warnings
                )
            )
        direct.assert_called_once()
        self.assertIn("403", warnings[0])
        self.assertEqual(
            [r["label"] for _, _, r in rows], [RECORD["title"], "Space Official Trailer"]
        )
        self.assertTrue(all(r["source"] == PAGE and r["archive"].endswith(ID) for _, _, r in rows))

    def test_search_success_keeps_archived_options_and_merges_duplicates(self):
        online = {"source": PAGE, "label": "Live result"}
        archived = online | {"label": "Mirror", "archive": URL}
        other = {"source": PAGE[:-1] + "5", "label": "Other", "archive": URL + "5"}
        with (
            patch.object(watch, "search", return_value=[online]),
            patch.object(archive_video, "search", return_value=[archived, other]),
        ):
            rows = list(watch.discover([("Space", "Space", None)], []))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][2]["label"], "Live result")
        self.assertEqual(rows[0][2]["archive"], URL)
        self.assertEqual(rows[1][2], other)

    @patch.dict(os.environ, {"YOUTUBE_DATA_API_KEY": "test-key"})
    def test_empty_results_try_api_without_exposing_key(self):
        with (
            patch.object(watch, "search", return_value=[]),
            patch.object(archive_video, "search", return_value=[]),
            patch("requests.get") as get,
        ):
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            response.json.return_value = {
                "items": [{"id": {"videoId": ID}, "snippet": {"title": "A &amp; B"}}]
            }
            rows = list(watch.discover([("Space", "Space", None)], []))
            self.assertEqual(rows[0][2]["label"], "A & B")
            self.assertEqual(get.call_args.kwargs["headers"]["X-Goog-Api-Key"], "test-key")
            self.assertNotIn(
                "test-key", str(get.call_args.args) + str(get.call_args.kwargs["params"])
            )
            response.status_code = 403
            with self.assertRaisesRegex(ValueError, "API search unavailable"):
                watch.api_search("Space", "test-key")

    def test_wrong_upload_and_restricted_items_fail(self):
        with patch("requests.get") as get:
            response = get.return_value.__enter__.return_value
            response.status_code = 200
            for meta in [
                RECORD | {"originalurl": PAGE[:-1] + "9"},
                RECORD | {"access-restricted-item": "true"},
            ]:
                response.json.return_value = {"metadata": meta}
                with self.assertRaisesRegex(ValueError, "provenance"):
                    archive_video.metadata(PAGE)

    def test_unexpected_body_or_redirect_is_never_read(self):
        session = MagicMock()
        response = session.get.return_value.__enter__.return_value
        reader = archive_video.Ranges(session, URL, 100)
        response.is_redirect = False
        for status in (200, 206):
            response.status_code = status
            response.headers = {"Content-Range": "bytes 1-8/100"}
            with self.assertRaisesRegex(ValueError, "byte range"):
                reader.get(0, 8)
        response.is_redirect = True
        response.headers = {"Location": "https://archive.org.example/" + ID + ".mp4"}
        with self.assertRaisesRegex(ValueError, "redirect"):
            reader.get(0, 8)
        response.raw.read.assert_not_called()

    def test_no_requests_without_approval_or_trailer_timing(self):
        with patch.object(archive_video, "metadata") as fetch:
            for credit in [
                CREDIT | {"approved": False},
                CREDIT | {"audio": {"kind": "dialogue"}},
                CREDIT | {"kind": "trailer", "visual_target": "space"},
                CREDIT | {"kind": "trailer", "window": [0, 4]},
            ]:
                with self.assertRaises(ValueError):
                    archive_video.download(credit, None)
            fetch.assert_not_called()


class PictureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.enterContext(patch.object(assets, "LIBRARY", folder / "library"))
        movie = folder / "source.mp4"
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=24:d=6",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=920:d=6",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-g",
            "48",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(movie),
        )
        data = movie.read_bytes()
        packets = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "quiet",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "packet=pos,size",
                    "-of",
                    "json",
                    str(movie),
                ]
            )
        )["packets"]
        self.assertTrue(packets)

        def read_range(reader, start, count):
            for packet in packets:
                pos, size = int(packet["pos"]), int(packet["size"])
                self.assertFalse(
                    start < pos + size and pos < start + count, "Requested audio bytes"
                )
            return data[start : start + count]

        self.enterContext(patch.object(archive_video.Ranges, "get", read_range))
        self.enterContext(patch.object(archive_video, "metadata", return_value=(URL, len(data))))
        self.enterContext(patch.object(watch, "download", side_effect=ValueError("HTTP 403")))

    def test_timed_trailer_fallback_is_silent_and_retains_source_times(self):
        path = trailer_import.ingest(
            CREDIT | {"edition": "Official Trailer", "studio": "Studio", "window": [1.25, 3.25]}
        )
        credit = read(path.with_suffix(".mkv.json"))
        self.assertEqual(credit["source_window"], [1.25, 3.25])
        self.assertEqual(credit["window"], [0, 2])
        self.assertEqual(credit["source"], PAGE)
        self.assertEqual(credit["acquisition"], "Internet Archive")
        info = render.probe(path)
        self.assertEqual([s["codec_type"] for s in info["streams"]], ["video"])
        self.assertAlmostEqual(float(info["format"]["duration"]), 2, places=2)

    def test_automatic_match_on_real_keyframes(self):
        with patch("studio.vision.Clip") as clip:
            clip.return_value.query.return_value = np.array([1.0])
            clip.return_value.embed.side_effect = [np.array([[x]]) for x in (0.1, 0.8, 0.2)]
            path = references.ingest(
                {"vision": True},
                CREDIT | {"kind": "footage", "label": "spaceship"},
            )
            credit = read(path.with_suffix(".mkv.json"))
            self.assertEqual(credit["source_window"], [2, 4])
            self.assertEqual(credit["selection_target"], "spaceship")
            self.assertNotIn("visual_target", credit)
