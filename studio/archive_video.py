"""Short picture-only excerpts from public, exact-ID YouTube copies on Internet Archive."""

import json
import math
import re
import struct
import subprocess
import time
from urllib.parse import urljoin, urlsplit

import requests
import urllib3

from .trailer_import import LIMIT

BASE = "https://archive.org"
HEADERS = {
    "Accept-Encoding": "identity",
    "User-Agent": "LocalDocumentaryStudio/1.0 (https://github.com/eta2193/Youtube-Workflow)",
}


def _matches(record, video_id):
    from .watch import canonical

    if not isinstance(record, dict) or record.get("identifier") != "youtube-" + video_id:
        return False
    original = record.get("originalurl")
    try:
        return (
            isinstance(original, str)
            and canonical(original) == "https://www.youtube.com/watch?v=" + video_id
        )
    except ValueError:
        return False


def search(query):
    """Only return public records that name the same YouTube URL as the archive ID."""
    from .watch import YT_ID

    terms = re.findall(r"[^\W_]+", query.casefold())[:12]
    trailer = "trailer" in terms
    comic = terms[-1:] == ["comic"]
    if comic:
        terms = terms[:-1]
    if trailer:
        terms = [t for t in terms if t not in {"official", "trailer"}]
    if not terms:
        return []
    title = " ".join(terms)
    q = f'identifier:youtube-* AND mediatype:movies AND title:"{title}"'
    if trailer:
        q += " AND title:trailer"
    params = {
        "q": q,
        "fl[]": ["identifier", "title", "originalurl", "creator"],
        "rows": 75,
        "output": "json",
    }
    try:
        from .scout import request

        data = request(
            {"user_agent": HEADERS["User-Agent"]}, BASE + "/advancedsearch.php", **params
        )
        docs = data["response"]["docs"]
        if not isinstance(docs, list):
            raise TypeError
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise ValueError("Internet Archive search unavailable.") from None
    leads = []
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        vid = str(doc.get("identifier", "")).removeprefix("youtube-")
        if not YT_ID.fullmatch(vid) or not _matches(doc, vid):
            continue
        label = str(doc.get("title") or "")[:200]
        # Do not present obvious edits, predictions or commentary as source footage.
        if any(
            term not in terms and re.search(r"\b" + term + r"\b", label, re.IGNORECASE)
            for term in ("fortnite", "gta", "commercial", "sponsored", "advertisement")
        ):
            continue
        if re.search(r"\b(?:presented by|sponsored by|in partnership with)\b", label, re.IGNORECASE):
            continue
        if not trailer and re.search(r"\b(?:trailer|teaser)\b", label, re.IGNORECASE):
            continue
        if comic and not re.search(r"\b(?:comic[s]?|graphic novel|panel[s]?)\b", label, re.IGNORECASE):
            continue
        if trailer and not re.search(
            r"\b(?:official|final|teaser) (?:final )?trailer\b", label, re.IGNORECASE
        ):
            continue
        if not label or re.search(
            r"\b(?:reaction|parody|fan[- ]?made|concept|meme|review|podcast|prediction|fake|edit|remix|remake|mashup|fanmade)\b",
            label,
            re.IGNORECASE,
        ):
            continue
        leads.append(
            {
                "source": "https://www.youtube.com/watch?v=" + vid,
                "label": label,
                "author": str(doc.get("creator") or "")[:120],
                "archive": BASE + "/details/youtube-" + vid,
            }
        )
    leads.sort(
        key=lambda r: (
            not re.search(r"\b(?:official|final) (?:final )?trailer\b", r["label"], re.IGNORECASE)
            if trailer
            else not re.search(
                r"\b(?:visual effects|vfx|featurette|behind the scenes)\b", r["label"], re.IGNORECASE
            ),
            not re.search(r"\b(?:clip|interview|footage)\b", r["label"], re.IGNORECASE)
            if not trailer
            else False,
            not r["label"].casefold().startswith(terms[0]),
            len(r["label"]),
        )
    )
    if trailer:
        return leads[:5]
    # Keep more focused making-of footage while bounding generic results.
    return leads[:5] + [
        row
        for row in leads[5:10]
        if re.search(
            r"\b(?:clip|vfx|featurette|visual effects|behind the scenes)\b", row["label"], re.IGNORECASE
        )
    ]


