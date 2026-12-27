import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from studio import assets, broll, characters, scout, web
from studio.common import ROOT, defaults, read, save

DOOM = "Doctor Doom"
REED = "Reed Richards"
COMIC = "Secret Wars (2015 comic book)"


class CharacterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.config = defaults() | {
            "topic": "Doom and Reed Richards",
            "visual": "Library",
            "writer": "extract",
            "vision": False,
        }
        self.cast = scout.resolve(self.config, [], [])[0]["cast"]

    def choose(self, line, labels, *, frames=481, focused=False):
        scene = {
            "text": line,
            "title": "Rivals",
            "frames": frames,
            "motion": "push",
            "transition": "cut",
            "start": 0,
        }
        report = scout.discover(self.folder, self.config, [scene], Mock())
        catalog = [
            (
                self.folder / f"image-{i}.jpg",
                {
                    "work": COMIC,
                    "tags": ["Doom", "Reed"],
                    "characters": names,
                    "license": "Owned",
                    "source": "fixture",
                    **({"focus": [0.5, 0.4, 1]} if focused else {}),
                },
            )
            for i, names in enumerate(labels)
        ]
        broll.allocate(self.folder, self.config, [scene], report, catalog, Mock())
        self.assertEqual(sum(s["frames"] for s in scene["shots"]), frames)
        self.shots = scene["shots"]
        return read(self.folder / "characters.json")["scenes"][0]

    def test_together_prefers_shared_frame(self):
        result = self.choose("Doom confronts Reed Richards.", [[DOOM], [REED], [DOOM, REED]])
        self.assertEqual(result["result"], "together")
        self.assertEqual(result["shots"][0]["evidence"], {DOOM: "annotated", REED: "annotated"})

    def test_comparison_follows_order_and_aliases(self):
        result = self.choose(
            "Unlike Mr. Fantastic, Victor von Doom seeks control.", [[DOOM], [DOOM, REED], [REED]]
        )
        self.assertEqual(result["requested"], [REED, DOOM])
        self.assertEqual(result["intent"], "sequence")
        self.assertEqual([list(s["evidence"]) for s in result["shots"]], [[REED], [DOOM]])

    def test_split_short_comparisons_only_with_framed_portraits(self):
        line = "Unlike Mr. Fantastic, Victor von Doom seeks control."
        result = self.choose(line, [[DOOM], [REED]], frames=241, focused=True)
        self.assertEqual(result["result"], "split screen")
        self.assertEqual([s["frames"] for s in result["shots"]], [241, 241])
        self.assertEqual(len(self.shots), 1)
        self.assertEqual(self.shots[0]["evidence"], {REED: "annotated"})
        self.assertEqual(self.shots[0]["beside"]["evidence"], {DOOM: "annotated"})
        self.assertEqual(self.choose(line, [[DOOM], [REED]], frames=241)["result"], "separate")
        self.assertEqual(self.choose(line, [[DOOM], [REED]], focused=True)["result"], "separate")

    def test_pair_fallback(self):
        result = self.choose("Doom and Reed meet.", [[REED], [DOOM]])
        self.assertEqual(result["result"], "separate")
        self.assertEqual([list(s["evidence"]) for s in result["shots"]], [[DOOM], [REED]])

    def test_unmatched_uses_related_work_with_warning(self):
        result = self.choose("Doctor Doom meets Reed.", [[DOOM]])
        self.assertEqual(result["unmatched"], [REED])
        self.assertEqual(result["result"], "related")

    def test_false_substrings_and_repeated_names(self):
        self.assertEqual(characters.mentions(self.cast, "Doomsday, agreed, freed, and reeds."), [])
        self.assertEqual(
            characters.mentions(self.cast, "Victor von Doom and Doctor Doom meet Reed."), [DOOM, REED]
        )

    def test_different_frames_do_not_create_a_pair(self):
        matrix = np.eye(2)
        frames = np.array([[matrix[0]] * 3, [matrix[1]] * 3])
        samples = characters.classify(frames, [DOOM, REED], matrix, {}, 0.25)
        row = {"evidence": {COMIC: samples}}
        self.assertEqual(characters.evidence(row, COMIC, [REED], 60, 60), {DOOM: "visual"})
        self.assertEqual(characters.evidence(row, COMIC, [REED], 120, 60), {REED: "visual"})
        self.assertEqual(len(characters.evidence(row, COMIC, [DOOM, REED], 120, 60)), 1)
        frames[0, 2] = matrix[1]
        samples = characters.classify(frames, [DOOM, REED], matrix, {}, 0.25)
        self.assertEqual(set(samples[0]), {DOOM, REED})

    def test_annotations_scoped_to_window_and_file(self):
        row = {
            "limit": 300,
            "offset": 5,
            "credit": {"characters": [REED], "character_windows": {"5": ["Doom"]}},
        }
        self.assertEqual(characters.annotated(row, self.cast), [DOOM])
        row["offset"] = 0
        self.assertIsNone(characters.annotated(row, self.cast))
        (self.folder / "file.jpg").touch()
        save(
            self.folder / "collection.json",
            {"tags": ["Reed"], "source": "test", "license": "Owned", "characters": [REED]},
        )
        with patch.object(assets, "LIBRARY", self.folder):
            self.assertNotIn("characters", assets.inventory()[0][1])

    def test_reference_and_ambiguity(self):
        ref = np.array([[1, 0]])
        samples = np.array([[[1.0, 0.0]] * 3])
        prompts = np.array([[0.5, 0.5], [0.5, 0.5]])
        self.assertEqual(characters.classify(samples, [DOOM, REED], prompts, {}, 0.25), [{}])
        self.assertEqual(
            characters.classify(samples, [DOOM, REED], prompts, {REED: ref}, 0.25), [{REED: "reference"}]
        )

    def test_job_report_and_existing_server(self):
        self.choose("Reed and Doom.", [[REED, DOOM]])
        save(self.folder / "state.json", {"status": "complete", "done": []})
        with patch("studio.workflow.JOBS", self.folder.parent), web.app.test_client() as client:
            html = client.get(f"/jobs/{self.folder.name}/sources").get_data(as_text=True)
            self.assertIn("Character matches", html)
            self.assertIn("Reed Richards (annotated)", html)
            self.assertEqual(client.get("/health").data, b"Fieldnotes")
        with (
            patch("studio.web.requests.Session") as session,
            patch("studio.web.webbrowser.open") as browser,
            patch("studio.web.serve") as serve,
        ):
            session.return_value.__enter__.return_value.get.return_value = Mock(
                status_code=200, text="Fieldnotes"
            )
            web.start()
            browser.assert_called_once_with("http://127.0.0.1:8765")
            serve.assert_not_called()
