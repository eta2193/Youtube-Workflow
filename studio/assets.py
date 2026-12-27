import base64
import hashlib
import io
import random
import re
import textwrap
from collections import Counter

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .common import ROOT, read, save

LIBRARY = ROOT / "library"
VIDEOS = {".mp4", ".mov", ".webm", ".mkv"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}


def font(size, bold=False):
    names = ("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def terms(text):
    ignore = {
            "this",
            "that",
            "those",
            "their",
            "there",
            "could",
            "would",
            "should",
            "these",
            "from",
            "part",
            "into",
            "with",
            "which",
            "have",
            "about",
            "when",
            "them",
            "they",
            "what",
            "then",
        }
    return set(re.findall(r"[a-z]{4,}", text.lower())) - ignore


def draw_landscape(image, draw, cx, cy, ink, rng):
    """Build a layered paper-cut illustration inside an offset circular window."""
    colors = rng.choice(
        [
            ("#ffd292", "#d56642", "#7a3534", "#272e42"),
            ("#f6d69d", "#63aca2", "#286065", "#113539"),
            ("#ebcaba", "#aa7990", "#574061", "#2b2047"),
        ]
    )
    radius = 236
    sky = Image.new("RGB", (radius * 2, radius * 2), colors[0])
    art = ImageDraw.Draw(sky)
    sun = rng.randint(110, 335)
    art.ellipse((sun - 57, 56, sun + 57, 170), fill="#fff6da")
    for layer, color in enumerate(colors[1:]):
        profile = [(x, rng.randint(110, 220) + layer * 83) for x in range(-40, 560, 60)]
        art.polygon([(0, 472), *profile, (500, 472)], fill=color)
    mask = Image.new("L", sky.size, 0)
    ImageDraw.Draw(mask).ellipse((0, 0, 471, 471), fill=255)
    image.paste(sky, (cx - radius, cy - radius), mask)
    for r in range(254, 340, 13):
        draw.arc((cx - r, cy - r, cx + r, cy + r), 240, 460, ink, width=1)


def draw_space(image, draw, seed, index, cx, cy, ink, accent, rng):
    for _ in range(470):
        x, y = rng.randrange(1280), rng.randrange(720)
        r = rng.choice((0.5, 0.7, 1, 1.5))
        if x > 700 or y < 110 or y > 620:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=rng.choice((accent, ink)))
    for r in (282, 305, 392):
        draw.arc((cx - r, cy - r, cx + r, cy + r), 218, 480, accent, width=1)
    radius = rng.randrange(172, 254)
    y, x = np.mgrid[-radius:radius, -radius:radius] / radius
    z = np.sqrt(np.clip(1 - x * x - y * y, 0, 1))
    phase = (index * 0.81 + 0.45) % 6.28
    light = np.clip(x * np.sin(phase) + z * np.cos(phase), 0, 1)
    noise = np.random.default_rng(seed).normal(0, 8, z.shape)
    rgb = np.array(rng.choice([(201, 228, 222), (245, 200, 151), (176, 203, 245)]))
    planet = light[..., None] ** 0.56 * rgb * 0.83 + noise[..., None] + (31, 48, 66)
    disc = Image.fromarray(np.clip(planet, 0, 255).astype("uint8"))
    image.paste(disc, (cx - radius, cy - radius), Image.fromarray((z > 0).astype("uint8") * 255))


def artwork(config, scene, index, thumbnail=False):
    seed = int(hashlib.sha256(scene["text"].encode()).hexdigest()[:10], 16) + index
    rng = random.Random(seed)
    paper = config["visual"] == "Print"
    ink, accent, base = ("#172d39", "#9e3c21", "#f6ebd2") if paper else ("#f5f6ef", "#8de8df", "#081829")
    image = Image.new("RGB", (1280, 720), base)
    draw = ImageDraw.Draw(image)
    cx, cy = rng.randrange(905, 999), rng.randrange(304, 415)
    topic = terms(config["topic"] + " " + scene["title"])
    space = {
        "astronomy",
        "star",
        "stars",
        "moon",
        "planet",
        "planets",
        "universe",
        "eclipse",
        "earth",
        "lunar",
        "space",
        "cosmos",
        "galaxy",
        "solar",
    }
    if topic & space:
        draw_space(image, draw, seed, index, cx, cy, ink, accent, rng)
    else:
        draw_landscape(image, draw, cx, cy, ink, rng)
    draw.line((85, 144, 165, 144), fill=accent, width=5)
    label = scene["title"] if thumbnail else config["topic"]
    draw.text((85, 168), textwrap.shorten(label.upper(), 40, placeholder="…"), accent, font(23, True))
    heading = config["topic"] if thumbnail else scene["title"]
    lines = textwrap.wrap(heading, 17, max_lines=3, placeholder="…")
    size = min(66, int(588 * 60 / max(font(60, True).getlength(line) for line in lines)))
    draw.multiline_text((80, 225), "\n".join(lines), ink, font(size, True), spacing=10)
    if not thumbnail:
        caption = textwrap.wrap(scene["text"], 47, max_lines=3, placeholder="…")
        draw.multiline_text((85, 487), "\n".join(caption), ink, font(23), spacing=7)
    return image