def metadata(source):
    from .watch import canonical

    url = canonical(source)
    if not url.startswith("https://www.youtube.com/watch?v="):
        raise ValueError("Only YouTube watch pages have an archive fallback.")
    vid = url.split("=")[1]
    item = "youtube-" + vid
    with requests.get(
        BASE + "/metadata/" + item, headers=HEADERS, timeout=(6, 15), allow_redirects=False
    ) as response:
        if response.status_code != 200:
            raise ValueError("No public archive record.")
        data = response.json()
    meta = data.get("metadata", {})
    if (
        not _matches(meta, vid)
        or data.get("is_dark")
        or meta.get("access-restricted-item")
        or meta.get("mediatype") != "movies"
    ):
        raise ValueError("No public archive copy with matching YouTube provenance.")
    for entry in data.get("files", []):
        if (
            entry.get("name") == vid + ".mp4"
            and not entry.get("private")
            and entry.get("format") == "h.264"
            and 0 < int(entry["size"]) <= LIMIT
            and 0 < float(entry.get("length", 0)) <= 900
        ):
            return BASE + "/download/" + item + "/" + vid + ".mp4", int(entry["size"])
    raise ValueError("No eligible H.264 archive copy within size and duration limits.")


class Ranges:
    """Require exact HTTP ranges on the same public file, including after CDN redirects."""

    def __init__(self, session, url, size):
        self.session, self.url, self.size = session, url, size
        self.deadline = time.monotonic() + 210
        self.etag = None

    def get(self, start, count):
        for attempt in range(2):
            try:
                return self._request(start, count)
            except (requests.ConnectionError, requests.Timeout, urllib3.exceptions.HTTPError):
                if attempt:
                    raise ValueError("Archive connection interrupted. Retry the excerpt.") from None
                time.sleep(1)

    def _request(self, start, count):
        if not (0 <= start < start + count <= self.size and count <= 16 * 1024**2):
            raise ValueError("Invalid archive byte range.")
        end = start + count - 1
        for _ in range(4):
            if time.monotonic() > self.deadline:
                raise ValueError("Archive excerpt timed out.")
            with self.session.get(
                self.url,
                headers=HEADERS | {"Range": f"bytes={start}-{end}"},
                stream=True,
                timeout=(6, 15),
                allow_redirects=False,
            ) as result:
                if result.is_redirect:
                    dest = urljoin(self.url, result.headers["Location"])
                    parts = urlsplit(dest)
                    if (
                        parts.scheme != "https"
                        or not re.fullmatch(r"(?:[a-zA-Z0-9-]+\.)*archive\.org", parts.netloc)
                        or not parts.path.endswith("/" + self.url.split("/")[-1])
                    ):
                        raise ValueError("Unexpected archive redirect.")
                    self.url = dest
                    continue
                if (
                    result.status_code != 206
                    or result.headers.get("Content-Range") != f"bytes {start}-{end}/{self.size}"
                    or result.headers.get("Content-Encoding", "identity") != "identity"
                ):
                    raise ValueError(
                        f"Archive did not supply the requested byte range (HTTP {result.status_code})."
                    )
                etag = result.headers.get("ETag")
                if self.etag and self.etag != etag:
                    raise ValueError("Archive copy changed while reading.")
                self.etag = etag
                body = result.raw.read(count)
                if len(body) != count:
                    raise ValueError("Short archive response.")
                return body
        raise ValueError("Too many archive redirects.")


