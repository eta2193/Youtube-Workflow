import re
import time

import requests

from .common import ROOT, read
from .storyboard import split


def wikipedia(config, log):
    session = requests.Session()
    session.headers["User-Agent"] = config["user_agent"]

    def query(**params):
        response = session.get(
            "https://en.wikipedia.org/w/api.php",
            timeout=40,
            params=dict(action="query", format="json", formatversion=2, **params),
        )
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise ValueError(data["error"]["info"])
        return data["query"]

    topic = config["topic"]
    if config["writer"] == "ollama" and len(topic.split()) > 5:
        from .script import ask

        topic = ask(
            config,
            f"Return a short English Wikipedia search query for: {topic}",
            {"query": {"type": "string"}},
            log=log,
        )["query"]
    hits = query(list="search", srsearch=topic, srlimit=10)["search"]
    total = 0
    for hit in hits:
        if total:
            time.sleep(1)
        log("Reading " + hit["title"])
        page = query(pageids=hit["pageid"], prop="extracts|info", explaintext=1)["pages"][0]
        text = re.split(
            r"(?im)^== (?:See also|References|Notes|External links) ==", page["extract"]
        )[0]
        text = re.sub(r"(?m)^=+ (.*?) =+$", r"# \1", text)
        url = f"https://en.wikipedia.org/w/index.php?oldid={page['lastrevid']}"
        yield page["title"], text, url, "Wikipedia contributors, CC BY-SA 4.0"
        total += len(text.split())
        if total >= max(1600, 2 * config["minutes"] * config["wpm"]):
            break


def local(source):
    path = (ROOT / source).resolve()
    paths = sorted(path.glob("*.txt")) if path.is_dir() else [path]
    for p in paths:
        if p.suffix.lower() != ".txt":
            raise ValueError("Use UTF-8 .txt sources")
        sidecar = p.with_suffix(".txt.json")
        credit = read(sidecar) if sidecar.exists() else {}
        yield (
            credit.get("title", p.stem),
            p.read_text(encoding="utf-8-sig"),
            credit.get("source", p.name),
            credit.get("license", "User-supplied, check rights"),
        )


def research(config, log):
    docs = local(config["source"]) if config.get("source") else wikipedia(config, log)
    sources, evidence = [], []
    seen = set()
    for title, text, url, license in docs:
        sources.append({"title": title, "url": url, "license": license})
        for part in re.split(r"(?m)(?=^# )", text):
            heading = title
            if part.startswith("# "):
                heading, _, part = part[2:].partition("\n")
            for chunk in split(part, 120):
                if chunk in seen or len(chunk.split()) < 3:
                    continue
                seen.add(chunk)
                evidence.append(
                    {
                        "id": len(evidence) + 1,
                        "source": len(sources),
                        "title": heading,
                        "text": chunk,
                    }
                )
    if (
        config.get("preset") != "sleep"
        and config.get("writer") == "ollama"
        and config.get("visual") in {"Library", "Sourced"}
    ):
        from .trailer_import import review_evidence

        for title, text, url, basis in review_evidence(config, log):
            sources.append({"title": title, "url": url, "license": basis})
            evidence.append(
                {"id": len(evidence) + 1, "source": len(sources), "title": title, "text": text}
            )
    if not evidence:
        raise ValueError("No usable material. Try a shorter topic or a local .txt source.")
    return {"sources": sources, "evidence": evidence}
