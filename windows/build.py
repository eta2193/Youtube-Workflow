"""Build with Python 3.12, Pillow, uv and makensis. No jobs or model folders are packaged."""

import hashlib
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PYTHON = "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg"
DIGEST = "0eb85c2dfccccf1b17352de4c397f69194035b7d37149eacc16f1147d93de3b8"


def runtime(build):
    archive = build / "python.zip"
    if not archive.exists():
        urllib.request.urlretrieve(PYTHON, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("CPython archive checksum mismatch")
    target = build / "runtime"
    if target.exists():
        raise FileExistsError("Use an empty build folder for each release.")
    with zipfile.ZipFile(archive) as package:
        package.extractall(build, [n for n in package.namelist() if n.startswith("tools/")])
    (build / "tools").rename(target)
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--system-certs",
            "--no-cache",
            "--python-version",
            "3.12",
            "--python-platform",
            "x86_64-pc-windows-msvc",
            "--only-binary",
            ":all:",
            "--target",
            str(target / "Lib/site-packages"),
            "-r",
            str(HERE / "requirements.lock"),
        ],
        check=True,
    )
    for name in [
        "python.exe",
        "Lib/site-packages/nodejs_wheel/node.exe",
        "Lib/site-packages/onnxruntime/capi/onnxruntime_pybind11_state.pyd",
    ]:
        with (target / name).open("rb") as pe:
            assert pe.read(2) == b"MZ", name


def package(build):
    app = build / "app"
    app.mkdir(exist_ok=False)
    for pattern in [
        "studio/*.py",
        "studio/templates/*.html",
        "studio/static/*.css",
        "studio/static/supertonic-*.mp3",
        "examples/moon.txt*",
        "README.md",
        "config.toml",
        "visuals.toml",
    ]:
        for path in ROOT.glob(pattern):
            if path.name == "atlas.py":
                continue
            dest = app / path.relative_to(ROOT)
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(path, dest)
    shutil.copyfile(HERE / "launcher.py", app / "Fieldnotes.py")
    icon = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle((4, 4, 252, 252), 64, fill="#155540")
    draw.polygon([(93, 62), (93, 194), (194, 128)], fill="#cde696")
    icon.save(app / "Fieldnotes.ico")
    subprocess.run(
        [
            os.environ.get("MAKENSIS", "makensis"),
            "-V2",
            f"-DBUILD={build}",
            str(HERE / "setup.nsi"),
        ],
        check=True,
    )
    installer = build / "Fieldnotes-Setup-x64.exe"
    with installer.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    installer.with_suffix(".sha256").write_text(f"{digest}  {installer.name}\n")
    print(installer, digest)


if __name__ == "__main__":
    work = Path(sys.argv[1]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    runtime(work)
    package(work)
