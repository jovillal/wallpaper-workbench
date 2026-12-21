# Wallpaper Workbench

Local utilities for turning an image collection into desktop wallpapers.

**Status:** project skeleton and design only. Image utilities are not implemented yet.

## Planned workflow

1. **Select:** identify sufficiently large landscape images close to a target aspect ratio, preview the proposed moves, then move selected images to a wallpaper folder.
2. **Collage:** combine portrait images side by side, preserving proportions. Produce candidate wallpapers and a JSON manifest plus an HTML report showing the output alongside its named source images.
3. **Finalize:** consume the reviewed manifest, verify the outputs and sources, move approved wallpapers to their destination, and archive their source images. Permanent deletion will be an explicit option.

The default target is 16:9. Size thresholds, ratio tolerance, output resolution, crop policy, and source reuse are still design choices; see [the design notes](docs/design.md).

## Project layout

```text
src/wallpaper_workbench/
    __init__.py
    selection/          # Wallpaper eligibility and selection
    collage/            # Grouping, layout, and image generation
    finalize/           # Verified output moves and source cleanup
    shared/             # Image metadata, file operations, and manifests
docs/design.md          # Proposed behavior and open decisions
tests/                  # Future behavior and integration tests
data/                   # Optional local working files; ignored by Git
pyproject.toml          # Python package configuration
```

Original collections can remain anywhere on disk; `data/` is optional. Keep personal images and generated reports outside version control.

## Local configuration

Copy [.env.example](.env.example) to `.env` and set your source directory there. `.env` stays out of Git; the example contains no personal paths or secrets. Subfolder scanning defaults to off.

The planned configuration order is command-line options, environment variables, local `.env`, then application defaults. This keeps your usual folder convenient while allowing a different folder for any run. See [configuration details](docs/configuration.md). Runtime configuration loading will arrive with the first image command.

## Development

Requires Python 3.11 or newer.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
```

There are no runnable commands or image-processing dependencies yet. Pillow is the proposed image library; dependencies and command entry points will be added with the implementation.

## Implementation order

1. Agree on selection thresholds and build a read-only inventory/dry run.
2. Implement selection and collision-safe moves.
3. Implement collage grouping, rendering, and review reports.
4. Implement manifest verification, finalization, and recovery behavior.
