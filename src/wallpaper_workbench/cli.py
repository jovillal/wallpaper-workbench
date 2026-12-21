"""Command-line interface. Source mutation always requires --apply."""

import argparse
import json
from pathlib import Path
import sys

from .collage.workflow import collage
from .finalize.workflow import finalize
from .selection.workflow import select
from .shared.config import load_settings


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Select images and build reviewable desktop wallpapers.")
    commands = root.add_subparsers(dest="command", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="Dotenv file (default: .env in the working directory)")
    common.add_argument("--source", help="Image directory; overrides local configuration")
    common.add_argument("--recursive", action=argparse.BooleanOptionalAction, default=None,
                        help="Include subfolders (default: false)")
    generate = argparse.ArgumentParser(add_help=False, parents=[common])
    generate.add_argument("--width", type=int, help="Target width (default: 1920)")
    generate.add_argument("--height", type=int, help="Target height (default: 1080)")
    generate.add_argument("--max-crop", type=float, help="Maximum discarded area fraction (default: 0.10)")
    generate.add_argument("--allow-upscale", action="store_true", help="Allow enlargement of small sources")
    generate.add_argument("--output-dir", type=Path, default=Path("data/runs"), help="Run/report directory")
    selection = commands.add_parser("select", parents=[generate], help="Report suitable originals; optionally move them")
    selection.add_argument("--destination", type=Path, default=Path("data/wallpapers"))
    selection.add_argument("--apply", action="store_true", help="Move selected originals (default: report only)")
    commands.add_parser("collage", parents=[generate], help="Generate wallpapers and reports; preserve originals")
    finish = commands.add_parser("finalize", parents=[common], help="Move approved collages and archive their sources")
    finish.add_argument("manifest", type=Path)
    finish.add_argument("--candidate", nargs="+", required=True, help="Approved IDs from the HTML report")
    finish.add_argument("--destination", type=Path, default=Path("data/wallpapers"))
    finish.add_argument("--archive", type=Path, default=Path("data/archive"))
    finish.add_argument("--delete-sources", action="store_true", help="Permanently delete sources instead of archiving")
    finish.add_argument("--apply", action="store_true", help="Apply the plan (default: dry run)")
    return root


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    try:
        settings = load_settings(args)
        if args.command == "select":
            run = select(settings, args.output_dir, args.destination, args.apply)
        elif args.command == "collage":
            run = collage(settings, args.output_dir)
        else:
            plan = finalize(settings, args.manifest, args.candidate, args.destination, args.archive,
                            apply=args.apply, delete_sources=args.delete_sources)
            print(json.dumps({"applied": args.apply, "plan": plan}, indent=2))
            return 0
        print(f"Manifest: {run / 'manifest.json'}")
        print(f"Report:   {run / 'report.html'}")
        manifest = json.loads((run / "manifest.json").read_text())
        print(f"Candidates: {len(manifest['candidates'])}; skipped: {len(manifest['skipped'])}; errors: {len(manifest['errors'])}")
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
