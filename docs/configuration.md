# Configuration

The CLI reads configuration locally. No keys or cloud services are needed for image processing.

## Local setup

Copy `.env.example` to `.env` in the project root and set `WALLPAPER_SOURCE_DIR` to your image directory. `.env` is ignored by Git. The tracked example contains generic values only.

```dotenv
WALLPAPER_SOURCE_DIR=/path/to/your/images
WALLPAPER_RECURSIVE=false
WALLPAPER_WIDTH=1920
WALLPAPER_HEIGHT=1080
WALLPAPER_MAX_CROP=0.10
```

Enclose paths containing spaces or `#` characters in quotes. Dotenv values are parsed as data, without executing shell commands or expanding variable references. Do not source the file in a shell. The supported format is one `KEY=value` per line, with optional quotes and comments; shell `export` statements and multiline values are not supported.

## Settings

| Setting | Meaning | Default without local configuration |
| --- | --- | --- |
| `WALLPAPER_SOURCE_DIR` | Source directory for image operations | Unset; require a configured path or command-line argument |
| `WALLPAPER_RECURSIVE` | Whether to scan subfolders | `false` |
| `WALLPAPER_WIDTH` | Output width in pixels | `1920` |
| `WALLPAPER_HEIGHT` | Output height in pixels | `1080` |
| `WALLPAPER_MAX_CROP` | Maximum fraction of image area cropped | `0.10` |

Never fall back to scanning the current working directory if the source is missing or invalid. Report an actionable error instead. Check that the source exists and is a readable directory before scanning.

## Precedence and paths

Resolve each setting in this order, taking the first explicitly supplied value:

1. Command-line option, including an explicit recursion or no-recursion option.
2. Process environment variable.
3. Explicitly selected `.env` file, or `.env` in the current working directory by default.
4. Application default.

An explicitly selected configuration file must exist. An absent default `.env` is allowed when the source is provided another way. Parent directories are not searched for configuration.

Relative paths from a dotenv file resolve against that file's directory. Relative paths supplied through command-line options or process environment variables resolve against the working directory. Expand a leading `~`. Accept boolean values `true` and `false`, case-insensitively; reject other values rather than guessing.

Generation commands expose `--source`, `--recursive` / `--no-recursive`, `--width`, `--height`, and `--max-crop` overrides. Upscaling is disabled unless `--allow-upscale` is passed. Paths for output runs, wallpapers, and archives are command-line options rather than environment settings; their defaults are `data/runs`, `data/wallpapers`, and `data/archive` relative to the working directory. All default output locations are ignored by Git.

Collage batch limits are command-line options: `--max-candidates` defaults to 10 generated wallpapers, and `--max-images` defaults to 100 source images examined. Both require positive integers; they do not have environment settings. See the [collage workflow](../README.md#2-generate-collage-candidates).

Ordering is also controlled through command-line options: `--shuffle` randomizes the filename pool before the input limit and grouping; `--seed INTEGER` implies shuffle and fixes its order. Without either option, the existing sorted order is used. The chosen seed is recorded in the run rather than stored in `.env`.

`--max-search-steps` is a positive command-line work budget, defaulting to 250000 per collage run. It limits combination-search branches and layout checks across the selected batch. The report distinguishes hitting this budget from exhausting valid groups. Increasing it does not inspect more source files; change `--max-images` separately to expand the batch.

## Public repository hygiene

- Keep machine-specific paths and future credentials in ignored `.env` files or process environment variables. No credentials are required for the current local image workflows.
- Commit only generic examples and documentation. Add future configuration keys to `.env.example` with empty or clearly fictional values.
- Keep generated manifests, reports, thumbnails, and action journals under ignored `data/`, `reports/`, or `output/` directories. They may contain private image paths and previews. Outputs written elsewhere need their own exclusion if inside a checkout.
- Use synthetic paths and generated images in tests and examples.

Git ignore rules prevent accidental additions of new files; they do not remove previously committed data. Review tracked files and repository history before changing repository visibility. If credentials are ever committed, rotate them rather than relying on removing the working-tree file.
