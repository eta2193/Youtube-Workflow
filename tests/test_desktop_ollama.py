"""Exercise the installed model recovery paths with a real local HTTP endpoint."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from studio import desktop, ollama, script, web

MODEL = "qwen2.5:1.5b"


class WriterRecoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.enterContext(patch.object(ollama, "ROOT", self.folder))

    def test_job_model_repaired_despite_different_installed_size(self):
        calls = []
        names = ["qwen2.5:7b"]

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send(self, status, data):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

            def do_GET(self):
                calls.append((self.path, None))
                self.send(200, {"models": [{"name": n} for n in names]})

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                model = data["model"]
                calls.append((self.path, model))
                if self.path == "/api/pull":
                    names.append(model)
                    self.send(200, {"status": "success"})
                elif model not in names:
                    self.send(404, {"error": f"model '{model}' not found"})
                elif self.path == "/api/show":
                    self.send(200, {"details": {}})
                else:
                    self.send(200, {"response": '{"query":"Avengers"}'})

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {"ollama": f"http://127.0.0.1:{server.server_port}", "model": MODEL}
                with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""}):
                    output = script.ask(config, "Topic", {"query": {"type": "string"}}, log=Mock())
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(output, {"query": "Avengers"})
        self.assertEqual(
            calls,
            [
                ("/api/generate", MODEL),
                ("/api/tags", None),
                ("/api/pull", MODEL),
                ("/api/show", MODEL),
                ("/api/generate", MODEL),
            ],
        )

    def test_stopped_service_starts_without_install_or_pull(self):
        install = Mock()
        with (
            patch.object(ollama, "installed", side_effect=[requests.ConnectionError(), {MODEL}]),
            patch.object(ollama, "executable", return_value="ollama.exe"),
            patch("subprocess.Popen") as spawn,
            patch("requests.post") as post,
        ):
            ollama.ensure("http://127.0.0.1:11434", MODEL, Mock(), install=install)
        install.assert_not_called()
        self.assertEqual(spawn.call_args.args[0], ["ollama.exe", "serve"])
        self.assertEqual(spawn.call_args.kwargs["env"]["OLLAMA_HOST"], "127.0.0.1:11434")
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].endswith("/api/show"))

    def test_custom_model_and_unrelated_404_never_pull(self):
        with (
            patch.object(ollama, "installed", return_value=set()),
            patch.object(ollama, "_pull") as pull,
        ):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                ollama.ensure("http://127.0.0.1:11434", "custom", Mock())
            with patch("requests.post") as post:
                post.return_value.status_code = 404
                post.return_value.json.return_value = {"error": "unknown endpoint"}
                with self.assertRaisesRegex(RuntimeError, "404"):
                    ollama.generate(
                        {"model": MODEL, "ollama": "http://127.0.0.1:11434"}, {}, Mock()
                    )
            pull.assert_not_called()

    def test_repair_only_runs_writer_setup(self):
        with patch("studio.setup.writer") as writer, patch("studio.desktop.install_tools") as tools:
            desktop.prepare("ollama", Mock())
        writer.assert_called_once()
        tools.assert_not_called()

    def test_open_browser_after_server_is_available(self):
        with (
            patch.object(web, "_healthy", side_effect=[False, False, True]),
            patch.object(web.time, "sleep") as sleep,
            patch.object(web.webbrowser, "open") as browser,
        ):
            web._open_when_ready("http://127.0.0.1:8765", "/setup")
        self.assertEqual(sleep.call_count, 2)
        browser.assert_called_once_with("http://127.0.0.1:8765/setup")
