"""Desktop shortcut entry point. A second launch reopens the existing local server."""

import ctypes
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    os.chdir(ROOT)
    os.environ["PYTHONUTF8"] = "1"
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    os.environ["HF_HUB_DOWNLOAD_TIMEOUT"] = "120"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    if os.name == "nt":
        ctypes.windll.kernel32.SetConsoleTitleW(
            "Fieldnotes  |  Close this window to stop the studio"
        )
    from studio import desktop, web

    desktop.attach(web.app, web.pool, web.token)
    print("Fieldnotes 0.1.1  |  Keep this window open while editing or rendering.", flush=True)
    web.start("/" if desktop.ready() else "/setup")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - startup failures need a visible dialog
        text = traceback.format_exc()
        print(text)
        (ROOT / "startup.log").write_text(text, encoding="utf-8")
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(
                None,
                f"Could not start Fieldnotes.\n\n{text.splitlines()[-1]}\n\nSee {ROOT / 'startup.log'}",
                "Fieldnotes",
                16,
            )
        sys.exit(1)
