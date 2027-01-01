"""Command-line interface. Source mutation always requires --apply."""

import argparse
import json
from pathlib import Path
import sys

from .collage.workflow import collage, DEFAULT_MAX_CANDIDATES, DEFAULT_MAX_IMAGES, DEFAULT_MAX_SEARCH_STEPS
from .finalize.workflow import finalize
from .selection.workflow import select
from .shared.config import load_settings
from .shared.reports import search_summary


def positive_integer(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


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
    collages = commands.add_parser("collage", parents=[generate], help="Generate wallpapers and reports; preserve originals")
    collages.add_argument("--max-candidates", type=positive_integer, default=DEFAULT_MAX_CANDIDATES,
                          help=f"Maximum wallpapers to generate (default: {DEFAULT_MAX_CANDIDATES})")
    collages.add_argument("--max-images", type=positive_integer, default=DEFAULT_MAX_IMAGES,
                          help=f"Maximum source images to examine, including unsuitable/unreadable files (default: {DEFAULT_MAX_IMAGES})")
    collages.add_argument("--shuffle", action="store_true", help="Shuffle the full filename pool before sampling and grouping")
    collages.add_argument("--seed", type=int, help="Reproducible shuffle seed; implies --shuffle")
    collages.add_argument("--max-search-steps", type=positive_integer, default=DEFAULT_MAX_SEARCH_STEPS,
                          help=f"Maximum geometry-search work steps per run (default: {DEFAULT_MAX_SEARCH_STEPS})")
    finish = commands.add_parser("finalize", parents=[common], help="Move approved collages and archive their sources")
    finish.add_argument("manifest", type=Path)
    approval = finish.add_mutually_exclusive_group(required=True)
    approval.add_argument("--candidate", nargs="+", help="Approved IDs from the HTML report")
    approval.add_argument("--all", "-all", dest="all_candidates", action="store_true",
                          help="Approve every candidate in this manifest")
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
            run = collage(settings, args.output_dir, max_candidates=args.max_candidates, max_images=args.max_images,
                          shuffle=args.shuffle, seed=args.seed, max_search_steps=args.max_search_steps)
        else:
            plan = finalize(settings, args.manifest, args.candidate, args.destination, args.archive,
                            apply=args.apply, delete_sources=args.delete_sources, all_candidates=args.all_candidates)
            print(json.dumps({"applied": args.apply, "plan": plan}, indent=2))
            return 0
        print(f"Manifest: {run / 'manifest.json'}")
        print(f"Report:   {run / 'report.html'}")
        manifest = json.loads((run / "manifest.json").read_text())
        print(f"Candidates: {len(manifest['candidates'])}; skipped: {len(manifest['skipped'])}; errors: {len(manifest['errors'])}")
        if "limits" in manifest:
            print(f"Batch limits: {manifest['limits']['max_candidates']} wallpapers, "
                  f"{manifest['limits']['max_images']} source images. This run may cover only part of the collection.")
        if manifest.get("ordering", {}).get("shuffle"):
            print(f"Shuffle seed: {manifest['ordering']['seed']}")
        if "search" in manifest:
            print(search_summary(manifest["search"]))
        return 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
