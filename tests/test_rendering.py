import subprocess
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from studio import assets, encoding, metadata, quality, render, scout, web, workflow
from studio.common import save


class RenderingTest(unittest.TestCase):
    def setUp(self):
        self.config = {"minutes": 60, "fps": 60, "resolution": "3840x2160", "encoder": "auto"}
        self.log = Mock()

    def test_studio_preview_has_no_captions_even_for_old_jobs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(workflow, "JOBS", Path(tmp)):
            folder = Path(tmp) / "finished"
            folder.mkdir()
            save(folder / "config.json", self.config)
            save(folder / "state.json", {"done": list(workflow.STAGES), "status": "complete"})
            save(folder / "render-stats.json", {"encoder": "libx264"})
            (folder / "subtitles.srt").write_text(
                "1\n00:00:01,500 --> 00:00:03,000\n1,200\n", encoding="utf-8"
            )
            client = web.app.test_client()
            page = client.get("/jobs/finished")
            self.assertIn(b"60 fps", page.data)
            self.assertIn(b"/jobs/finished/render-stats.json", page.data)
            self.assertNotIn(b"<track", page.data)
            self.assertNotIn(b"subtitles", page.data)
            for ext in ("vtt", "srt"):
                self.assertEqual(client.get(f"/jobs/finished/subtitles.{ext}").status_code, 404)

    def test_fallback_graphics_have_no_script_or_heading(self):
        scene = {"title": "Chapter", "text": "Do not put this on screen"}
        with patch.object(
            assets, "font", side_effect=AssertionError("text in illustration")
        ):
            for visual in ("Editorial", "Print"):
                for topic in ("Moon", "Hills"):
                    assets.artwork({"topic": topic, "visual": visual}, scene, 0)

    def test_photo_comparison_framing_credits_and_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            config = self.config | {"resolution": "320x180", "topic": "Portraits"}

            def photo(color):
                path = folder / (color + ".png")
                Image.new("RGB", (120, 240), color).save(path)
                return {
                    "asset": str(path),
                    "credit": {"source": color, "license": "Owned"},
                }

            shot = dict(
                photo("red"),
                beside=photo("blue"),
                frames=12,
                motion="hold",
                transition="cut",
            )
            name = render.segment(folder, config, shot)
            self.assertEqual(render.frames(folder / name), 12)
            frame = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(folder / name),
                    "-frames:v",
                    "1",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            self.assertGreater(frame[0], 230)
            self.assertGreater(frame[-1], 230)
            scene = dict(shot, text="Compare.", chapter=0, title="View", start=0)
            with patch.object(metadata, "thumbnails"):
                info = metadata.create(folder, config, {"sources": []}, [scene])
            for color in ("red", "blue"):
                self.assertIn(color + " — Owned", info["description"])
            shot["beside"]["credit"]["focus"] = [0.7, 0.1, 1.4]
            self.assertNotEqual(name, render.segment(folder, config, shot))
            shot["beside"]["credit"]["license"] = "unknown"
            with self.assertRaisesRegex(ValueError, "credited"):
                render.segment(folder, config, shot)
            shot["beside"] = photo("green") | {"asset": "trailer.mp4"}
            with self.assertRaisesRegex(ValueError, "credited"):
                render.segment(folder, config, shot)
            with self.assertRaisesRegex(ValueError, "focus"):
                render.photo_filter({"focus": [0, 0, 0]}, 320, 180)

    def test_repetition_checks_both_sides_of_a_comparison(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(quality, "inspect_audio", return_value=10),
        ):
            folder = Path(tmp)
            config = self.config | {"minutes": 1, "voice": "supertonic-m1"}
            (folder / "voice.wav").write_bytes(b"speech")
            photos = []
            for name in ("one.jpg", "two.jpg", "three.jpg"):
                path = folder / name
                path.write_bytes(name.encode())
                photos.append(
                    {"asset": str(path), "credit": {"source": name, "license": "Owned"}}
                )
            one, two, three = photos
            pair = dict(one, beside=two, transition="cut", frames=1800)
            follow = dict(three, transition="cut", frames=1800)
            scene = {
                "text": "Test",
                "audio": "voice.wav",
                "samples": 10,
                "frames": 3600,
                "transition": "cut",
                "start": 0,
                "end": 60,
                "shots": [pair, follow],
            }
            quality.inspect_scenes(folder, config, [scene])
            follow.update(two)
            with self.assertRaisesRegex(ValueError, "repetition"):
                quality.inspect_scenes(folder, config, [scene])
            pair["beside"] = one
            with self.assertRaisesRegex(ValueError, "same photo"):
                quality.inspect_scenes(folder, config, [scene])

    def test_probe_checks_driver_at_target_size(self):
        with (
            patch.object(encoding, "command", return_value="h264_nvenc h264_qsv"),
            patch.object(
                subprocess, "run", side_effect=[Mock(returncode=1), Mock(returncode=0)]
            ) as run,
        ):
            self.assertEqual(encoding.select(self.config, self.log), "h264_qsv")
            self.assertIn("color=size=3840x2160:rate=60", run.call_args.args[0])
            self.assertIn("h264_qsv", run.call_args.args[0])

    def test_timeout_falls_back_unless_pinned(self):
        with (
            patch.object(encoding, "command", return_value="h264_nvenc"),
            patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("ffmpeg", 15)),
        ):
            self.assertEqual(encoding.select(self.config, self.log), "libx264")
            with self.assertRaisesRegex(RuntimeError, "h264_nvenc"):
                encoding.select(self.config | {"encoder": "h264_nvenc"}, self.log)

    def test_hardware_failure_rebuilds_whole_track(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(encoding, "select", return_value="h264_nvenc"),
            patch.object(
                render, "render_track", side_effect=[RuntimeError("driver"), ("cpu.txt", 1)]
            ) as track,
            patch.object(render, "assemble") as assemble,
        ):
            folder = Path(tmp)
            (folder / "final.mp4").touch()
            scenes = [{"frames": 123}, {"frames": 216000 - 123}]
            stats = render.render(folder, self.config, scenes, self.log)
            self.assertEqual(track.call_args.args[2:4], (scenes, "libx264"))
            self.assertEqual(stats["encoder"], "libx264")
            self.assertEqual(assemble.call_args.args[3], "cpu.txt")

    def test_timeline_rounds_at_every_boundary(self):
        entries = [("shot.mp4", 121)] * 1785 + [("last.mp4", 15)]
        durations = [
            Decimal(s.split()[1])
            for s in render.timeline(entries, 60).splitlines()
            if s.startswith("duration")
        ]
        elapsed = Decimal(0)
        for (_, frames), duration in zip(entries, durations, strict=True):
            elapsed += duration * 60 - frames
            self.assertLessEqual(abs(elapsed), Decimal("0.00003"))
        self.assertEqual(sum(durations), 3600)

    def test_rejects_incorrect_video_metadata(self):
        video = {
            "codec_type": "video",
            "duration": "3600",
            "width": 3840,
            "height": 2160,
            "nb_frames": "216000",
            "avg_frame_rate": "60/1",
        }
        streams = [
            video,
            {"codec_type": "audio", "duration": "3600"},
        ]
        with patch.object(quality, "probe", return_value={"streams": streams}):
            quality.verify_tracks("movie", self.config)
            streams.append({"codec_type": "subtitle", "duration": "3600"})
            with self.assertRaisesRegex(ValueError, "subtitle"):
                quality.verify_tracks("movie", self.config)
            streams.pop()
            for change in (
                {"avg_frame_rate": "60000/1001"},
                {"duration": "3600.01"},
                {"nb_frames": "215999"},
                {"width": 1920},
            ):
                streams[0] = video | change
                with self.assertRaises(ValueError):
                    quality.verify_tracks("movie", self.config)

    def test_static_panel_uses_requested_frame_rate(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "portrait.png"
            Image.new("RGB", (190, 270), "red").save(path)
            shot = {
                "asset": str(path),
                "motion": "push",
                "offset": 0,
                "transition": "fade",
                "frames": 121,
                "credit": {"kind": "comic"},
            }
            name = render.segment(folder, self.config | {"resolution": "640x360"}, shot)
            video = render.probe(folder / name)["streams"][0]
            self.assertEqual(video["nb_frames"], "121")
            self.assertEqual(video["avg_frame_rate"], "60/1")

    def test_bounded_search_preserves_query_across_pages(self):
        first = {
            "query": {"pages": [1]},
            "continue": {"gsroffset": 36, "continue": "-||", "action": "edit"},
        }
        with (
            patch.object(scout, "request", side_effect=[first, {"query": {"pages": [2]}}]) as fetch,
            patch.object(scout.time, "sleep"),
        ):
            self.assertEqual(list(scout.commons_pages({}, {"name": "Moon"}, 2)), [1, 2])
            self.assertEqual(fetch.call_args.kwargs["gsroffset"], 36)
            self.assertEqual(fetch.call_args.kwargs["action"], "query")
