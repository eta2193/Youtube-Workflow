"""Silent studio excerpts. Discovery is separate from permission to reuse them."""

import re
import tempfile
from pathlib import Path

import requests
from PIL import Image

from .common import command, save

ENTRY = re.compile(
    r'<a href="(https://giphy\.com/gifs/([a-zA-Z0-9-]+))" data-giphy-id="([a-zA-Z0-9]+)"'
    r"[^>]*>(.*?)</a>",
    re.DOTALL,
)
CDN = "https://media.giphy.com/media/{}/giphy.gif"


def discover(config, item):
    from .scout import candidate, clean, request, words

    seen = set()
    publisher = item["publisher"]
    prefix = re.sub("[^a-z0-9]", "", publisher.lower()) + "-"
    for query in item.get("searches", [item["name"]])[:4]:
        slug = re.sub("[^a-z0-9]+", "-", query.lower()).strip("-")
        page = request(config, "https://giphy.com/search/" + slug)
        for source, key, code, body in ENTRY.findall(page):
            label = re.search(r'alt="([^"]+)"', body)
            if not (key.startswith(prefix) and key.endswith("-" + code) and label):
                continue
            title = clean(label[1])
            if code in seen or not title.endswith(" GIF by " + publisher):
                continue
            description = title.removesuffix(" GIF by " + publisher)
            terms = words(description + " " + key[len(prefix) : -len(code) - 1].replace("-", " "))
            if not set(item["match"]) <= terms or terms & {
                "meme",
                "reactions",
                "trailer",
                "teaser",
            }:
                continue
            seen.add(code)
            yield candidate(item, source, CDN.format(code), description, "promo", author=publisher)


def acquire(config, record, library, basis):
    """Never loop a GIF, include sound or infer an open license from a publisher tag."""
    if not basis.strip():
        raise PermissionError("Record the basis for using this clip")
    match = re.fullmatch(r"https://giphy\.com/gifs/[a-zA-Z0-9-]+-([a-zA-Z0-9]+)", record["source"])
    if not match or record["image"] != CDN.format(match[1]):
        raise ValueError("Invalid studio clip URL")
    if not re.fullmatch(r"[a-f0-9]{16}", record["id"]):
        raise ValueError("Invalid clip identifier")
    dest = library / "scout"
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / (record["id"] + ".mp4")
    sidecar = path.with_suffix(".mp4.json")
    if path.is_file() and sidecar.is_file():
        return path
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        gif = Path(tmp) / "source.gif"
        with (
            requests.get(
                record["image"],
                timeout=(6, 25),
                headers={"User-Agent": config["user_agent"]},
                stream=True,
                allow_redirects=False,
            ) as response,
            gif.open("wb") as out,
        ):
            response.raise_for_status()
            if (
                response.status_code != 200
                or response.headers.get("Content-Type", "").split(";")[0] != "image/gif"
            ):
                raise ValueError("Expected a GIF")
            for chunk in response.iter_content(65536):
                out.write(chunk)
                if out.tell() > 20_000_000:
                    raise ValueError("Studio clip exceeds size limit")
        with Image.open(gif, formats=["GIF"]) as im:
            if im.width * im.height > 2073600 or im.width < 320 or im.width / im.height < 1.2:
                raise ValueError("Expected a landscape clip")
            if not im.is_animated:
                raise ValueError("Still image returned for a clip")
        video = Path(tmp) / "silent.mp4"
        command(
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file",
            "-f",
            "gif",
            "-ignore_loop",
            "1",
            "-i",
            str(gif),
            "-map",
            "0:v:0",
            "-an",
            "-map_metadata",
            "-1",
            "-t",
            "10",
            "-vf",
            "crop=trunc(iw/2)*2:trunc(ih/2)*2,fps=60",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            str(video),
        )
        video.replace(path)
    save(
        sidecar,
        {
            "work": record["work"],
            "source": record["source"],
            "author": record["author"],
            "original": record["image"],
            "kind": "promo",
            "candidate": record["id"],
            "license": basis.strip(),
            "tags": [record["work"], record["label"]],
        },
    )
    return path
