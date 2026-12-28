"""One-time prerequisites for the default workflow."""

from . import ollama
from .common import ROOT, defaults, doctor
from .voices import install
from .workflow import validate


def prepare():
    config = defaults()
    validate(config | {"topic": "Setup"})
    info = doctor()
    print(info, flush=True)
    for directory in ("library", "sources", "jobs"):
        (ROOT / directory).mkdir(exist_ok=True)
    install(config["voice"])
    if config["writer"] == "extract":
        return
    writer(config, info, print)


def writer(config, info, log, install=None):
    validate(config | {"topic": "Setup"})
    model = info["model"] if config["model"] == "auto" else config["model"]
    ollama.ensure(config["ollama"], model, log, install=install, setup=True)
