"""Public watch pages, metadata searches and approved downloads via yt-dlp."""

import html
import json
import os
import re
import shutil
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution
from urllib.parse import parse_qs

from .trailer_import import LIMIT, public_page

YT_ID = re.compile(r"[A-Za-z0-9_-]{11}")
SITES = {
    "x.com": r"/\w+/status/\d+",
    "twitter.com": r"/\w+/status/\d+",
    "reddit.com": r"/(?:r/[\w-]+/)?comments/[a-zA-Z0-9]+(?:/[\w-]+)?",
    "instagram.com": r"/(?:p|reel)/[\w-]+",
    "vimeo.com": r"/\d+",
    "video.disney.com": r"/watch/[\w-]+",
    "commons.wikimedia.org": r"/wiki/File:[^/]+\.(?:webm|mov|mp4)",
}


def canonical(url):
    """Only single public items. Tracking, playlist and start-time parameters are discarded."""
    page = public_page(url)
    host = page.hostname.removeprefix("www.")
    path = page.path.rstrip("/")
    if host in ("youtube.com", "m.youtube.com", "youtu.be"):
        if host == "youtu.be":
            vid = path[1:]
        elif path == "/watch":
            vid = parse_qs(page.query).get("v", [""])[0]
        elif path.startswith(("/shorts/", "/embed/")):
            vid = path.split("/", 2)[2]
        else:
            vid = ""
        if YT_ID.fullmatch(vid):
            return "https://www.youtube.com/watch?v=" + vid
    if host in SITES and re.fullmatch(SITES[host], path, re.IGNORECASE):
        if host in ("reddit.com", "instagram.com"):
            host = "www." + host
        return f"https://{host}{path}"
    raise ValueError("Unsupported watch page. Use a single public video or a local file.")


def _run(args, timeout, cwd=None):
    # Do not inherit downloader configuration, cookies, third-party plugins or executable hooks.
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--ignore-config",
        "--no-plugin-dirs",
        "--no-remote-components",
        "--compat-options",
        "no-certifi",
        "--no-playlist",
        "--no-check-formats",
        "--no-progress",
        "--no-warnings",
        "--socket-timeout",
        "12",
        "--retries",
        "1",
        "--extractor-retries",
        "0",
        "--encoding",
        "utf-8",
    ]
    node = shutil.which("node")
    if sys.platform == "win32":
        try:
            bundled = distribution("nodejs-wheel-binaries").locate_file("nodejs_wheel/node.exe")
            if bundled.is_file():
                node = str(bundled)
        except PackageNotFoundError:
            pass
    if node:
        cmd.extend(["--js-runtimes", "node:" + node])
    try:
        result = subprocess.run(
            [*cmd, *args],
            cwd=cwd,
            capture_output=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("yt-dlp timed out.") from None
    if result.returncode:
        # Raw diagnostics can contain credentials and temporary URLs.
        status = re.search(r"(?:HTTP Error|Tunnel connection failed:)\s*(\d{3})", result.stderr)
        if "Tunnel connection failed: 403" in result.stderr:
            raise ValueError("Network refused the video host (HTTP 403).")
        if status:
            raise ValueError(f"Video provider returned HTTP {status[1]}.")
        if "requested format" in result.stderr.lower():
            raise ValueError("No eligible video format available. Use an authorized local file.")
        if "No module named yt_dlp" in result.stderr:
            raise ValueError("Run setup.cmd to install yt-dlp.")
        raise ValueError(
            "yt-dlp could not retrieve this public video. Check availability or update yt-dlp."
        )
    return result.stdout


def search(query):
    """Find up to five leads. A title match does not authorize or trigger a download."""
    raw = _run(
        [
            "--flat-playlist",
            "--skip-download",
            "--dump-json",
            "--",
            "ytsearch5:" + query[:160],
        ],
        35,
    )
    for line in raw.splitlines()[:5]:
        item = json.loads(line)
        if not isinstance(item, dict):
            continue
        video_id = item.get("id") or ""
        duration = item.get("duration") or 0
        if (
            not isinstance(video_id, str)
            or not YT_ID.fullmatch(video_id)
            or item.get("is_live")
            or item.get("live_status") in ("is_live", "is_upcoming")
            or not isinstance(duration, (int, float))
            or duration > 900
        ):
            continue
        yield {
            "source": "https://www.youtube.com/watch?v=" + video_id,
            "label": (item.get("title") or "YouTube video")[:200],
            "author": (item.get("channel") or item.get("uploader") or "")[:120],
        }


def api_search(query, key):
    """Optional official search. The key never goes into the URL, config or cache."""
    import requests

    params = {"q": query[:160], "part": "snippet", "type": "video", "maxResults": 5}
    try:
        with requests.get(
            "https://www.googleapis.com/youtube/v3/search",
            params=params,
            headers={"X-Goog-Api-Key": key},
            allow_redirects=False,
            timeout=(6, 12),
        ) as response:
            if response.status_code != 200:
                raise ValueError
            records = response.json()["items"]
        rows = []
        for item in records:
            video_id = item["id"].get("videoId", "")
            info = item["snippet"]
            if not YT_ID.fullmatch(video_id) or info.get("liveBroadcastContent") in (
                "live",
                "upcoming",
            ):
                continue
            rows.append(
                {
                    "source": "https://www.youtube.com/watch?v=" + video_id,
                    "label": html.unescape(info["title"])[:200],
                    "author": html.unescape(info.get("channelTitle", ""))[:120],
                }
            )
        return rows
    except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError):
        raise ValueError("YouTube Data API search unavailable.") from None


