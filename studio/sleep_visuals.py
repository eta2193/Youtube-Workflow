"""Hold one graded still across narration takes. Dissolve inside the new shot."""

from PIL import Image, ImageOps

from .common import ROOT


def timeline(shots, config):
    prior = None
    result = []
    for shot in shots:
        info = {k: shot.get(k) for k in ("asset", "focus")}
        if not info["focus"]:
            info["focus"] = shot.get("credit", {}).get("focus")
        n = min(round(config["sleep_dissolve"] * config["fps"]), max(1, shot["frames"] // 2))
        result.append(shot | {"sleep_transition": n, "prior": prior})
        prior = info
    return result


def key(shot):
    prior = shot["prior"]
    stamp = None
    if prior:
        stat = (ROOT / prior["asset"]).stat()
        stamp = stat.st_size, stat.st_mtime_ns
    return "sleep-v1", shot["sleep_transition"], prior, stamp


def grade(path):
    # Measure a small proxy once. Bound the correction to retain dark and light detail.
    with Image.open(path) as image:
        image.thumbnail((144, 144))
        mean = ImageOps.grayscale(image.convert("RGB")).resize((1, 1)).getpixel((0, 0)) / 255
    correction = min(0.04, max(-0.29, 0.32 - (mean - 0.5) * 0.80 - 0.5))
    return f"eq=brightness={correction:.4f}:contrast=0.8:saturation=0.78"


def filters(shot, w, h, fps):
    from .render import photo_filter

    n = shot["sleep_transition"]
    prior = shot["prior"]
    inputs = []
    layers = []
    for i, item in enumerate([shot, prior] if prior else [shot]):
        path = ROOT / item["asset"]
        inputs.extend(["-framerate", str(fps), "-i", str(path)])
        layers.append(
            f"[{i}:v]{photo_filter(item, w, h)},{grade(path)},"
            f"loop=loop=-1:size=1:start=0,settb=1/{fps},setpts=N"
        )
    if prior:
        # Only the short overlap needs alpha blending. The hold stays a single cached frame.
        graph = (
            f"{layers[0]}[base];{layers[1]},trim=end_frame={n},format=yuva420p,"
            f"fade=t=out:s=0:n={n}:alpha=1[old];[base][old]overlay=eof_action=pass[v]"
        )
    else:
        graph = f"{layers[0]},fade=t=in:s=0:n={n}[v]"
    return inputs, ["-filter_complex_threads", "2", "-filter_complex", graph, "-map", "[v]"]
