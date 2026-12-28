import hashlib
import io
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from flask import Flask

from studio import desktop, script, setup, web
from studio.common import ROOT, defaults


class DesktopTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(patch.object(desktop, "ROOT", self.folder))
        self.enterContext(patch.object(desktop, "STATE", self.folder / "desktop-state.json"))
        self.enterContext(patch.object(desktop, "BIN", self.folder / "bin"))
        self.enterContext(patch.object(desktop, "paths"))

    def test_local_setup_and_diagnostics(self):
        app = Flask("studio")
        pool = ThreadPoolExecutor(max_workers=1)
        with pool, patch("studio.watch.search", return_value=[{"source": "test"}]) as search:
            desktop.attach(app, pool, "csrf")
            with app.test_client() as c:
                self.assertIn(b"Set up full studio", c.get("/setup").data)
                self.assertEqual(c.post("/setup", data={"mode": "full"}).status_code, 403)
                self.assertEqual(
                    c.post("/setup", data={"token": "csrf", "mode": "bad"}).status_code, 400
                )
                self.assertEqual(
                    c.post("/setup", data={"token": "csrf", "mode": "youtube"}).status_code, 302
                )
        search.assert_called_once()
        self.assertIn(b"returned 1 results", app.test_client().get("/setup").data)

    def test_download_checks_digest_and_only_extracts_tools(self):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as package:
            for item in ("bin/ffmpeg.exe", "bin/ffprobe.exe", "LICENSE", "bin/other.exe"):
                package.writestr("ffmpeg-9.1-essentials_build/" + item, b"fixture")
        raw = data.getvalue()
        response = MagicMock()
        response.__enter__.return_value.iter_content.return_value = [raw]
        with (
            patch.object(desktop, "doctor", side_effect=[OSError, OSError, {}]),
            patch("requests.get", return_value=response),
        ):
            with self.assertRaisesRegex(ValueError, "checksum"):
                desktop.install_tools(Mock())
            self.assertFalse(desktop.BIN.exists())
            with patch.object(desktop, "SHA256", hashlib.sha256(raw).hexdigest()):
                desktop.install_tools(Mock())
            self.assertEqual(
                {x.name for x in desktop.BIN.iterdir()}, {"ffmpeg.exe", "ffprobe.exe", "LICENSE"}
            )

    def test_basic_setup_works_without_ollama(self):
        with (
            patch.object(desktop, "install_tools", return_value={"ffmpeg": "FFmpeg"}),
            patch("studio.voices.install") as install,
            patch.object(setup, "writer") as writer,
            patch("studio.desktop.winget") as installer,
        ):
            desktop.prepare("basic", Mock())
            install.assert_called_once_with("supertonic-m1")
            self.assertTrue(desktop.STATE.exists())
            writer.assert_not_called()
            installer.assert_not_called()

    def test_existing_writer_skips_model_download(self):
        config = defaults() | {"model": "qwen2.5:1.5b"}
        with (
            patch("shutil.which", return_value="ollama"),
            patch("requests.get") as get,
            patch("requests.post") as post,
        ):
            get.return_value.json.return_value = {"models": [{"name": config["model"]}]}
            setup.writer(config, {}, Mock())
            post.assert_called_once()
            self.assertTrue(post.call_args.args[0].endswith("/api/show"))

    def test_shortcut_can_reopen_setup(self):
        with patch("studio.web.requests.Session") as session, patch("webbrowser.open") as browser:
            session.return_value.__enter__.return_value.get.return_value = Mock(
                status_code=200, text="Fieldnotes"
            )
            web.start("/setup")
            browser.assert_called_once_with("http://127.0.0.1:8765/setup")

    def test_long_form_arc(self):
        titles = ["Discovery", "Cost", "Consequence"]
        self.assertIn("early partial answer", script.narrative_direction(0, titles))
        self.assertIn("toward Consequence", script.narrative_direction(1, titles))
        self.assertIn("opening idea", script.narrative_direction(2, titles))
        self.assertNotIn("transition toward", script.narrative_direction(2, titles))
