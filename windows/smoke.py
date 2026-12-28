"""Exercise the installed entry point without opening a browser or downloading models."""

import runpy
import sys
from pathlib import Path
from unittest.mock import patch


def main():
    root = Path.cwd()
    assert Path(sys.executable).resolve() == (root / "runtime" / "python.exe").resolve()
    sys.path.insert(0, str(root))

    import onnxruntime
    import supertonic

    from studio import web

    assert "CPUExecutionProvider" in onnxruntime.get_available_providers()
    assert supertonic.TTS
    with patch.object(web, "start") as start:
        runpy.run_path(str(root / "Fieldnotes.py"), run_name="__main__")
        start.assert_called_once_with("/setup")
    with web.app.test_client() as client:
        for path, value in [
            ("/health", b"Fieldnotes"),
            ("/setup", b"Set up full studio"),
            ("/", b"Supertonic M1"),
            ("/cover", b""),
        ]:
            response = client.get(path)
            assert response.status_code == 200 and value in response.data, path
        assert client.post("/setup", data={"mode": "full"}).status_code == 403


if __name__ == "__main__":
    main()
