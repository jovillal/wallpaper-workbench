# Proposed design

This document captures the starting proposal, not implemented behavior or a finalized specification.

## Shared approach

Use a local Python command-line application with three commands and shared image/manifest handling. Start with a CLI; add a visual interface only if reviewing HTML reports is insufficient.

Every operation that changes files should support a dry run. Never overwrite a destination silently. Read image dimensions after applying EXIF orientation. Report unreadable or unsupported files without silently treating them as processed.

Machine-specific defaults belong in an ignored `.env`, with generic keys documented in `.env.example`. Command-line arguments override local settings. Scan only the source directory itself by default; subfolder scanning must be explicitly enabled. See [the configuration contract](configuration.md).

## Select

Scan a user-supplied source folder. Evaluate displayed dimensions, a minimum resolution, and proximity to the target ratio. Landscape orientation alone is insufficient: a tiny landscape image or an extremely wide panorama may be unsuitable.

Measure suitability using the fraction of the image that would be discarded by a centered crop to the target ratio. Preserve proportions; do not stretch images. Make the permitted crop fraction and minimum dimensions configurable.

Preview proposed source-to-destination moves before applying them. Exclude destination folders from recursive scans and handle filename collisions explicitly.

## Collage

Normalize each candidate image to a common height while preserving proportions. At that height, each image contributes a width proportional to its width/height ratio. Choose small groups whose combined ratio approaches the target; three portraits are a useful example, not a fixed requirement.

Render images directly side by side. No blended borders are needed. Optionally crop a small amount or add padding to achieve an exact requested resolution. Record the selected policy and transformations in the report. Avoid upscaling by default.

Generate two linked artifacts:

- A versioned JSON manifest for programmatic processing.
- An HTML contact sheet with candidate IDs, wallpaper previews, source thumbnails, and source paths for review.

Proposed manifest fields include run ID, candidate ID, source paths, source file sizes and SHA-256 hashes, displayed dimensions, output path and hash, output dimensions, layout transformations, and approval status. Hashes detect accidental file changes between generation and cleanup. A report containing paths alone is insufficient for reliable deletion.

Keep review artifacts local because they contain filenames and potentially personal thumbnails. Finalization should accept explicitly approved candidate IDs. Define approval editing or selection UX during implementation.

## Finalize

Before changing files, validate the manifest schema, allowed source/output roots, source hashes, output hashes, and image readability. An output must be durably present at its final destination before a source is archived or deleted. Check shared-source references so rejecting one collage does not cause another collage's sources to disappear unexpectedly.

Default to moving sources into a recoverable archive. Provide permanent deletion only through an explicit option. Record completed actions in a journal so interrupted or repeated runs can resume safely without overwriting unrelated files. Account for moves across filesystems and report partial failures.

## Decisions to settle before implementation

- Target resolution and minimum acceptable source resolution.
- Maximum tolerated crop for selection and collage output.
- Exact 16:9 output versus approximate ratios; cropping versus padding.
- Supported image formats and animated-image handling.
- Whether portrait grouping should be automatic, random, or manually selected.
- Whether a source may appear in multiple candidate collages.
- Source archive location, retention, and permanent-deletion behavior.

## Verification plan

Use generated image fixtures in temporary directories. Cover EXIF orientation, ratio boundaries, small images, corrupt files, deterministic grouping, output geometry, manifest round trips, filename collisions, changed files, missing outputs, shared sources, and interrupted finalization. No personal collection is needed for automated tests.