def index(path, reader):
    """Read only MP4 box headers and the movie index. Leave media payloads empty."""
    pos = 0
    payload = None
    seen = set()
    with path.open("wb") as out:
        for _ in range(16):
            head = reader.get(pos, 8)
            length, box = struct.unpack(">I4s", head)
            if (
                length < 8
                or pos + length > reader.size
                or box not in {b"ftyp", b"moov", b"free", b"mdat", b"skip"}
            ):
                raise ValueError("Unsupported MP4 layout.")
            out.seek(pos)
            out.write(head)
            if box in {b"ftyp", b"moov", b"mdat"}:
                if box in seen:
                    raise ValueError("Ambiguous MP4 layout.")
                seen.add(box)
            if box in {b"ftyp", b"moov"}:
                if length > (4096 if box == b"ftyp" else 8 * 1024**2):
                    raise ValueError("Oversized MP4 index.")
                body = reader.get(pos + 8, length - 8)
                if box == b"moov" and (
                    b"avc1" not in body
                    or any(
                        marker in body for marker in (b"encv", b"enca", b"sinf", b"pssh", b"mvex")
                    )
                ):
                    raise ValueError("Only plain, unprotected AVC files are supported.")
                out.write(body)
            if box == b"mdat":
                payload = (pos + 8, pos + length)
            pos += length
            if pos == reader.size:
                break
        if pos != reader.size or len(seen) != 3 or not payload:
            raise ValueError("Incomplete MP4 index.")
        out.truncate(reader.size)
    # No parsing of missing frame data. libavformat reads packet positions and sync flags
    # from the MP4 sample tables. Check every track for overlaps before any media request.
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-fflags",
            "+noparse+nofillin",
            "-show_entries",
            "packet=pos,size,stream_index,pts_time,flags:stream=index,codec_type,codec_name,width,height,duration,nb_frames",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    info = json.loads(probe.stdout)
    tracks = [s for s in info["streams"] if s["codec_type"] == "video"]
    if len(tracks) != 1 or tracks[0]["codec_name"] != "h264":
        raise ValueError("Expected one AVC picture track.")
    video = tracks[0]
    if not (
        0 < float(video["duration"]) <= 900 and 0 < video["width"] * video["height"] <= 3840 * 2160
    ):
        raise ValueError("Unsupported video dimensions or duration.")
    before = payload[0]
    frames = []
    for packet in sorted(info["packets"], key=lambda p: int(p["pos"])):
        start, size = int(packet["pos"]), int(packet["size"])
        if not before <= start < start + size <= payload[1]:
            raise ValueError("Overlapping or invalid media samples.")
        before = start + size
        if packet["stream_index"] == video["index"]:
            frames.append((float(packet["pts_time"]), start, size, "K" in packet["flags"]))
    if not frames or len(frames) != int(video["nb_frames"]):
        raise ValueError("Incomplete video sample table.")
    return frames, float(video["duration"])


def picture_ranges(frames, start, end):
    keys = [i for i, p in enumerate(frames) if p[3] and p[0] <= start]
    if not keys:
        raise ValueError("No preceding picture keyframe.")
    first = keys[-1]
    last = max(i for i, p in enumerate(frames) if p[0] < end)
    ranges = []
    for _, pos, size, _ in frames[first : last + 1]:
        if ranges and ranges[-1][0] + ranges[-1][1] == pos:
            ranges[-1][1] += size
        else:
            ranges.append([pos, size])
    if not 0 < len(ranges) <= 300 or sum(n for _, n in ranges) > 64 * 1024**2:
        raise ValueError("Choose a shorter interval nearer a keyframe.")
    return ranges, frames[first][0], last - first + 1


def _suggest(path, reader, frames, duration, label, threshold):
    """Rank a bounded set of actual source keyframes when a reviewed clip has no timing."""
    import numpy as np

    from .vision import Clip

    try:
        model = Clip(offline=True)
    except (OSError, ImportError) as exc:
        raise ValueError("Install the local visual model or mark an exact interval.") from exc
    query = model.query(label)
    starts = [t for t, _, _, key in frames if key] + [duration]
    choices = [
        (t, p, n, min(right - t, 4.0))
        for (t, p, n, _), right in zip(
            (frame for frame in frames if frame[3]), starts[1:], strict=True
        )
        if right - t >= 1.1
    ]
    if not choices:
        raise ValueError("No sufficiently long source shot. Mark an exact interval.")
    subset = np.linspace(0, len(choices) - 1, min(12, len(choices)), dtype=int)
    scored = []
    for i in subset:
        when, pos, size, length = choices[i]
        with path.open("r+b") as f:
            f.seek(pos)
            f.write(reader.get(pos, size))
        pixels = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "quiet",
                "-threads",
                "1",
                "-fflags",
                "+noparse+nofillin",
                "-analyzeduration",
                "1",
                "-probesize",
                "32",
                "-ss",
                str(when),
                "-noaccurate_seek",
                "-protocol_whitelist",
                "file",
                "-an",
                "-f",
                "mov",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
                "-vf",
                "scale=224:224",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "-",
            ],
            capture_output=True,
            timeout=12,
            check=False,
        ).stdout
        if len(pixels) != 224 * 224 * 3:
            continue
        rgb = np.frombuffer(pixels, np.uint8).reshape(1, 224, 224, 3)
        if rgb.std() < 12:
            continue
        score = float(model.embed(rgb)[0] @ query)
        if score >= threshold:
            scored.append((score, when, length))
    if not scored:
        raise ValueError("No clear match in the keyframes. Provide an exact interval.")
    _, when, length = max(scored)
    return [when, when + length]


