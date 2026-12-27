"""Original, locally synthesized, cyclic stereo pad for sleep documentaries."""

import re
import subprocess
import wave

import numpy as np

RATE = 24000
PERIOD = 120


def block(second):
    # Each oscillator and envelope completes an integer number of cycles per loop.
    # Slightly offset partials move independently in the stereo field.
    t = (second + np.arange(RATE) / RATE) * (2 * np.pi / PERIOD)
    stereo = np.zeros((RATE, 2))
    for i, (hz, amplitude) in enumerate(
        (
            (108, 0.19),
            (162, 0.14),
            (216, 0.17),
            (270, 0.072),
            (324, 0.055),
            (405, 0.028),
            (432, 0.040),
            (486, 0.018),
            (648, 0.008),
        )
    ):
        envelope = amplitude * (0.72 + 0.28 * np.cos((2 + i % 5) * t + i * 2.4))
        phase = hz * PERIOD * t + i * 1.7 + 0.32 * np.sin((7 + i) * t)
        common = np.sin(phase)
        for channel, sign in enumerate((-1, 1)):
            stereo[:, channel] += envelope * (
                0.75 * common + 0.25 * np.sin(phase + sign * (4 + i) * t)
            )
    return (stereo * 32767).astype("<i2")


def generate(folder):
    path = folder / "ambient-v1.wav"
    tmp = path.with_suffix(".tmp")
    with wave.open(str(tmp), "wb") as out:
        out.setparams((2, 2, RATE, 0, "NONE", ""))
        for second in range(PERIOD):
            out.writeframesraw(block(second).tobytes())
    tmp.replace(path)
    return path


def level(path):
    measured = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-nostats",
            "-i",
            str(path),
            "-af",
            "ebur128=framelog=verbose",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        errors="replace",
        check=True,
    )
    matches = re.findall(r"I:\s+(-?[\d.]+) LUFS", measured.stderr)
    if not matches:
        raise ValueError("Could not measure background music")
    return float(matches[-1])


def mix(folder, config, speech, duration, log):
    from . import music_library

    path = (
        generate(folder)
        if config["sleep_music"] == "ambient"
        else music_library.loop(folder, config)
    )
    gain = -18 - config["sleep_music_gap"] - level(path)
    fade = min(24, duration / 4)
    log(f"Mixing continuous stereo ambience · target {config['sleep_music_gap']} LU below speech")
    inputs = ["-stream_loop", "-1", "-i", str(path)]
    graph = (
        f"[1:a]{speech},pan=stereo|c0=c0|c1=c0[voice];"
        f"[2:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={duration},volume={gain}dB,"
        f"afade=t=in:d={min(6, fade)},afade=t=out:st={duration - fade}:d={fade}[bed];"
        f"[voice][bed]amix=inputs=2:duration=first:normalize=0,"
        f"alimiter=limit=0.84:level=false:latency=true,atrim=duration={duration}[mixed]"
    )
    return inputs, ["-filter_complex", graph], "[mixed]"
