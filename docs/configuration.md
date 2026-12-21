# Configuration

Configuration contract for the upcoming CLI. The settings below are documented and the example file is provided; the runtime loader will be implemented with the first command.

## Local setup

Copy `.env.example` to `.env` in the project root and set `WALLPAPER_SOURCE_DIR` to your image directory. `.env` is ignored by Git. The tracked example contains generic values only.

```dotenv
WALLPAPER_SOURCE_DIR=/path/to/your/images
WALLPAPER_RECURSIVE=false
```

Paths containing spaces may be enclosed in quotes. The loader should parse dotenv values as data, without executing shell commands or expanding variable references. Do not source the file in a shell.

## Settings

| Setting | Meaning | Default without local configuration |
| --- | --- | --- |
| `WALLPAPER_SOURCE_DIR` | Source directory for image operations | Unset; require a configured path or command-line argument |
| `WALLPAPER_RECURSIVE` | Whether to scan subfolders | `false` |

Never fall back to scanning the current working directory if the source is missing or invalid. Report an actionable error instead. Check that the source exists and is a readable directory before scanning.

## Precedence and paths

Resolve each setting in this order, taking the first explicitly supplied value:

1. Command-line option, including an explicit recursion or no-recursion option.
2. Process environment variable.
3. Explicitly selected `.env` file, or `.env` in the current working directory by default.
4. Application default.

An explicitly selected configuration file must exist. An absent default `.env` is allowed when the source is provided another way. Avoid searching parent directories for configuration or embedding a developer's checkout location in the package.

Relative paths from a dotenv file resolve against that file's directory. Relative paths supplied through command-line options or process environment variables resolve against the working directory. Expand a leading `~`. Accept boolean values `true` and `false`, case-insensitively; reject other values rather than guessing.

## Public repository hygiene

- Keep machine-specific paths and future credentials in ignored `.env` files or process environment variables. No credentials are required for the current local image workflows.
- Commit only generic examples and documentation. Add future configuration keys to `.env.example` with empty or clearly fictional values.
- Keep generated manifests, reports, thumbnails, and action journals under ignored `data/`, `reports/`, or `output/` directories. They may contain private image paths and previews. Outputs written elsewhere need their own exclusion if inside a checkout.
- Use synthetic paths and generated images in tests and examples.

Git ignore rules prevent accidental additions of new files; they do not remove previously committed data. Review tracked files and repository history before changing repository visibility. If credentials are ever committed, rotate them rather than relying on removing the working-tree file.