def discover(queries, warnings):
    """Remember failed providers only for the current scout pass."""
    from . import archive_video

    direct = archive = True
    key = os.environ.get("YOUTUBE_DATA_API_KEY")
    for work, query, event in queries[:14]:
        records = []
        if direct:
            try:
                records = list(search(query))
            except (ValueError, OSError) as exc:
                warnings.append(f"YouTube search · {exc} Trying alternative indexes.")
                direct = False
        if not records and key:
            try:
                records = api_search(query, key)
            except ValueError as exc:
                warnings.append(str(exc))
                key = None
        # Search and media access can fail independently. Keep archived choices
        # alongside live leads, merging provenance when both find the same upload.
        merged = {row["source"]: row for row in records}
        if archive:
            try:
                for row in archive_video.search(query):
                    lead = merged.setdefault(row["source"], row)
                    lead["archive"] = row["archive"]
            except ValueError as exc:
                warnings.append(str(exc))
                archive = False
        for record in merged.values():
            yield work, event, record
        if not any((key, direct, archive)):
            break


def download(url, raw, music_free=False):
    """Choose a separate silent rendition before transfer. Never fall back to a soundtrack."""
    source = canonical(url)
    # Let the extractor select a smaller rendition when the largest exceeds the limit.
    direct = (
        f"[protocol=https][ext~='^(mp4|webm|mov)$'][filesize<=?{LIMIT}][filesize_approx<=?{LIMIT}]"
    )
    selector = "bv[acodec=none]" + direct
    if music_free is True:
        selector += "/b" + direct
    _run(
        [
            "--playlist-items",
            "1",
            "--max-filesize",
            str(LIMIT),
            "--match-filter",
            "!is_live & !has_drm & duration <=? 900",
            "--no-write-subs",
            "--no-write-auto-subs",
            "--no-embed-subs",
            "--format",
            selector,
            "--output",
            "input.%(ext)s",
            "--",
            source,
        ],
        240,
        raw.parent,
    )
    files = [raw.with_suffix(s) for s in (".mp4", ".webm", ".mov") if raw.with_suffix(s).is_file()]
    if len(files) != 1 or not 0 < files[0].stat().st_size <= LIMIT:
        raise ValueError("No eligible single video within the 15 minute and 512 MiB limits.")
    files[0].replace(raw)


def acquire_registered(report, config, log):
    """Fetch only locally approved references relevant to the current narration."""
    from . import assets, broll, references
    from .common import read

    catalog = assets.LIBRARY / "clip-sources.json"
    if config["visual"] != "Sourced" or not catalog.is_file():
        return
    for entry in read(catalog):
        if entry.get("approved") is not True or not any(
            p["work"] == entry.get("work")
            and p.get("moment") == entry.get("moment")
            and (not entry.get("cue") or broll.matches_cue(p["text"], entry["cue"]))
            for p in report["plan"]
        ):
            continue
        try:
            url = canonical(entry["source"])
            if any(
                meta.get("source") == url
                and meta.get("work") == entry["work"]
                and (
                    not meta.get("source_window")
                    or meta["source_window"] == entry.get("window")
                    or (
                        not entry.get("window")
                        and meta.get("selection_target") == entry.get("label")
                        and meta.get("cue", "") == entry.get("cue", "")
                        and meta.get("moment", "") == entry.get("moment", "")
                    )
                )
                for _, meta in assets.inventory()
            ):
                continue
            references.ingest(config, entry | {"kind": "footage", "source": url})
            log(f"Imported approved clip for {entry['work']}")
        except (ValueError, RuntimeError, OSError, KeyError) as exc:
            log(f"Could not import clip for {entry['work']}: {exc}")
