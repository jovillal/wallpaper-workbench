# Design

Three local commands share orientation-aware image handling, file hashes, and versioned manifests. The default target is 1920×1080 with up to 10% discarded image area, no source upscaling, and no subfolder scanning.

## Selection

Suitability is measured by the fraction of image area that a centered crop to the target ratio would discard. Sources must be landscape and large enough to cover the target dimensions without enlargement. Selection moves original files unchanged; it does not render cropped copies.

Report-only is the default. Applying selection starts a fresh scan and moves every eligible image for that invocation. The selection manifest records planned, moving, and moved status. Selection does not consume a previous report or provide automatic interrupted-run recovery; a partial run retains its recorded actions for inspection.

## Collage

Grouping searches partners anywhere in the selected batch, without an 18-image window. It tries all pairs before triples and groups of four, accepts the first compatible group, removes its sources, and restarts on the unused images. Anchors are visited in the supplied filename or shuffled order; companions are searched through a ratio-sorted index. Returned panels retain the supplied image order. Portrait, square, and landscape sources are all eligible by orientation. The greedy search favors fewer sources per wallpaper but does not guarantee maximum overall wallpaper count or minimum cropping.

For a fixed anchor, recursively search combinations of later-ranked sources, avoiding duplicate enumeration of the same source set. Summed aspect ratios bound the feasible interval: target ratio multiplied by `(1 - max_crop)` through target ratio divided by `(1 - max_crop)`. Sorted minimum and maximum achievable sums prune branches; binary search selects possible final companions. Widen the interval by a conservative rounding allowance of `4 / target_height + 1e-9`, then let the existing integer `layout()` check decide exact crop, resolution, and canvas limits. This avoids pruning valid groups due to pixel rounding. Sources below target height are ineligible without upscaling.

The search persists across yields until the requested candidate count is met, no unused readable images remain, or no legal group of two to four remains. Full exhaustion applies only to the unused sources after the greedy choices; it does not prove a different allocation could not produce more wallpapers.

Each source is resized proportionally to the common height needed to cover the requested screen. Downscaling is allowed; upscaling is rejected unless explicitly enabled. No extra rotation is attempted beyond respecting EXIF display orientation. The resulting canvas is center-cropped to exact dimensions without stretching or blended borders. Integer layout geometry determines the recorded crop fraction. No source is reused in a run. A source can appear in another run until it is archived or deleted. Fully unmatched sources, sources below the minimum height, and sources not completely searched are reported separately.

Collage runs default to at most 10 generated candidates and 100 source images examined. CLI options `--max-candidates` and `--max-images` override these positive limits. Input limits count supported image files attempted, including unreadable and incompatible files. Inspection returns before decoding or hashing images beyond the input budget. Candidate generation stops immediately after saving the last allowed candidate, without evaluating another group. Selection retains its unlimited scan behavior.

Manifests record the batch limits, and reports explain that unexamined or unused files outside the batch are not all listed as skipped. Files are visited in deterministic sorted order by default. Repeated runs do not advance a cursor or remember prior batches. Directory listings still require enumerating names, and each individual image's decoding cost depends on its dimensions.

With `--shuffle`, enumerate the full eligible filename pool under the configured source scope, sort it to give a stable starting order, then shuffle it with a local `random.Random(seed)` instance before decoding or hashing the limited input batch. Excluded directories, unsupported extensions, symlinks, and recursion settings retain the scanner's existing behavior. The pool contains paths only, not decoded images. Grouping preserves the supplied order for anchors and panel placement. Without shuffling, the workflow explicitly sorts scanned records by path before grouping.

`--seed INTEGER` implies shuffling. If `--shuffle` has no seed, generate a fresh 64-bit seed with `SystemRandom`. Record `ordering.shuffle` and `ordering.seed` in the manifest, show them in the report, and print the seed in CLI output. Reusing it reproduces the sample and search order with an unchanged collection, settings, and application/Python version; each run still has a fresh UUID and output paths. Shuffling improves search variety without changing geometry, quality constraints, batch limits, or finalization. It does not ensure an optimal search or exclude sources used in earlier runs.

`--max-search-steps` defaults to 250,000 positive work steps per run, shared across group sizes and successive wallpapers. Charge steps for anchor visits, recursive branches, and candidate layout checks. It bounds combinatorial search work rather than wall-clock time, input decoding, or filename enumeration. The manifest's `search` object records `max_steps`, `steps`, `unused_images`, and `stop_reason`: `candidate_limit_reached`, `images_exhausted`, `search_exhausted`, or `search_limit_reached`. An interrupted/in-progress manifest can contain `searching`. CLI and HTML show the same human-readable summary. A work-limit stop leaves remaining combinations unclassified as incompatible. No search-resume cursor is provided; a rerun starts fresh.

The run directory contains generated JPEGs, an HTML contact sheet with embedded previews, and a version 1 JSON manifest. The manifest records run and candidate IDs, paths, source and output dimensions, source sizes, SHA-256 hashes, layout, crop allowance, and generation settings. It contains personal metadata and belongs outside Git.

