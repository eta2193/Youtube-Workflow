import argparse
import json

from .common import RESOLUTIONS, defaults, doctor
from .voices import VOICES
from .workflow import STAGES, create, job, run


def main():
    parser = argparse.ArgumentParser(description="Local Documentary Studio")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("doctor")
    commands.add_parser("setup")
    commands.add_parser("ui")
    commands.add_parser("demo")
    scout = commands.add_parser("scout", help="Discover existing visuals without writing or rendering")
    scout.add_argument("topic")
    scout.add_argument("--no-model", action="store_true")
    make = commands.add_parser("make")
    make.add_argument("topic")
    make.add_argument("--minutes", type=int)
    make.add_argument("--preset", choices=("standard", "sleep"))
    make.add_argument("--sleep-music", help="ambient, off or an approved filename in library/music")
    make.add_argument("--sleep-wpm", type=int)
    make.add_argument("--source", help="UTF-8 text file or directory")
    make.add_argument("--writer", choices=("ollama", "extract"))
    make.add_argument("--voice", choices=VOICES)
    make.add_argument("--style")
    make.add_argument("--visual", choices=("Sourced", "Library", "Editorial", "Print", "Diffusion"))
    make.add_argument("--resolution", choices=RESOLUTIONS)
    make.add_argument("--model")
    make.add_argument("--review", action="store_true")
    resume = commands.add_parser("resume")
    resume.add_argument("job")
    resume.add_argument("--from-stage", choices=STAGES)
    resume.add_argument("--approve", action="store_true")
    resume.add_argument("--approve-trailers", action="store_true")
    publish = commands.add_parser("upload")
    publish.add_argument("job")
    publish.add_argument("--visibility", choices=("private", "unlisted", "public"))
    publish.add_argument("--approve-public", action="store_true")
    args = parser.parse_args()
    if args.command in (None, "ui"):
        from .web import start

        start()
    elif args.command == "setup":
        from .setup import prepare

        prepare()
    elif args.command == "doctor":
        print(json.dumps(doctor(), indent=2))
    elif args.command == "scout":
        from .scout import preview

        config = defaults() | {"topic": args.topic, "visual": "Sourced"}
        if args.no_model:
            config["writer"] = "extract"
        folder = create(config)
        preview(folder)
        print(folder / "sources.html")
        print(folder / "scout.json")
    elif args.command == "resume":
        run(job(args.job), args.from_stage, args.approve, approve_trailers=args.approve_trailers)
    elif args.command == "upload":
        from .publishing import upload

        print(upload(job(args.job), args.visibility, args.approve_public))
    else:
        config = defaults()
        if args.command == "demo":
            config.update(
                preset="standard",
                topic="Why the Moon changes shape",
                writer="extract",
                minutes=2,
                source="examples/moon.txt",
                visual="Editorial",
                automation="Automatic",
                resolution="1280x720",
            )
        else:
            config.update(
                {k: v for k, v in vars(args).items() if v is not None and k not in ("command", "review")}
            )
            if args.review:
                config["automation"] = "Review script"
        folder = create(config)
        print(f"Job {folder.name}", flush=True)
        run(folder)


if __name__ == "__main__":
    main()
