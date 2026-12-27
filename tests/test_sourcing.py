import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from studio import assets, broll, narration, quality, render, scout, workflow
from studio.common import ROOT, command, defaults, read, save
from studio.web import app, token


class SourcesTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.config = defaults() | {
            "topic": "This is why Sheldon is the way he is",
            "writer": "extract",
            "visual": "Library",
            "vision": False,
            "resolution": "640x360",
            "fps": 60,
            "minutes": 8 / 60,
        }
        self.library = self.folder / "library"
        self.library.mkdir()
        patcher = patch.object(assets, "LIBRARY", self.library)
        patcher.start()
        self.addCleanup(patcher.stop)

    def scene(self, text):
        return {
            "title": "Origins",
            "text": text,
            "transition": "cut",
            "motion": "push",
            "frames": 480,
            "start": 0,
            "end": 8,
        }

    def test_two_series_and_adaptations(self):
        for topic, lines, names in [
            (
                self.config["topic"],
                ["Sheldon and his mother in Texas at school.", "Sheldon and Penny in the apartment."],
                ["Young Sheldon", "The Big Bang Theory"],
            ),
            (
                "The real reason Doom made Sue Storm his wife in Battleworld",
                ["The Secret Wars comic and Battleworld.", "Victor in the Avengers movie trailer."],
                ["Secret Wars (2015 comic book)", "Avengers: Doomsday"],
            ),
        ]:
            with patch("studio.scout.requests.get", side_effect=AssertionError):
                report = scout.discover(
                    self.folder, self.config | {"topic": topic}, [self.scene(line) for line in lines]
                )
            self.assertEqual(names, [p["work"] for p in report["plan"]])

    def test_unfamiliar_title_from_local_planner(self):
        config = self.config | {"topic": "Why Walter changed", "writer": "ollama"}
        works = [scout.work("Breaking Bad", "series", "chemistry walter")]
        with patch("studio.script.ask", return_value={"works": works}) as ask:
            for _ in range(2):
                report = scout.discover(self.folder, config, [self.scene("Walter teaches chemistry.")])
                self.assertEqual(report["plan"][0]["work"], "Breaking Bad")
            ask.assert_called_once()

    def test_rights_and_coverage_before_synthesis(self):
        image = self.library / "young.jpg"
        Image.new("RGB", (640, 360), "red").save(image)
        save(
            self.library / "collection.json",
            {"source": "test", "tags": ["Young Sheldon"], "license": "unknown"},
        )
        with patch("studio.narration.speaker") as speech, self.assertRaises(broll.CoverageError):
            narration.narrate(self.folder, self.config, [self.scene("As a child in Texas")], Mock())
        speech.assert_not_called()
        self.assertTrue(read(self.folder / "coverage.json")["gaps"])
        self.assertFalse((self.folder / "art").exists())
        save(
            self.library / "collection.json",
            {"source": "test", "tags": ["Young Sheldon"], "license": "Owned"},
        )
        chosen = assets.assets(self.folder, self.config, [self.scene("As a child in Texas")], Mock())
        self.assertEqual(chosen[0]["shots"][0]["asset"], image.relative_to(ROOT).as_posix())
        with self.assertRaises(broll.CoverageError):
            assets.assets(
                self.folder, self.config, [self.scene("Leonard and Penny in Pasadena")], Mock()
            )

    def test_review_does_not_fetch_by_default(self):
        item = scout.work("Young Sheldon", "series", "school")
        c = scout.candidate(
            item, "https://www.tvmaze.com/", "https://static.tvmaze.com/a.jpg", "Pilot"
        ) | {"id": "abc"}
        with patch("studio.scout.requests.get") as get:
            with self.assertRaises(PermissionError):
                scout.acquire(self.config, c, self.library)
            with self.assertRaises(ValueError):
                scout.acquire(self.config, c | {"image": "https://localhost/test"}, self.library, "test")
            get.assert_not_called()
        save(self.folder / "state.json", {"status": "scouted", "done": []})
        save(
            self.folder / "scout.json",
            {"candidates": [c], "plan": [], "works": [item], "topic": "Show", "warnings": []},
        )
        save(self.folder / "config.json", self.config)
        with (
            patch.object(workflow, "JOBS", self.folder.parent),
            app.test_client() as client,
            patch("studio.scout.acquire") as acquire,
        ):
            url = f"/jobs/{self.folder.name}/sources"
            self.assertIn(b"Pilot", client.get(url).data)
            data = {"item": "abc", "basis": "Licensed", "token": token}
            self.assertEqual(client.post(url, data=data).status_code, 400)
            acquire.assert_not_called()
            self.assertEqual(client.post(url, data=data | {"confirm": "on"}).status_code, 302)
            acquire.assert_called_once()

    def test_commons_filter(self):
        meta = {"LicenseShortName": {"value": "Public domain"}}
        info = {
            "width": 1000,
            "height": 800,
            "size": 30000,
            "mime": "image/jpeg",
            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Moon.jpg",
            "url": "https://upload.wikimedia.org/a.jpg",
            "extmetadata": meta,
        }
        pages = [
            {"title": "File:Moon.jpg", "imageinfo": [info | {"extmetadata": m}]}
            for m in [
                meta,
                {"LicenseShortName": {"value": "CC BY-NC"}},
                {},
                meta | {"Restrictions": {"value": "restricted"}},
            ]
        ]
        with patch("studio.scout.request", return_value={"query": {"pages": pages}}):
            items = list(scout.commons(self.config, scout.work("Moon", "subject", "")))
            self.assertEqual([c["status"] for c in items], ["open"])
        item = scout.resolve(self.config | {"topic": "Moon"}, [], [])[0]
        self.assertTrue(scout.conflicts(item, "A thin crescent moon", "full moon"))
        self.assertTrue(scout.conflicts(item, "A thin crescent moon", "crescent caricature"))
        self.assertFalse(scout.conflicts(item, "A thin crescent moon", "crescent moon at night"))

    def test_short_silent_excerpts_and_exact_timing(self):
        clip = self.library / "local.mp4"
        command(
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:r=24:d=11",
            "-f",
            "lavfi",
            "-i",
            "sine=d=11",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            str(clip),
        )
        photo = self.library / "still.png"
        Image.new("RGB", (640, 360), "green").save(photo)
        save(
            self.library / "collection.json",
            {"work": "Avengers: Doomsday", "source": "self", "license": "Owned", "tags": ["Doom"]},
        )
        config = self.config | {"topic": "Avengers Doomsday", "voice": "atlas"}
        scene = self.scene("In this trailer we see Doom.")
        selected = assets.assets(self.folder, config, [scene], Mock())[0]
        first, second = selected["shots"]
        self.assertEqual((first["frames"], second["frames"]), (300, 180))
        first["offset"] = 5
        part = self.folder / render.segment(self.folder, config, first)
        self.assertEqual(render.frames(part), 300)
        self.assertEqual([s["codec_type"] for s in render.probe(part)["streams"]], ["video"])
        wav = self.folder / "a.wav"
        command("ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=d=8:r=24000", str(wav))
        selected.update(samples=192000, audio="a.wav")
        render.render(self.folder, config, [selected], Mock())
        self.assertEqual(quality.check(self.folder, config, [selected], Mock())["frames"], 480)
        first["frames"] += 1
        second["frames"] -= 1
        with self.assertRaisesRegex(ValueError, "excerpt"):
            quality.inspect_scenes(self.folder, config, [selected])
        with self.assertRaisesRegex(ValueError, "five seconds"):
            render.segment(self.folder, config, first)

    def test_coverage_pause_and_resume(self):
        config = self.config | {
            "minutes": 1,
            "source": "examples/moon.txt",
            "topic": "Moon",
            "model": "fixture",
        }
        with patch.object(workflow, "JOBS", self.folder):
            folder = workflow.create(config)
            with patch.object(narration, "speaker", side_effect=AssertionError):
                workflow.run(folder, notify=Mock())
            state = read(folder / "state.json")
            self.assertEqual(state["status"], "needs visuals")
            self.assertEqual(state["done"][-1], "storyboard")
            before = (folder / "script.json").stat().st_mtime_ns
            for i in range(8):
                Image.new("RGB", (640, 360), (i * 25, 140, 0)).save(self.library / f"moon-{i}.jpg")
            save(
                self.library / "collection.json",
                {"source": "test", "tags": ["moon"], "license": "Owned"},
            )
            with (
                patch.object(narration, "speaker", side_effect=ValueError("ready for speech")),
                self.assertRaisesRegex(ValueError, "ready for speech"),
            ):
                workflow.run(folder, notify=Mock())
            self.assertEqual(read(folder / "coverage.json")["gaps"], [])
            self.assertEqual((folder / "script.json").stat().st_mtime_ns, before)

    def test_disabled_open_image_stays_disabled(self):
        image = self.library / "moon.jpg"
        Image.new("RGB", (640, 360), "red").save(image)
        save(
            image.with_suffix(".jpg.json"),
            {
                "source": "test",
                "tags": ["Moon"],
                "license": "CC0",
                "approved": False,
                "candidate": "locked",
            },
        )
        data = {
            "plan": [{"work": "Moon", "choices": ["locked"]}],
            "works": [scout.work("Moon", "subject", "moon")],
            "candidates": [{"id": "locked", "work": "Moon", "status": "open"}],
        }
        with (
            patch.object(scout, "discover", return_value=data),
            patch.object(scout, "acquire") as download,
        ):
            _, catalog = broll.prepare(self.folder, self.config, [], Mock())
            self.assertEqual(catalog, [])
            download.assert_not_called()

    def test_remote_lookup_without_a_profile(self):
        page = {
            "title": "Saul Goodman",
            "extract": "A fictional lawyer in the television series <i>Breaking Bad</i> and <i>Better Call Saul</i>.",
        }
        with patch.object(scout, "request", return_value={"query": {"pages": [page]}}):
            terms = scout.resolve(
                self.config | {"visual": "Sourced", "topic": "What drove Saul Goodman"}, [], []
            )
        self.assertEqual([item["name"] for item in terms], ["Breaking Bad", "Better Call Saul"])

    def test_deduplicate_official_trailer_links(self):
        url = "https://video.disney.com/watch/example-trailer"
        page = f'<a href="{url}">Trailer</a><a href=" {url} ">Again</a>'
        with patch.object(scout, "request", return_value=page):
            leads = list(scout.gallery(self.config, scout.work("Film", "film", "")))
        self.assertEqual([c["source"] for c in leads], [url])