New JPEG filenames are `RUN_ID_cNNNN.jpg`, using the full UUID run ID and sequential candidate ID. Finalization preserves that filename. Validation accepts only the exact filename for the manifest's run and candidate, or the legacy `cNNNN.jpg` form. Legacy names are preserved so existing manifests and finalization journals continue to work without migration.

Candidate approval is explicit: pass IDs from the report to `finalize --candidate`, or use `finalize --all` to approve all candidates in the specified manifest. These options are mutually exclusive and one is required. An empty manifest with `--all` yields an empty plan without creating a finalization journal or changing files. Expanding the full candidate list happens under the manifest lock, after schema and path validation. No candidate is approved automatically.

## Tags

Read source tags only for groups that will actually be rendered, preserving the existing input and candidate limits. Merge exact keyword duplicates and preserve case and Unicode. Prefer digiKam hierarchy paths (`Xmp.digiKam.TagsList`, slash-separated) to Lightroom paths (`Xmp.lr.hierarchicalSubject`, pipe-separated). Flat keywords from XMP Dublin Core, IPTC, and Windows EXIF are included; a hierarchical tag's leaf keyword does not create a second root tag unless a source explicitly supplies that root tag.

Recognize embedded XMP in JPEG and other Pillow formats, PNG XMP text, and TIFF tag 700. Recognize the two common XMP sidecar names, with `image.ext.xmp` preferred over `image.xmp`. An existing sidecar is authoritative, including an empty tag set. Refuse symlink sidecars. Sidecars are read only and are not archived or deleted by finalization. The snapshot of their tags at generation is embedded in the generated image; later sidecar changes are not monitored. No digiKam database access is performed.

Emit a fresh XMP packet with `dc:subject` as an RDF Bag, `digiKam:TagsList` as an RDF Seq, and `lr:hierarchicalSubject` as an RDF Bag. These fields preserve tag hierarchy and flat keywords without copying unrelated source metadata. Pillow 11.1+ is required for explicit JPEG XMP writing. Compute the output hash after the metadata is embedded, so finalization verifies the image and its tags together. Record tags per source and per candidate in the manifest, and escape tags in the HTML report.

Bound XMP reads to 1 MiB, reject DTD/entity declarations, and reject malformed XML or an output packet larger than JPEG's standard APP1 XMP payload limit (65,504 bytes). Fail before rendering the candidate rather than truncating tags. No extended XMP packet writing is provided. Untagged sources produce an untagged output. Existing manifests without tag fields remain valid.

Format references: [digiKam metadata settings](https://docs.digikam.org/en/setup_application/metadata_settings.html), [digiKam namespace](https://exiv2.org/tags-xmp-digiKam.html), and [Pillow's explicit JPEG XMP option](https://pillow.readthedocs.io/en/stable/releasenotes/11.1.0.html#writing-xmp-bytes-to-jpeg-and-mpo).

## Finalization and recovery

The manifest source root must match the explicitly configured source. Finalization rejects output path escapes, source path escapes, symlinks, shared sources, and overlapping source/run/destination/archive roots. It verifies the chosen outputs and sources before the first mutation. Expected hashes detect accidental changes; manifests are local records, not authenticated documents.

A nonblocking advisory lock prevents two finalizers from processing the same manifest concurrently. Keep collections and destination folders unchanged by other applications during an apply operation; the application does not lock arbitrary image files against outside writers.

Before each action, persist intent in a separate atomic JSON journal. Move the wallpaper first by exclusive copy, fsync, hash verification, and source removal. Archive source images using the same process. Permanent source removal requires the explicit deletion option. Directory entries are fsynced before removing originals. Copies support movement between filesystems without overwriting a destination.

Repeated finalization verifies completed actions. Pending actions can resume after interruption before or after source removal. A mismatched manifest, changed destination settings, or corrupted copy blocks recovery. An uncatchable interruption during a copy may leave a partial destination; retry fails closed until that partial copy is inspected and removed. Caught copying errors remove the incomplete destination and preserve the source.

The journal and manifests remain in the run folder. The original HTML report stays a generation snapshot; embedded thumbnails still display after moves, and the finalizer prints final paths.

The current implementation targets Linux/POSIX filesystems with advisory locking and directory fsync. A successful copy does not preserve all original filesystem timestamps or permissions. Archived file contents are preserved.

## Configuration

Machine-specific settings belong in an ignored `.env`, with generic keys in `.env.example`. Command-line options override process environment, then dotenv, then application defaults. See [configuration](configuration.md).

## Verification

Tests use generated images and temporary directories. Coverage includes configuration precedence, EXIF orientation, crop boundaries, minimum resolution, nonrecursive scanning, corrupt and animated images, deterministic grouping, output geometry, reports, exclusive copying, changed files, path containment, source reuse, explicit deletion, and interrupted finalization.

Metadata fixtures cover embedded XMP, both sidecar names, empty-sidecar precedence, PNG XMP, real JPEG IPTC segments, EXIF keywords, hierarchy preference, duplicate merging, Unicode, report escaping, invalid and oversized packets, source preservation, and tag retention after finalization.
