import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from studio import assets, broll, references, render, scout, web
from studio.common import ROOT, command, defaults, read, save

WORK = "Avengers: Doomsday"
HALL = "sdcc-2024-doom"
FILM = "doom-film-unmasked"
REVEAL = "At SDCC, Downey takes off his mask."
POST = "https://x.com/example/status/1234"


class ReferenceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        library = patch.object(assets, "LIBRARY", self.folder / "library")
        library.start()
        self.addCleanup(library.stop)
        self.config = defaults() | {
            "topic": "The real reason Doom looks like Tony Stark",
            "visual": "Library",
            "writer": "extract",
            "vision": False,
            "resolution": "320x180",
        }
        self.meta = {
            "work": WORK,
            "label": "Hall H reveal",
            "approved": True,
            "source": POST,
            "license": "Owned",
            "kind": "photo",
            "moment": HALL,
        }
        self.log = Mock()

    def still(self, color="navy"):
        buf = io.BytesIO()
        Image.new("RGB", (320, 180), color).save(buf, "PNG")
        buf.seek(0)
        return buf

    def scene(self, text, frames=240):
        return {
            "text": text,
            "title": "The mask",
            "frames": frames,
            "transition": "cut",
            "motion": "push",
        }

    def plan(self, line, frames=240):
        return broll.source(self.folder, self.config, [self.scene(line, frames)], self.log)[0][
            "shots"
        ]

    def test_event_context_and_offline(self):
        scenes = [
            self.scene(t)
            for t in (
                "At San Diego Comic-Con in 2024.",
                "He takes off his mask.",
                "Thor tears open Doom's mask.",
            )
        ]
        with patch("requests.get", side_effect=AssertionError):
            data = scout.discover(self.folder, self.config, scenes, self.log)
        self.assertEqual([p.get("moment") for p in data["plan"]], [None, HALL, FILM])
        self.assertFalse(data["candidates"])
        self.assertIn("Tony Stark", data["works"][0]["cast"])

    def test_no_generic_substitution_or_event_contamination(self):
        references.ingest(self.config, self.meta | {"moment": ""}, self.still("white"))
        with self.assertRaisesRegex(broll.CoverageError, HALL):
            self.plan(REVEAL)
        references.ingest(self.config, self.meta, self.still())
        shots = self.plan(REVEAL, 630)
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0]["credit"]["moment"], HALL)
        with self.assertRaisesRegex(broll.CoverageError, FILM):
            self.plan("Thor removes Doom's mask.")
        self.assertNotIn("moment", self.plan("The actor returns.")[0]["credit"])
        with self.assertRaisesRegex(broll.CoverageError, "Costume"):
            self.plan("The trailer's mask design contrasts with the comic panel.")

    def test_unverified_needs_explicit_uncertainty(self):
        references.ingest(
            self.config, self.meta | {"moment": FILM, "unverified": True}, self.still()
        )
        with self.assertRaises(broll.CoverageError):
            self.plan("Thor removes Doom's mask.")
        self.assertEqual(len(self.plan("In an unverified image Thor removes Doom's mask.")), 1)

    def test_source_form_and_photo_hosts(self):
        client = web.app.test_client()
        data = {
            **self.meta,
            "approved": "on",
            "token": web.token,
            "action": "save",
            "media": (self.still(), "file.png"),
            "focus": "0.5,0.5,1",
            "circle": "0.5,0.5,0.2",
        }
        self.assertEqual(client.get("/media").status_code, 200)
        self.assertEqual(client.post("/media", data=data).status_code, 200)
        self.assertEqual(self.plan(REVEAL)[0]["credit"]["circle"], [0.5, 0.5, 0.2])
        for url in [
            "https://i.redd.it/a.png",
            "https://pbs.twimg.com/media/a?format=jpg",
            "https://scontent.example.cdninstagram.com/a.jpg",
        ]:
            self.assertTrue(references.image_url(url))
        for url in [
            "http://i.redd.it/a",
            "https://i.redd.it.bad/a",
            "https://user@i.redd.it/a",
            "https://127.0.0.1/a",
        ]:
            self.assertFalse(references.image_url(url))

    def test_social_post_formats(self):
        reddit = [
            {
                "data": {
                    "children": [
                        {
                            "data": {
                                "title": "Reddit",
                                "url": "https://i.redd.it/a.png",
                                "gallery_data": {"items": [{"media_id": "b"}]},
                                "media_metadata": {
                                    "b": {"s": {"u": "https://preview.redd.it/b.png"}}
                                },
                            }
                        }
                    ]
                }
            }
        ]
        with patch.object(references, "fetch", return_value=json.dumps(reddit).encode()):
            urls, _ = references.resolve_post(
                self.config, "https://www.reddit.com/r/example/comments/abc/title"
            )
            self.assertEqual(len(urls), 2)
        with patch.object(
            references,
            "fetch",
            return_value=b'<meta property="og:image" content="https://s.cdninstagram.com/a.jpg">',
        ):
            urls, _ = references.resolve_post(self.config, "https://www.instagram.com/p/ABC/")
            self.assertEqual(urls, ["https://s.cdninstagram.com/a.jpg"])
        with patch.object(
            references, "fetch", side_effect=[b'{"html":"<p>Reveal</p>"}', ValueError()]
        ):
            self.assertEqual(references.resolve_post(self.config, POST), ([], "Reveal"))

    def test_report_leads_and_direct_import(self):
        save(self.folder / "state.json", {"status": "scouted", "done": []})
        save(self.folder / "config.json", self.config)
        with (
            patch.object(scout, "gallery", return_value=[]),
            patch.object(scout, "wikipedia", return_value=[]),
            patch.object(references, "social_search", side_effect=ValueError),
            patch("studio.watch.discover", return_value=[]),
        ):
            report = scout.discover(
                self.folder, self.config | {"visual": "Sourced"}, [self.scene(REVEAL)], self.log
            )
        lead = next(c for c in report["candidates"] if c.get("moment") == HALL and c["image"])
        self.assertIn(lead["id"], report["plan"][0]["choices"])
        self.assertEqual(lead["status"], "review")
        with patch("studio.workflow.JOBS", self.folder.parent):
            page = web.app.test_client().get(f"/jobs/{self.folder.name}/sources")
            self.assertIn(b"Add exact photo or clip", page.data)
        with patch.object(references, "fetch", return_value=self.still().getvalue()):
            with self.assertRaises(ValueError):
                scout.acquire(self.config, lead, assets.LIBRARY)
            path = scout.acquire(self.config, lead, assets.LIBRARY, "Owned")
        self.assertEqual(read(path.with_suffix(".png.json"))["moment"], HALL)

    def test_exact_video_excerpt_mute_and_bounds(self):
        src = self.folder / "test.mp4"
        command(
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=160x90:r=24:d=9",
            "-f",
            "lavfi",
            "-i",
            "sine=d=9",
            "-threads",
            "1",
            str(src),
        )
        meta = self.meta | {"kind": "footage", "window": [1.25, 5.25]}
        with self.assertRaises(ValueError):
            references.ingest(self.config, meta, url="https://example.org/video.mp4")
        with src.open("rb") as f:
            path = references.ingest(self.config, meta, stream=f)
        self.assertEqual([s["codec_type"] for s in render.probe(path)["streams"]], ["video"])
        shot = self.plan(REVEAL)[0]
        self.assertEqual((shot["offset"], shot["frames"], shot["clip_audio"]), (1.25, 240, "mute"))
        with self.assertRaises(broll.CoverageError):
            self.plan("Doom is seen at home.")

    def test_cue_pacing_and_emphasis(self):
        for color in ("navy", "red"):
            references.ingest(
                self.config, self.meta | {"moment": "", "cue": "green suit"}, self.still(color)
            )
        with self.assertRaises(broll.CoverageError):
            self.plan("Other suit.")
        self.assertEqual(len(self.plan("The green suit.", frames=510)), 1)
        shot = self.plan("The green suit.", frames=90)[0]
        shot["credit"]["circle"] = [0.5, 0.5, 0.2]
        file = self.folder / render.segment(self.folder, self.config, shot)
        self.assertEqual(render.frames(file), 90)
        frames = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(file),
                "-vf",
                "select=eq(n\\,0)+eq(n\\,80)",
                "-fps_mode",
                "passthrough",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ]
        )
        size = 320 * 180 * 3
        self.assertEqual(len(frames), 2 * size)
        self.assertNotEqual(frames[:size], frames[size:])
        shot["credit"].pop("circle")
        shot["credit"]["push"] = True
        name = render.segment(self.folder, self.config, shot)
        self.assertNotEqual(name, file.name)
        self.assertEqual(render.frames(self.folder / name), 90)

    def test_mandatory_trailer_preflight(self):
        from studio import trailer_import

        self.config["require_trailer"] = True
        references.ingest(self.config, self.meta | {"moment": ""}, self.still())
        with self.assertRaisesRegex(broll.CoverageError, "No direct trailer critique"):
            self.plan("This is a normal sentence.")
        line = "The trailer's mask design contrasts with the comic panel."
        with self.assertRaisesRegex(broll.CoverageError, "No matching trailer"):
            self.plan(line)
        meta = self.meta | {
            "studio": "Studio",
            "edition": "Official Trailer",
            "notes": "Silver mask",
            "window": [1.5, 3.5],
        }
        path = self.folder / "source.mp4"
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
            str(path),
        )
        with path.open("rb") as f:
            trailer_import.ingest(meta, stream=f)
        shots = self.plan(line)
        self.assertEqual((shots[0]["offset"], shots[0]["frames"]), (1.5, 120))
        self.assertIn("source_label", shots[0])
        self.assertEqual(
            read(self.folder / "coverage.json")["trailers"],
            {"analysis": 1, "imported": 1, "selected": 1},
        )

    def test_slow_pacing_does_not_split_short_stills(self):
        for color in ("navy", "red"):
            references.ingest(self.config, self.meta | {"moment": ""}, self.still(color))
        self.assertEqual(len(self.plan("One idea.", frames=510)), 1)
        self.assertEqual([s["frames"] for s in self.plan("One idea.", frames=660)], [330, 330])

    def test_reddit_search_and_post_file_ingestion(self):
        event = {"query": "example"}
        data = {
            "data": {
                "children": [
                    {"data": {"id": "aa", "title": "photo", "url": "https://i.redd.it/a.png"}}
                ]
            }
        }
        with patch.object(references, "fetch", return_value=json.dumps(data).encode()):
            item = next(references.social_search(self.config, event, "Reddit"))
        with patch.object(references, "fetch", return_value=self.still().getvalue()):
            references.ingest(
                self.config,
                self.meta | {"source": item["source"] + "?utm_source=ignored"},
                url=item["image"],
            )
        credit = self.plan(REVEAL)[0]["credit"]
        self.assertEqual(credit["source"], item["source"])

    def test_public_video_link_is_only_a_lead(self):
        url = "https://v.redd.it/abc/DASH_720.mp4?source=test"
        post = {"secure_media": {"reddit_video": {"fallback_url": url}}}
        self.assertEqual(references.reddit_media(post), [url])
        self.assertFalse(references.reddit_media(post | {"over_18": True}))
        preview = references.Preview()
        preview.feed(f'<meta property="og:video" content="{url}">')
        self.assertEqual(preview.links, [url])
        with patch.object(references, "resolve_post", return_value=([url], "video")):
            response = web.app.test_client().post(
                "/media", data={"action": "lookup", "source": POST, "token": web.token}
            )
            self.assertIn(b"Inspect clip", response.data)
        self.assertFalse(assets.inventory())
