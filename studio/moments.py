"""Find shot boundaries and local subtitle cues in cleared video."""

import hashlib
import itertools
import math
import re

from .common import ROOT, command, read, save

RATE = 2
CUE = re.compile(r"(?m)^(\d\d:\d\d:\d\d,\d{3}) --> (\d\d:\d\d:\d\d,\d{3}).*$")


def cuts(path):
    stat = path.stat()
    key = hashlib.sha256(f"cuts1/{path}/{stat.st_size}/{stat.st_mtime_ns}".encode()).hexdigest()
    cache = ROOT / ".cache" / "cuts" / (key + ".json")
    if cache.is_file():
        return read(cache)
    result = command(
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-threads",
        "2",
        "-i",
        str(path),
        "-an",
        "-vf",
        "setpts=PTS-STARTPTS,scale=160:90,select='gt(scene,0.27)',metadata=print:key=lavfi.scene_score:file=-",
        "-f",
        "null",
        "-",
    )
    times = [float(t) for t in re.findall(r"pts_time:(\S+)", result)]
    cache.parent.mkdir(exist_ok=True, parents=True)
    save(cache, times)
    return times


def seconds(stamp):
    h, m, s = stamp.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def subtitles(path):
    source = path.with_suffix(".srt")
    if not source.is_file() or source.resolve().parent != path.resolve().parent:
        return []
    cues = []
    for block in re.split(r"\n\s*\n", source.read_text(encoding="utf-8-sig")):
        match = CUE.search(block)
        if match:
            start, end = map(seconds, match.groups())
            if start < end:
                cues.append((start, end, re.sub(r"<[^>]+>", "", block[match.end() :]).strip()))
    return sorted(cues)


def windows(path, duration, fps, meta):
    """Offer cuts and sliding alternatives within a single continuous shot."""
    cues = subtitles(path)
    edges = sorted({0, duration, *(t for t in cuts(path) if 0 < t < duration)})
    labels = meta.get("character_windows", {})
    window = meta.get("window")
    if window:
        start, end = window
        if not (0 <= start < end <= duration and end - start <= 5):
            raise ValueError("Invalid source interval")
        for k, (a, b) in enumerate(itertools.pairwise(edges)):
            if a <= start < b:
                limit = math.floor((min(b, end) - start) * fps + 1e-6)
                if limit >= math.ceil(0.75 * fps):
                    yield {
                        "offset": start,
                        "limit": limit,
                        "cut": k,
                        "cut_end": min(b, end),
                        "cue": " ".join(
                            t for x, y, t in cues if abs(x - start) <= 0.001 and y <= min(b, end)
                        ),
                        "anchor": 5 * int(start // 5),
                    }
                break
        return
    for k, (a, b) in enumerate(itertools.pairwise(edges)):
        relevant = [c for c in cues if c[0] < b and c[1] > a]
        # Preserve explicitly annotated five-second boundaries inside uncut footage.
        starts = {a, *(c[0] for c in relevant if a <= c[0] < b)}
        starts.update(range(math.ceil(a), math.ceil(b - 1)))
        for start in sorted(starts):
            start = math.ceil(start * 1000) / 1000
            anchor = 5 * int(start // 5)
            end = min(b, start + 5)
            if str(anchor) in labels:
                end = min(end, anchor + 5)
            limit = math.floor((end - start) * fps + 1e-6)
            if limit < max(1, math.ceil(fps * 0.75)):
                continue
            yield {
                "offset": int(start) if start.is_integer() else start,
                "limit": limit,
                "cut": k,
                "cut_end": b,
                "cue": " ".join(t for x, y, t in relevant if x <= start + 0.1 and y > start),
                "anchor": anchor,
            }


def overlaps(intervals, start, end):
    return any(start < right - 1e-6 and end > left + 1e-6 for left, right in intervals)
