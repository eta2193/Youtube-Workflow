import re


def sentences(text):
    return [
        s.strip()
        for s in re.split(r'(?:(?<=[.!?])|(?<=[.!?]["”]))\s+', " ".join(text.split()))
        if s.strip()
    ]


def split(text, limit):
    group = []
    for sentence in sentences(text):
        if (
            re.search(r"\b(trailer|teaser)\b", sentence, re.IGNORECASE)
            and len(sentence.split()) <= limit
        ):
            if group:
                yield " ".join(group)
                group = []
            yield sentence
            continue
        words = sentence.split()
        while words:
            if len(group) + len(words) > limit and group:
                yield " ".join(group)
                group = []
            group.extend(words[:limit])
            words = words[limit:]
    if group:
        yield " ".join(group)


def storyboard(config, chapters):
    from . import sleep

    if sleep.enabled(config):
        return sleep.storyboard(config, chapters)
    scenes = []
    for i, chapter in enumerate(chapters):
        for passage in chapter["passages"]:
            for line in split(passage["text"], 38):
                scenes.append(
                    {
                        "chapter": i,
                        "title": chapter["title"],
                        "text": line,
                        "sources": passage["sources"],
                        "prompt": f"{config['style']}, {config['topic']}, {chapter['title']}. "
                        f"{line} Wide editorial photograph, cinematic light, no lettering.",
                        "transition": "fade" if not scenes or scenes[-1]["chapter"] != i else "cut",
                        "motion": "push" if len(scenes) % 2 == 0 else "pull",
                    }
                )
    if not scenes:
        raise ValueError("The script is empty")
    return scenes
