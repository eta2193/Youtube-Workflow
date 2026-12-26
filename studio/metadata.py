from collections import Counter

from .assets import terms, thumbnails
from .common import save
from .render import stamp


def create(folder, config, research, scenes):
    topic = config["topic"].replace("<", "").replace(">", "").strip()
    titles = [
        topic[:100],
        ("A closer look at " + topic)[:100],
        (topic[:70] + " | " + scenes[0]["title"][:25]),
    ]
    chapters = []
    previous = None
    for scene in scenes:
        if scene["chapter"] != previous:
            chapters.append(f"{stamp(scene['start'])[:-4]} {scene['title']}")
            previous = scene["chapter"]
    sources = [f"{s['title']} — {s['url']} ({s['license']})" for s in research["sources"]]
    credits = sorted({s["credit"]["source"] + " — " + s["credit"]["license"] for s in scenes})
    text = (
        f"{topic}\n\n{scenes[0]['text']}\n\n"
        + "\n".join(chapters)
        + "\n\nSources and adaptations\n"
        + "\n".join(sources + credits)
    )
    if "CC BY-SA" in text:
        text += "\nAdapted under CC BY-SA 4.0 https://creativecommons.org/licenses/by-sa/4.0/"
    words = Counter(term for s in scenes for term in sorted(terms(s["text"])) if len(term) <= 24)
    data = {
        "titles": titles,
        "description": text,
        "chapters": chapters,
        "tags": [k for k, _ in words.most_common(12)],
    }
    save(folder / "metadata.json", data)
    thumbnails(folder, config, scenes)
    return data
