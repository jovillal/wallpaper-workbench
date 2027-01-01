# Wallpaper Workbench

Local command-line utilities for selecting desktop backgrounds, building side-by-side collages, and archiving their source images after review.

Defaults: **1920×1080**, **at most 10% cropped image area**, **no subfolders**, and **no upscaling**. Image proportions are preserved. No cloud services or API keys are needed.

## Setup

Requires Python 3.11+ and Pillow 11.1+. From the project directory:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -e .
cp .env.example .env
```

If `.env` already exists, keep it. Set `WALLPAPER_SOURCE_DIR` inside it. Personal paths and credentials belong in this ignored file, never in source code. See [configuration](docs/configuration.md) for precedence and available settings.

## 1. Select existing wallpapers

Generate a report without moving images:

```sh
.venv/bin/wallpaper-workbench select
```

The command prints the HTML report and JSON manifest paths. Eligible images are landscape, close enough to 16:9, and large enough to cover the target screen. Selection leaves the originals unedited; the crop percentage describes what displaying them full-screen would discard.

To scan and move eligible originals to `data/wallpapers/`:

```sh
.venv/bin/wallpaper-workbench select --apply
```

Each invocation creates a new run and scans again. `--apply` uses that invocation's settings and moves all eligible images; it does not apply a previous report. Destination names include a run ID to avoid collisions. A move verifies the copied bytes before removing the original.

Override your usual source or destination for a run:

```sh
.venv/bin/wallpaper-workbench select --source /path/to/other/images --destination /path/to/wallpapers
```

## 2. Generate collage candidates

```sh
.venv/bin/wallpaper-workbench collage
```

By default, a run generates at most **10 wallpapers** and examines at most **100 source images**. For a small first batch on a slower computer:

```sh
.venv/bin/wallpaper-workbench collage --max-candidates 3 --max-images 30
```

`--max-candidates` stops generation once enough wallpapers exist. `--max-images` caps source inspection, including unsuitable and unreadable images, so a run does not decode the entire collection first. Both must be positive integers and can be increased for larger batches. The folder's filenames are still listed and sorted; pixel decoding and hashing are limited to the input batch, and processing is sequential.

Reports and manifests record the limits. Files outside the batch are not listed as skipped. A small batch can produce fewer wallpapers, or none, if its images do not form suitable groups. By default, batches begin with the same sorted files; use `--shuffle` to try a different sample and different potential partners. Neither mode provides pagination or automatically skips images used in previous runs.

To randomize the full eligible filename pool before applying the input limit and grouping:

```sh
.venv/bin/wallpaper-workbench collage --shuffle --max-candidates 3 --max-images 100
```

Each `--shuffle` run chooses a fresh random seed and records it in the manifest, HTML report, and terminal output. To repeat a search, pass that seed with the same source collection and settings:

```sh
.venv/bin/wallpaper-workbench collage --shuffle --seed 42 --max-candidates 3 --max-images 100
```

`--seed` also implies `--shuffle`, so the explicit shuffle flag is optional when supplying a seed. Reproducibility requires the same files, settings, and application/Python version; filenames and run IDs are still new for each invocation. Shuffling enumerates filenames across the configured source scope, including subfolders only when enabled. It does not decode the entire collection: only the chosen input batch is inspected. Grouping retains this order rather than sorting by filename again. This improves variety but does not guarantee finding every compatible combination.

Portrait, square, and landscape images are considered together, grouped automatically two to four at a time, scaled proportionally to a common height, and placed side by side. Larger images may be downsized; upscaling remains disabled by default. No extra rotations are tried, and EXIF display orientation is respected. A centered crop makes each generated JPEG exactly 1920×1080, within the allowed crop fraction. Original files stay untouched, and no source is reused within a run.

For example, a 2400×2160 landscape image and a 1440×2160 portrait image can both be downsized to height 1080, producing 1200×1080 and 720×1080 panels: exactly 1920×1080 with no cropping. An image's individual orientation is not a rejection reason. The report distinguishes incompatible images, completed searches, and searches stopped by a work limit.

Open the printed `report.html` in your browser. Each candidate has an ID such as `c0001`, a wallpaper preview, source thumbnails, and source paths. The paired `manifest.json` records hashes, dimensions, and layout details. Keep the entire run directory until finalization.

Wallpaper filenames include the full random run ID and candidate number: `RUN_ID_c0001.jpg`, `RUN_ID_c0002.jpg`, and so on. Candidate IDs remain short for approval commands. Filenames stay the same during finalization, so wallpapers from different runs can also be collected in a single directory without repeating names. Existing reports using the older `c0001.jpg` names remain supported and retain their original filenames.

Grouping considers partners anywhere in the selected batch. It searches for compatible pairs first, then triples, then groups of four, and repeats with unused images after each match. Aspect-ratio bounds skip impossible combinations without rendering them. Filename order or the shuffle seed controls which anchors are tried first. The first compatible group is used; this favors using fewer sources per wallpaper but does not guarantee the lowest possible crop, the greatest possible total number of wallpapers, or aesthetic matches.

The terminal output and report explain why a run stopped:

- **Requested wallpaper limit reached:** `--max-candidates` wallpapers were generated.
- **No unused readable images remain:** all readable images in the selected batch were used.
- **No compatible groups remain:** the remaining batch was searched for groups of two to four under the current crop and resolution constraints.
- **Search work limit reached:** the search is incomplete, so remaining images are not declared incompatible.

To protect slower computers, search work defaults to **250,000 steps per run**. A step represents visiting a search branch or checking a candidate layout, not a fixed amount of time. Increase it for a longer search when the report says this limit was reached:

```sh
.venv/bin/wallpaper-workbench collage --shuffle --max-candidates 10 --max-images 200 --max-search-steps 1000000
```

`--max-search-steps` must be a positive integer. Search exhaustion refers only to unused images inside the batch chosen by `--max-images`, not the entire source collection. There is no automatic next batch. Rerunning with the same seed starts a new search rather than resuming one; if sources remain, it may regenerate previously used combinations. Finalize approved images before the next batch to avoid reusing them. Sources that are too short, unreadable, or not fully searched are identified separately in the report.

### digiKam tags

New collages automatically merge tags from every source, remove exact duplicates, and embed the result in the JPEG. Hierarchies such as `Places/Beach` are preserved. The HTML report lists the merged tags, and the manifest records both the source tags and the combined tags. Finalization preserves the embedded metadata because it moves the verified file unchanged. Existing collages are not modified retroactively.

Tags are read from embedded digiKam XMP, Lightroom XMP hierarchies, Dublin Core keywords, IPTC keywords, and EXIF Windows keywords. The output writes tag-only XMP using `digiKam:TagsList`, `lr:hierarchicalSubject`, and `dc:subject`. Source camera settings, GPS positions, ratings, captions, and face rectangles are not copied into the composite.

For XMP sidecars, `image.jpg.xmp` takes precedence over `image.xmp`, and an existing sidecar is authoritative over embedded tags, including when its tag list is empty. digiKam's own hierarchy takes precedence over Lightroom's when both are present. Finalization moves or removes image files only; source sidecars remain in their original location. Tags represent the metadata available at generation time.

If tags exist only inside digiKam's database, first use its [Metadata Synchronizer](https://docs.digikam.org/en/maintenance_tools/maintenance_metadata.html) in the database-to-files direction, with image-tag writing enabled in [Metadata Settings](https://docs.digikam.org/en/setup_application/metadata_settings.html). Wallpaper Workbench does not open or change digiKam's database.

Invalid or oversized tag metadata stops generation with an error rather than silently discarding tags. Untagged images still work normally. Standard JPEG XMP has a size limit; tag lists that do not fit are reported rather than truncated.

## 3. Finalize approved collages

Replace `RUN_ID` with the directory printed by the collage command. Preview the plan for the IDs you approve:

```sh
.venv/bin/wallpaper-workbench finalize data/runs/RUN_ID/manifest.json --candidate c0001 c0002
```

Then apply it:

```sh
.venv/bin/wallpaper-workbench finalize data/runs/RUN_ID/manifest.json --candidate c0001 c0002 --apply
```

To approve every candidate in this run, use `--all` (also accepted as `-all`) instead of listing IDs. Preview first, then apply:

```sh
.venv/bin/wallpaper-workbench finalize data/runs/RUN_ID/manifest.json --all
.venv/bin/wallpaper-workbench finalize data/runs/RUN_ID/manifest.json --all --apply
```

Exactly one of `--candidate` or `--all` is required. `--all` applies only to the specified manifest, and an empty run produces an empty plan. It preserves all verification, archiving, and interrupted-run recovery behavior. You can use it after partially finalizing a run; completed candidates are verified and remaining candidates are processed.

This moves approved wallpapers into `data/wallpapers/RUN_ID/` and their originals into `data/archive/RUN_ID/`. Unapproved candidates and their sources stay in place. All selected files are verified before changes begin; missing or modified images stop the operation. Source, run, wallpaper destination, and archive directories must not overlap.

Use `--destination DIRECTORY` and `--archive DIRECTORY` to choose other locations. Permanent deletion is optional and requires both `--delete-sources` and `--apply`; the default is always archiving.

An action journal, `finalize.json`, supports repeating or resuming the same command. Keep the manifest, destination, archive, and deletion mode unchanged when resuming. Completed actions are verified rather than repeated. If a process is forcibly killed during a copy, a partial destination may remain; the next run refuses it. Preserve the intact source, inspect the partial destination, and remove only the incomplete copy before retrying.

Reports embed thumbnails, so previews survive moves. Original file links can become stale after finalization; the command prints final paths and `finalize.json` records destination and archive roots.

## Options and supported formats

- `--recursive` includes subfolders; `--no-recursive` explicitly disables it.
- `--width`, `--height`, and `--max-crop` override generation defaults. For example, `--max-crop 0.05` allows 5% discarded area.
- `--allow-upscale` permits enlarging small images.
- `--output-dir DIRECTORY` changes the run/report location for selection and collage commands.
- Collage accepts `--max-candidates` (default 10) and `--max-images` (default 100) for bounded batches.
- Collage accepts `--shuffle` for randomized batches and partners, plus optional `--seed INTEGER` to reproduce the order.
- `--config FILE` explicitly selects a dotenv file.
- Add `--help` after any command for its options.

Supported extensions: JPEG, PNG, WebP, BMP, TIFF, GIF, and AVIF, subject to Pillow's installed format support. Animated and multipage files are reported and skipped. HEIC is not currently supported. EXIF orientation is respected; transparency is flattened onto white for collages. Symlinks are not scanned.

## Project and verification

```text
src/wallpaper_workbench/
    cli.py              # Command-line entry point
    selection/          # Wallpaper eligibility and moves
    collage/            # Grouping and rendering
    finalize/           # Verified, journaled cleanup
    shared/             # Configuration, image metadata, files, reports
tests/                  # Synthetic images in temporary directories
docs/                   # Design and configuration
data/                   # Ignored local working files
```

Run the behavior and integration tests:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Personal images, reports, manifests, and journals must remain outside version control. Default output directories and `.env` are ignored. See [design notes](docs/design.md) for implementation details and current limitations.