def extract(path, raw, start, end, keyframe, count):
    """Remux only the selected packets, then decode from the preceding sync frame."""
    video = path.with_suffix(".silent.mp4")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "quiet",
            "-nostdin",
            "-fflags",
            "+noparse+nofillin",
            "-analyzeduration",
            "1",
            "-probesize",
            "32",
            "-ss",
            str(keyframe),
            "-noaccurate_seek",
            "-an",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-an",
            "-c:v",
            "copy",
            "-frames:v",
            str(count),
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            str(video),
        ],
        check=True,
        timeout=25,
    )
    frames = math.ceil((end - start) * 60 - 1e-6)
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-threads",
            "2",
            "-ss",
            str(start - keyframe),
            "-protocol_whitelist",
            "file",
            "-i",
            str(video),
            "-map",
            "0:v:0",
            "-an",
            "-map_metadata",
            "-1",
            "-vf",
            "fps=60,tpad=stop_mode=clone:stop_duration=0.08",
            "-frames:v",
            str(frames),
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-f",
            "mp4",
            str(raw),
        ],
        capture_output=True,
        check=True,
        timeout=45,
    )
    from .render import probe

    tracks = probe(raw)["streams"]
    if (
        len(tracks) != 1
        or tracks[0]["codec_type"] != "video"
        or int(tracks[0]["nb_frames"]) != frames
    ):
        raise ValueError("Incomplete archive excerpt.")


def download(credit, raw):
    """Only for previously approved visual uses. Never retrieve a multiplexed media body."""
    from . import broll, trailers

    if credit.get("approved") is not True or not broll.cleared(credit) or credit.get("audio"):
        raise ValueError("Only reviewed silent excerpts can use the archive.")
    window = credit.get("window")
    target = credit.get("visual_target")
    if not window and (trailers.is_trailer(credit) or not target):
        raise ValueError("Set exact start and end times for the archive fallback.")
    if trailers.is_trailer(credit) and not 1 <= window[1] - window[0] <= 3:
        raise ValueError("Mark a trailer excerpt of one to three seconds.")
    try:
        url, size = metadata(credit["source"])
        path = raw.parent / "index.mp4"
        with requests.Session() as session:
            reader = Ranges(session, url, size)
            frames, duration = index(path, reader)
            if not window:
                window = _suggest(
                    path, reader, frames, duration, target, credit.get("clip_min", 0.17)
                )
            start, end = window
            if not (0 <= start < end <= duration and 0.75 <= end - start <= 5):
                raise ValueError("Invalid archive excerpt time.")
            spans, when, count = picture_ranges(frames, start, end)
            with path.open("r+b") as out:
                for offset, n in spans:
                    data = reader.get(offset, n)
                    out.seek(offset)
                    out.write(data)
        extract(path, raw, start, end, when, count)
    except (
        requests.RequestException,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        OverflowError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("The archive could not provide a complete video-only excerpt.") from exc
    credit.update(
        acquisition="Internet Archive",
        link=BASE + "/details/" + url.split("/")[-2],
        source_window=[start, end],
        window=[0, round(end - start, 6)],
    )
    if target:
        credit["selection_target"] = credit.pop("visual_target")
