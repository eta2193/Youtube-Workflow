"""Source leads and exact visual requirements. Public posts never become script evidence."""

import hashlib
import html
import re
import tomllib
from html.parser import HTMLParser
from urllib.parse import quote_plus

import requests

from .common import ROOT
from .trailer_import import public_page

IMAGE_HOSTS = {
    "pbs.twimg.com",
    "i.redd.it",
    "preview.redd.it",
    "external-preview.redd.it",
    "cdninstagram.com",
    "cdn.bsky.app",
    "www.hollywoodreporter.com",
    "cdn.mos.cms.futurecdn.net",
}
POST_HOSTS = {
    "twitter.com",
    "x.com",
    "www.twitter.com",
    "www.x.com",
    "instagram.com",
    "www.instagram.com",
    "www.reddit.com",
    "reddit.com",
}


def image_url(url):
    try:
        host = public_page(url).hostname
        return host in IMAGE_HOSTS or host.endswith(".cdninstagram.com")
    except ValueError:
        return False


def video_url(url):
    try:
        page = public_page(url)
        return (
            page.hostname in {"v.redd.it", "video.twimg.com"}
            or page.hostname.endswith(".cdninstagram.com")
        ) and page.path.lower().endswith((".mp4", ".webm", ".mov"))
    except ValueError:
        return False


def fetch(config, endpoint, limit=2_000_000, image=False, **params):
    """Only fixed public providers, without account tokens, redirects or login cookies."""
    url = endpoint
    host = public_page(url).hostname
    if image:
        if not image_url(url):
            raise ValueError("Unsupported photo host. Supply the image file instead.")
    elif host not in POST_HOSTS | {"publish.x.com", "public.api.bsky.app"}:
        raise ValueError("Unsupported post host.")
    with requests.get(
        url,
        params=params,
        timeout=(4, 9),
        stream=True,
        allow_redirects=False,
        headers={"User-Agent": config["user_agent"]},
    ) as r:
        if r.status_code != 200:
            raise ValueError(f"{host} returned HTTP {r.status_code}. Supply a direct link or file.")
        if image and not r.headers.get("Content-Type", "").startswith("image/"):
            raise ValueError("Expected a public image.")
        data = bytearray()
        for part in r.iter_content(65536):
            data.extend(part)
            if len(data) > limit:
                raise ValueError("Source exceeds size limit.")
        return bytes(data)


