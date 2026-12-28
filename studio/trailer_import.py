"""Import reviewed local videos, public watch pages and direct downloads."""

import hashlib
import ipaddress
import socket
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import urllib3
from filelock import FileLock

from . import assets, moments
from .common import command, read, save
from .render import probe

LIMIT = 512 * 1024**2


def public_page(url):
    address = urlsplit(url)
    if (
        address.scheme != "https"
        or not address.hostname
        or address.username is not None
        or address.password is not None
        or address.port not in (443, None)
        or "\\" in url
        or any(c.isspace() for c in url)
    ):
        raise ValueError("Supply a public HTTPS source page without credentials.")
    return address


def download(url, output):
    """Connect to the checked address directly. Never follow redirects or parse watch pages."""
    address = public_page(url)
    host = address.hostname.encode("idna").decode()
    ips = [ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
    if not ips or not all(ip.is_global and not ip.is_multicast for ip in ips):
        raise ValueError("Use a public publisher download.")
    ip = next((ip for ip in ips if ip.version == 4), ips[0])
    target = address.path or "/"
    if address.query:
        target += "?" + address.query
    try:
        with (
            urllib3.HTTPSConnectionPool(
                str(ip),
                port=443,
                server_hostname=host,
                assert_hostname=host,
                cert_reqs="CERT_REQUIRED",
                timeout=urllib3.Timeout(connect=8, read=30),
            ) as pool,
            pool.urlopen(
                "GET",
                target,
                headers={"Host": host, "Accept-Encoding": "identity"},
                retries=False,
                redirect=False,
                preload_content=False,
            ) as response,
        ):
            mime = response.headers.get("Content-Type", "").split(";")[0].lower()
            if response.status != 200 or mime not in (
                "video/mp4",
                "video/webm",
                "video/quicktime",
                "application/octet-stream",
            ):
                raise ValueError(
                    "Expected a direct MP4, MOV or WebM download. Watch pages and redirects are unsupported."
                )
            for chunk in response.stream(256 * 1024, decode_content=False):
                if output.tell() + len(chunk) > LIMIT:
                    raise ValueError("Trailer exceeds 512 MiB.")
                output.write(chunk)
    except urllib3.exceptions.HTTPError:
        raise ValueError("Publisher download failed. Check the direct HTTPS link.") from None


def ingest(meta, stream=None, url=None, srt=None):
    from .broll import cleared

    if stream and url:
        raise ValueError("Choose one video file or one authorized direct URL.")
    if url and meta.get("music_free") is not True:
        raise ValueError("Only confirmed music-free direct downloads are supported.")
    if not cleared(meta) or meta.get("approved") is not True:
        raise ValueError("Confirm the source and record its use basis first.")
    credit = {"kind": "trailer", "approved": True}
    for field in ("work", "studio", "source", "license", "edition"):
        value = meta.get(field, "").strip()
        if (
            not value
            or len(value) > (450 if field == "source" else 120)
            or "\n" in value
            or "\r" in value
        ):
            raise ValueError(f"Missing or invalid trailer {field}.")
        credit[field] = value
    public_page(credit["source"])
    if not stream and not url:
        from .watch import canonical

        credit["source"] = canonical(credit["source"])
        if meta.get("dialogue_only"):
            raise ValueError("Watch pages import visuals only. Supply a local file for dialogue.")
    if meta.get("notes"):
        credit["notes"] = meta["notes"].strip()[:500]
    credit["tags"] = [credit["work"], credit["edition"]]
    if meta.get("window"):
        start, end = meta["window"]
        if not (0 <= start < end <= 900 and 1 <= end - start <= 3):
            raise ValueError("Mark a trailer excerpt of one to three seconds.")
        credit["window"] = [start, end]
        if credit.get("notes"):
            credit["tags"].append(credit["notes"])
    dialogue = meta.get("dialogue_only") is True
    if dialogue:
        if srt is None or not cleared({"license": meta.get("audio_license", "")}):
            raise ValueError("Dialogue needs an exact SRT and a separate usage basis.")
        credit["audio"] = {
            "kind": "dialogue",
            "approved": True,
            "music_free": True,
            "dialogue_only": True,
            "license": meta["audio_license"].strip(),
        }
    return store_video(credit, stream, url, srt, dialogue, "trailers", meta.get("music_free"))


def store_video(
    credit, stream, url, srt=None, dialogue=False, collection="references", music_free=False,
    *, archive_threshold=None,
):
    dest = assets.LIBRARY / collection
    dest.mkdir(parents=True, exist_ok=True)
    # Staging outside the scanned library. Ignore all supplied filenames.
    with tempfile.TemporaryDirectory(dir=assets.LIBRARY.parent) as tmp:
        raw = Path(tmp) / "input"
        if not stream and not url:
            from . import watch

            try:
                watch.download(credit["source"], raw, music_free)
                credit["acquisition"] = "yt-dlp"
            except ValueError as direct:
                if not credit["source"].startswith("https://www.youtube.com/watch?v="):
                    raise
                from . import archive_video

                if not credit.get("window") and archive_threshold is not None:
                    credit["visual_target"] = credit["tags"][0]
                    credit["clip_min"] = archive_threshold
                    credit.pop("characters", None)
                try:
                    archive_video.download(credit, raw)
                except ValueError as fallback:
                    raise ValueError(f"Direct YouTube download failed. {direct} {fallback}") from None
        else:
            with raw.open("wb") as out:
                if url:
                    download(url, out)
                else:
                    while chunk := stream.read(256 * 1024):
                        if out.tell() + len(chunk) > LIMIT:
                            raise ValueError("Video exceeds 512 MiB.")
                        out.write(chunk)
        with raw.open("rb") as f:
            header = f.read(12)
            f.seek(0)
            identity = hashlib.file_digest(f, "sha256").hexdigest()
        if header[4:8] == b"ftyp":
            fmt = "mov"
        elif header.startswith(b"\x1aE\xdf\xa3"):
            fmt = "matroska"
        else:
            raise ValueError("Expected MP4, MOV or WebM media.")
        path = dest / (identity + ".mkv")
        caption = raw.with_suffix(".srt")
        if srt is not None:
            data = srt.read(1_000_001)
            if len(data) > 1_000_000:
                raise ValueError("Trailer SRT exceeds 1 MB.")
            caption.write_bytes(data)
            if not moments.subtitles(raw):
                raise ValueError("Supply valid UTF-8 SRT cues.")
        media = raw.with_suffix(".mkv")
        command(
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file",
            "-f",
            fmt,
            "-i",
            str(raw),
            "-map",
            "0:V:0",
            *(["-map", "0:a:0"] if dialogue else ["-an"]),
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            "-c",
            "copy",
            str(media),
        )
        info = probe(media)
        if not 0 < float(info["format"]["duration"]) <= 900:
            raise ValueError("Expected a video of at most 15 minutes.")
        if credit.get("window") and credit["window"][1] > float(info["format"]["duration"]):
            raise ValueError("Selected excerpt extends beyond the source video.")
        with FileLock(str(path) + ".lock"):
            if path.exists():
                raise ValueError("Video already imported. Review its existing sidecar.")
            if caption.exists():
                caption.replace(path.with_suffix(".srt"))
            save(path.with_suffix(".mkv.json"), credit)
            media.replace(path)
    return path


def acquire_registered(report, config, log):
    """Optional trusted local catalogue. No links from model output are downloaded."""
    catalog = assets.LIBRARY / "trailer-sources.json"
    if config["visual"] != "Sourced" or not catalog.is_file():
        return
    works = {p["work"] for p in report["plan"]}
    for entry in read(catalog):
        if entry.get("work") not in works or entry.get("approved") is not True:
            continue
        try:
            from .watch import canonical

            source = entry["source"] if entry.get("download") else canonical(entry["source"])
            if any(
                m.get("kind") == "trailer"
                and m.get("source") == source
                and m.get("edition") == entry.get("edition")
                and m.get("work") == entry["work"]
                and (not m.get("source_window") or m["source_window"] == entry.get("window"))
                for _, m in assets.inventory()
            ):
                continue
            ingest(entry, url=entry.get("download"))
            log(f"Imported authorized trailer for {entry['work']}")
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            log(f"Could not import trailer for {entry['work']}: {exc}")


def review_evidence(config, log):
    """Use only the editor's observations and local SRT, never model-invented scene descriptions."""
    from . import scout, trailers

    # Profile lookup only. Never send a private library to a search engine.
    known = scout.resolve(config | {"writer": "extract", "visual": "Library"}, [], [])
    names = {w["name"].casefold() for w in known}
    topic = scout.words(config["topic"])

    def relevant(name):
        keys = scout.words(name)
        return name.casefold() in names or bool(keys and keys <= topic)

    catalog = assets.LIBRARY / "trailer-sources.json"
    if config["visual"] == "Sourced" and catalog.is_file():
        plans = [{"work": m["work"]} for m in read(catalog) if relevant(m["work"])]
        acquire_registered({"plan": plans}, config, log)
    for path, credit in assets.inventory():
        if not trailers.valid(credit) or not relevant(credit["work"]):
            continue
        notes = credit.get("notes", "")
        cues = [
            text
            for start, end, text in moments.subtitles(path)
            if 0.3 <= end - start <= trailers.MAX_LINE and 2 <= len(text.split()) <= 10
            and (not credit.get("window") or (
                abs(credit["window"][0] - start) <= 0.001 and end <= credit["window"][1]
            ))
        ][:8]
        if notes or cues:
            title = credit["work"] + " " + credit["edition"]
            yield (
                title,
                f"Trailer observations for {title}. {notes} Exact subtitle lines: {cues}",
                credit["source"],
                credit["license"],
            )