def inventory():
    result = []
    LIBRARY.mkdir(exist_ok=True)
    for path in sorted(LIBRARY.rglob("*")):
        if path.suffix.lower() not in VIDEOS | IMAGES:
            continue
        if not path.resolve().is_relative_to(LIBRARY.resolve()):
            continue
        sidecar = path.with_suffix(path.suffix + ".json")
        if not sidecar.exists():
            sidecar = path.parent / "collection.json"
        if not sidecar.exists():
            continue
        meta = read(sidecar)
        if path.suffix.lower() in VIDEOS:
            from .trailers import TRAILER

            if TRAILER.search(path.stem.replace("_"," ")):
                meta["kind"]="trailer"
        if sidecar.name == "collection.json":
            # A work-level cast list is not evidence about individual frames.
            meta.pop("characters",None)
            meta.pop("character_windows",None)
            meta.pop("audio", None)
        if not isinstance(meta.get("tags"), list) or not all(
            meta.get(k) for k in ("source", "license", "tags")
        ):
            raise ValueError(f"Incomplete asset credits: {sidecar}")
        result.append((path, meta))
    return result


def diffuse(config, scene):
    url = config["diffusion"] + "/sdapi/v1"
    options = requests.get(url + "/options", timeout=15)
    options.raise_for_status()
    model = options.json()["sd_model_checkpoint"]
    prompt = scene["prompt"]
    key = hashlib.sha256((model + prompt).encode()).hexdigest()
    path = LIBRARY / (key + ".png")
    sidecar = path.with_suffix(".png.json")
    if not sidecar.exists():
        r = requests.post(
            url + "/txt2img",
            timeout=900,
            json={"prompt": prompt, "width": 768, "height": 432, "steps": 20, "batch_size": 1},
        )
        r.raise_for_status()
        image = Image.open(io.BytesIO(base64.b64decode(r.json()["images"][0])))
        image.save(path)
        save(
            sidecar,
            {
                "source": "Local Stable Diffusion: " + model,
                "prompt": prompt,
                "license": "Check checkpoint license",
                "tags": sorted(terms(prompt)),
            },
        )
    return path, read(sidecar)


def assets(folder, config, scenes, log):
    from . import broll

    if config["visual"] in broll.MODES:
        return broll.source(folder, config, scenes, log)
    from .trailers import is_trailer
    catalog = inventory()
    used = Counter()
    previous = None
    for i, scene in enumerate(scenes):
        query = terms(scene["text"] + " " + scene["title"] + " " + config["topic"])
        choices = []
        for path, meta in catalog:
            if meta.get("approved") is False or is_trailer(meta):
                continue
            score = len(query & terms(" ".join(meta["tags"])))
            if score and path != previous and used[path] < 2:
                choices.append((score / (1 + used[path]), path, meta))
        if choices:
            _, path, meta = max(choices)
            used[path] += 1
        elif config["visual"] == "Diffusion":
            log(f"Generating image {i + 1}/{len(scenes)}")
            path, meta = diffuse(config, scene)
        else:
            dest = folder / "art"
            dest.mkdir(exist_ok=True)
            path = dest / f"{i:04}.jpg"
            artwork(config, scene, i).save(path, quality=93)
            meta = {"source": "Generated locally with Pillow", "license": "Original graphic"}
        previous = path
        scene.update(asset=path.relative_to(ROOT).as_posix(), credit=meta)
    return scenes


def thumbnails(folder, config, scenes):
    for i in range(2):
        scene = scenes[i * len(scenes) // 2]
        path = ROOT / scene["asset"]
        if i and path.suffix.lower() in IMAGES and "library" in path.parts:
            with Image.open(path) as original:
                image = ImageOps.fit(original.convert("RGB"), (1280, 720))
            draw = ImageDraw.Draw(image, "RGBA")
            draw.rectangle((0, 400, 1280, 720), fill=(0, 0, 0, 190))
            draw.multiline_text(
                (60, 430),
                "\n".join(textwrap.wrap(config["topic"], 25, max_lines=3, placeholder="…")),
                "white",
                font(64, True),
            )
        else:
            image = artwork(config, scene, i + 1, thumbnail=True)
        image.save(folder / f"thumbnail-{i + 1}.jpg", quality=92)