class Preview(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        key = a.get("property") or a.get("name")
        url = a.get("content")
        if (
            tag == "meta"
            and url
            and (
                (key in ("og:image", "twitter:image") and image_url(url))
                or (key in ("og:video", "og:video:url", "og:video:secure_url") and video_url(url))
            )
        ):
            self.links.append(url)


def reddit_media(post):
    if post.get("over_18") or post.get("removed_by_category"):
        return []
    media = post.get("secure_media") or post.get("media") or {}
    clip = (media.get("reddit_video") or {}).get("fallback_url")
    urls = [clip, post.get("url_overridden_by_dest") or post.get("url")]
    for item in post.get("gallery_data", {}).get("items", [])[:20]:
        meta = post.get("media_metadata", {}).get(item.get("media_id"), {})
        urls.append(meta.get("s", {}).get("u"))
    return [html.unescape(u) for u in urls if isinstance(u, str) and (image_url(u) or video_url(u))]


def resolve_post(config, source):
    """A metadata preview may be a poster or avatar. Show it for inspection only."""
    import json

    page = public_page(source)
    if image_url(source) or video_url(source):
        return [source], ""
    if page.hostname not in POST_HOSTS:
        raise ValueError("Paste a public X, Reddit or Instagram post link or supply a file.")
    clean = "https://" + page.hostname + page.path
    if page.hostname.endswith("reddit.com"):
        match = re.search(r"/comments/([a-zA-Z0-9]+)", page.path)
        if not match:
            raise ValueError("Use the full Reddit comments link.")
        data = json.loads(
            fetch(
                config,
                "https://www.reddit.com/comments/" + match[1] + ".json",
                limit=5_000_000,
                depth=0,
            )
        )
        post = data[0]["data"]["children"][0]["data"]
        return reddit_media(post), post.get("title", "")[:180]
    hint = ""
    if page.hostname.endswith(("x.com", "twitter.com")):
        match = re.fullmatch(r"/(\w+)/status/(\d+)/?", page.path)
        if not match:
            raise ValueError("Use a public status URL.")
        link = f"https://twitter.com/{match[1]}/status/{match[2]}"
        try:
            data = json.loads(fetch(config, "https://publish.x.com/oembed", url=link))
            hint = html.unescape(re.sub("<[^>]+>", "", data.get("html", "")))[:220]
        except (ValueError, requests.RequestException):
            pass
    elif not re.match(r"/(p|reel)/[\w-]+", page.path):
        raise ValueError("Use a public Instagram post or reel link.")
    preview = Preview()
    try:
        preview.feed(fetch(config, clean).decode("utf-8", errors="replace"))
    except (requests.RequestException, ValueError):
        if not hint:
            raise
    return list(dict.fromkeys(preview.links))[:20], hint


def rules():
    return tomllib.loads((ROOT / "visuals.toml").read_text(encoding="utf-8"))


def searches(query):
    q = quote_plus(query)
    return {
        "YouTube": "https://www.youtube.com/results?search_query=" + q,
        "X": "https://x.com/search?f=media&q=" + q,
        "Reddit": "https://www.reddit.com/search/?q=" + q,
        "Instagram": "https://www.google.com/search?q=site%3Ainstagram.com+" + q,
    }


def find_moments(works, plan):
    """Context carries one line forward. Never substitute a press event for a film scene."""
    names = {item["name"] for item in works}
    result = []
    for rule in rules().get("moment", []):
        if rule["work"] not in names:
            continue
        event = {k: rule[k] for k in ("id", "work", "query", "label")}
        event.update(scenes=[], searches=searches(rule["query"]))
        for i, line in enumerate(plan):
            text = line["text"]
            previous = plan[i - 1]["text"] if i else ""
            if (
                line.get("moment")
                or not re.search(rule["action"], text, re.IGNORECASE)
                or not re.search(rule["context"], previous + " " + text, re.IGNORECASE)
                or re.search(rule.get("exclude", "(?!)"), text, re.IGNORECASE)
            ):
                continue
            line.update(moment=event["id"], work=event["work"], choices=[])
            event["scenes"].append(i + 1)
        if event["scenes"] or not plan:
            result.append(event)
    return result


def social_search(config, event, provider):
    """Only receive public indexes. Do not follow arbitrary links returned by a post."""
    import json

    if provider == "Reddit":
        data = json.loads(
            fetch(config, "https://www.reddit.com/search.json", q=event["query"], limit=15)
        )
        for item in data["data"]["children"]:
            post = item["data"]
            if re.fullmatch(r"[a-z0-9]+", post["id"]):
                for url in reddit_media(post)[:1]:
                    yield {
                        "source": "https://www.reddit.com/comments/" + post["id"],
                        "image": url,
                        "label": post["title"][:140],
                        "author": post.get("author", ""),
                    }
    else:
        data = json.loads(
            fetch(
                config,
                "https://public.api.bsky.app/xrpc/app.bsky.feed.searchPosts",
                q=event["query"],
                limit=15,
                sort="top",
            )
        )
        for post in data["posts"]:
            author = post["author"]["handle"]
            key = post["uri"].rsplit("/", 1)[-1]
            for image in post.get("embed", {}).get("images", [])[:1]:
                yield {
                    "source": f"https://bsky.app/profile/{author}/post/{key}",
                    "image": image["fullsize"],
                    "label": post["record"]["text"][:140],
                    "author": author,
                }


def add_leads(config, works, plan, warnings):
    from . import trailers, watch
    from .scout import candidate

    index = rules()
    events = find_moments(works, plan)
    if config["visual"] == "Library":
        for event in events:
            event["searches"] = {}
        return events, []
    leads = []

    def add(work, record, event=None, social=False):
        image = record.get("image", "")
        if image and not (image_url(image) or video_url(image)):
            return
        public_page(record["source"])
        label = record.get("label") or event["label"]
        c = candidate(
            {"name": work},
            record["source"],
            image,
            label,
            "footage" if image and video_url(image) else "photo" if image else "post",
            author=record.get("author", ""),
        )
        c["id"] = hashlib.sha256((work + (image or c["source"])).encode()).hexdigest()[:16]
        c.update(moment=event["id"] if event else "", social=social, reference=True)
        leads.append(c)

    for work in works:
        for ref in index.get("reference", []):
            if ref["work"] == work["name"]:
                add(work["name"], ref)
    # Search for works without an event profile too. Only share a work title or
    # a configured query, never send narration or user media to a provider.
    for work in works:
        if work["kind"] in ("series", "film", "comic") and not any(
            e["work"] == work["name"] for e in events
        ):
            query = work["name"]
            events.append(
                {
                    "id": "",
                    "work": query,
                    "label": query,
                    "query": query,
                    "scenes": [],
                    "searches": searches(query),
                }
            )
    for event_number, event in enumerate(events):
        rule = next((r for r in index.get("moment", []) if r["id"] == event["id"]), {})
        for record in rule.get("lead", []):
            add(event["work"], record, event, not record.get("image"))
        if config.get("social_search", True) and event_number < 3:
            for provider in ("Reddit", "Bluesky"):
                try:
                    for record in social_search(config, event, provider):
                        add(event["work"], record, event, True)
                except (
                    requests.RequestException,
                    ValueError,
                    TypeError,
                    AttributeError,
                    KeyError,
                    IndexError,
                ):
                    warnings.append(
                        f"{provider} search unavailable for {event['label']}. Use a post link or file."
                    )
    if config.get("video_search", False):
        comics = {w["name"] for w in works if w["kind"] == "comic"}
        queries = [
            (e["work"], e["query"] + (" comic" if e["work"] in comics else ""), e)
            for e in events[:3]
        ]
        queries.extend(
            (w["name"], w["name"] + " official trailer", None) for w in works if w["kind"] == "film"
        )
        # Keep a slot for non-trailer clips even when the work has its own event searches.
        for item in works:
            name = item["name"]
            if item["kind"] in ("film", "series") and not any(q == name for _, q, _ in queries):
                queries.append((name, name, {"id": ""}))
        for work, event, record in watch.discover(queries, warnings):
            trailer = bool(trailers.TRAILER.search(record["label"]))
            if not event and not trailer:
                continue
            add(work, record, event, social=True)
            leads[-1]["kind"] = "trailer_candidate" if trailer else "watch"
            if record.get("archive"):
                leads[-1]["archive"] = record["archive"]
            if trailer:
                leads[-1]["moment"] = ""
    by_id = {}
    for lead in leads:
        # A broader work search must not erase an earlier event match.
        kept = by_id.setdefault(lead["id"], lead)
        if lead.get("archive"):
            kept["archive"] = lead["archive"]
        if lead.get("moment") and not kept.get("moment"):
            kept["moment"] = lead["moment"]
    unique = list(by_id.values())
    for p in plan:
        if p.get("moment"):
            p["choices"] = [c["id"] for c in unique if c["moment"] == p["moment"]]
    return events, unique


def ingest(config, meta, stream=None, url="", library=None):
    """Store a reviewed photo or clip. Keep public provenance, never transient CDN queries."""
    import io
    import tempfile
    from pathlib import Path

    from filelock import FileLock
    from PIL import Image

    from . import assets, broll, trailer_import, trailers
    from .common import save

    if stream and url:
        raise ValueError("Choose either a file or direct media URL.")
    if not stream and not url and meta.get("kind") != "footage":
        raise ValueError("Supply an image file or direct photo URL.")
    if meta.get("approved") is not True or not broll.cleared(meta):
        raise ValueError("Confirm the depicted moment and usage basis.")
    for name in ("work", "source", "license", "label"):
        if not meta.get(name, "").strip() or len(meta[name]) > 500 or "\n" in meta[name]:
            raise ValueError("Missing or invalid " + name)
    source = public_page(meta["source"])
    if (not stream and not url) or source.hostname in (
        "www.youtube.com",
        "youtube.com",
        "m.youtube.com",
        "youtu.be",
    ):
        from .watch import canonical

        meta = meta | {"source": canonical(meta["source"])}
    elif source.hostname in POST_HOSTS:
        meta = meta | {"source": "https://" + source.hostname + source.path}
    elif source.query or source.fragment:
        raise ValueError("Use a public source permalink without tracking or access parameters.")
    credit = {
        k: meta[k]
        for k in ("work", "source", "license", "author", "candidate", "origin")
        if meta.get(k)
    }
    credit.update(approved=True, tags=[meta["label"]], kind=meta["kind"])
    if meta.get("moment"):
        if not any(
            r["id"] == meta["moment"] and r["work"] == meta["work"]
            for r in rules().get("moment", [])
        ):
            raise ValueError("Moment and work must match.")
        credit["moment"] = meta["moment"]
    if meta.get("cue"):
        credit["cue"] = meta["cue"].strip()[:200]
    if meta.get("characters"):
        credit["characters"] = meta["characters"]
    if meta.get("unverified"):
        credit["unverified"] = True
    if trailers.is_trailer(credit) or trailers.TRAILER.search(source.path.replace("_", " ")):
        raise ValueError("Use the official trailer importer for trailer material.")
    if meta["kind"] == "footage":
        if url and meta.get("music_free") is not True:
            raise ValueError("Remote video requires a confirmed music-free source.")
        if meta.get("window"):
            start, end = meta["window"]
            if not (0 <= start < end <= 900 and 0.75 <= end - start <= 5):
                raise ValueError("Select a source interval between 0.75 and 5 seconds.")
            credit["window"] = [start, end]
        elif credit.get("moment") or credit.get("cue"):
            if not config.get("vision", True):
                raise ValueError("Set a source interval or enable vision to select an excerpt.")
            credit["visual_target"] = meta["label"]
            # A file-wide cast list cannot label every automatic window.
            credit.pop("characters", None)
        speech = meta.get("speech_only") is True
        if speech:
            if (
                not (stream or url)
                or not credit.get("cue")
                or not credit.get("window")
                or meta.get("music_free") is not True
                or credit.get("unverified")
            ):
                raise ValueError(
                    "Speech needs a verified music-free file or direct link, cue and exact interval."
                )
            credit["audio"] = {
                "kind": "speech",
                "approved": True,
                "speech_only": True,
                "license": credit["license"],
                "music_free": True,
            }
        return trailer_import.store_video(
            credit, stream, url, dialogue=speech, music_free=meta.get("music_free"),
            archive_threshold=config.get("clip_min", 0.17) if config.get("vision", True) else None,
        )
    if meta["kind"] != "photo":
        raise ValueError("Select photo or video.")
    for name, effect in (("focus", "zoom"), ("circle", "circle")):
        if meta.get(name):
            x, y, value = meta[name]
            if not (
                0 <= x <= 1
                and 0 <= y <= 1
                and (1 <= value <= 3 if name == "focus" else 0.02 <= value <= 0.45)
            ):
                raise ValueError("Invalid " + effect + " coordinates.")
            credit[name] = [x, y, value]
    credit["push"] = bool(meta.get("push") and not credit.get("circle"))
    credit.setdefault("focus", [0.5, 0.5, 1])
    limit = 20_000_000
    data = stream.read(limit + 1) if stream else fetch(config, url, limit=limit, image=True)
    if len(data) > limit:
        raise ValueError("Image exceeds 20 MB.")
    with Image.open(io.BytesIO(data), formats=["JPEG", "WEBP", "PNG"]) as photo:
        if photo.width * photo.height > 40_000_000 or getattr(photo, "is_animated", False):
            raise ValueError("Use a still photograph up to 40 megapixels.")
        suffix = {"JPEG": ".jpg", "WEBP": ".webp", "PNG": ".png"}[photo.format]
        photo.load()
    dest = (library or assets.LIBRARY) / "references"
    dest.mkdir(exist_ok=True, parents=True)
    path = dest / (hashlib.sha256(data).hexdigest() + suffix)
    with FileLock(str(path) + ".lock"), tempfile.TemporaryDirectory(dir=dest.parent.parent) as tmp:
        if path.exists():
            raise ValueError("Image already imported. Check its existing sidecar.")
        raw = Path(tmp) / "photo"
        raw.write_bytes(data)
        save(path.with_suffix(suffix + ".json"), credit)
        raw.replace(path)
    return path
