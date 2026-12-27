from collections import Counter

from . import trailers
from .assets import terms, thumbnails
from .common import save
from .render import stamp


def create(folder, config, research, scenes):
    topic = config["topic"].replace("<", "").replace(">", "").strip()
    titles = [
        topic[:100],
        ("Inside the story | " + topic)[:100],
        (topic[:70] + " | " + scenes[0]["title"][:25]),
    ]
    if config.get("preset") == "sleep":
        titles = [
            topic[:70] + suffix
            for suffix in (
                " | A Gentle Sleep Documentary",
                " | Quiet Bedtime Stories",
                " | Slowly Told for Sleep",
            )
        ]
    chapters = []
    previous = None
    for scene in scenes:
        if scene["chapter"] != previous:
            chapters.append(f"{stamp(scene['start'])[:-4]} {scene['title']}")
            previous = scene["chapter"]
    sources = [f"{s['title']} — {s['url']} ({s['license']})" for s in research["sources"]]
    credits = set()
    for scene in scenes:
        for shot in scene.get("shots", [scene]):
            meta = shot["credit"]
            if trailers.is_trailer(meta):
                credits.add(trailers.attribution(meta))
                if scene.get("dialogue"):
                    credits.add(f"Dialogue · {meta['source']} — {scene['dialogue']['license']}")
                continue
            if shot.get("clip_audio", "mute") != "mute":
                credits.add(f"Sound · {meta['source']} — {meta['audio']['license']}")
            for item in (shot, shot.get("beside")):
                if item:
                    photo = item["credit"]
                    fields = [
                        photo.get("author"),
                        photo["source"],
                        photo["license"],
                        photo.get("link"),
                    ]
                    credits.add(" — ".join(filter(None, fields)))
    if config.get("preset") == "sleep" and config["sleep_music"] == "ambient":
        credits.add("Music — Original ambient soundscape synthesized locally in Fieldnotes.")
    elif config.get("preset") == "sleep" and config.get("music_record"):
        credits.add("Music — " + config["music_record"]["credit"] + " (looped and mixed)")
    credits = sorted(credits)
    if any("shots" in scene for scene in scenes):
        credits.append("Visuals edited for timing, framing and transitions.")
    text = (
        f"{topic}\n\n{scenes[0]['text']}\n\n"
        + "\n".join(chapters)
        + "\n\nSources & Attribution\n"
        + "\n".join(sources + credits)
    )
    if "CC BY-SA" in text:
        text += "\nAdapted under CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/"
    stop = {
        "your",
        "they",
        "them",
        "where",
        "there",
        "when",
        "because",
        "about",
        "than",
        "other",
        "some",
        "only",
        "most",
        "more",
        "what",
        "could",
        "such",
        "each",
        "will",
        "were",
        "does",
        "that",
        "have",
        "with",
        "this",
        "just",
        "also",
        "their",
    }
    words = Counter(
        term for s in scenes for term in sorted(terms(s["text"]) - stop) if len(term) <= 24
    )
    words.update({term: len(scenes) for term in sorted(terms(topic) - stop) if len(term) <= 24})
    data = {
        "titles": titles,
        "description": text,
        "chapters": chapters,
        "tags": [k for k, _ in words.most_common(12)],
    }
    (folder / "description.txt").write_text(text, encoding="utf-8")
    save(folder / "metadata.json", data)
    thumbnails(folder, config, scenes)
    return data
