"""Identify originals that need little cropping to fit the target screen."""

from pathlib import Path

from ..shared.files import checked_path, move_verified
from ..shared.images import crop_fraction, fits_resolution, scan
from ..shared.reports import new_run, save_manifest, source_previews, write_report


def select(settings, output: Path, destination: Path, apply: bool = False) -> Path:
    destination = destination.expanduser().resolve()
    if settings.source.is_relative_to(destination):
        raise ValueError("Wallpaper destination must not contain the source directory")
    run, manifest = new_run(output, settings, "selection")
    images, manifest["errors"] = scan(settings.source, settings.recursive, (output.resolve(), destination))
    previews = {}
    for image in images:
        crop = crop_fraction(image["width"], image["height"], settings.width, settings.height)
        if image["width"] <= image["height"]:
            reason = "Not landscape"
        elif crop > settings.max_crop + 1e-9:
            reason = "Crop exceeds allowance"
        elif not settings.allow_upscale and not fits_resolution(image["width"], image["height"], settings.width, settings.height):
            reason = "Too small for the target resolution without upscaling"
        else:
            reason = None
        if reason:
            manifest["skipped"].append({"path": image["path"], "reason": reason})
            continue
        candidate_id = f's{len(manifest["candidates"]) + 1:04d}'
        target = destination / run.name / f'{candidate_id}_{Path(image["path"]).name}'
        candidate = {"id": candidate_id, "sources": [image], "output": {**image, "path": str(target)},
                     "crop_fraction": crop, "status": "planned"}
        manifest["candidates"].append(candidate)
        previews[candidate_id] = source_previews([image])
    save_manifest(run, manifest)
    write_report(run, manifest, previews)
    if apply:
        for candidate in manifest["candidates"]:
            candidate["status"] = "moving"
            save_manifest(run, manifest)
            target = checked_path(candidate["output"]["path"], destination)
            move_verified(Path(candidate["sources"][0]["path"]), target, candidate["output"]["sha256"])
            candidate["status"] = "moved"
            save_manifest(run, manifest)
        write_report(run, manifest, previews)
    return run
