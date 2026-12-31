"""Bounded grouping with optional seeded shuffling and wallpaper rendering."""

from itertools import combinations
import math
from pathlib import Path
import random

from PIL import Image, ImageOps

from ..shared.files import verify
from ..shared.images import crop_fraction, inspect, open_rgb, scan
from ..shared.reports import new_run, preview_image, save_manifest, source_previews, write_report
from ..shared.tags import encode_xmp, merge_tags, read_tags


DEFAULT_MAX_CANDIDATES = 10
DEFAULT_MAX_IMAGES = 100


def layout(group: list[dict], settings):
    ratio = sum(image["width"] / image["height"] for image in group)
    height = max(settings.height, math.ceil(settings.width / ratio))
    widths = [max(1, round(image["width"] / image["height"] * height)) for image in group]
    # Integer rounding must never leave the final canvas narrower than requested.
    while sum(widths) < settings.width:
        height += 1
        widths = [max(1, round(image["width"] / image["height"] * height)) for image in group]
    crop = crop_fraction(sum(widths), height, settings.width, settings.height)
    if crop > settings.max_crop + 1e-9:
        return None
    if not settings.allow_upscale and any(height > image["height"] for image in group):
        return None
    if sum(widths) * height > 50_000_000:
        return None
    return height, widths, crop


def groups(images: list[dict], settings):
    remaining = list(images)
    leftovers = []
    while remaining:
        anchor = remaining.pop(0)
        # Bound the search for large collections: anchor plus up to 18 companions.
        pool = remaining[:18]
        best = None
        for count in range(1, min(3, len(pool)) + 1):
            for companions in combinations(pool, count):
                group = [anchor, *companions]
                geometry = layout(group, settings)
                if geometry is not None:
                    score = (geometry[2], len(group), tuple(item["path"] for item in group))
                    if best is None or score < best[0]:
                        best = score, group, geometry
        if best is None:
            leftovers.append(anchor)
            continue
        _, group, geometry = best
        used = {item["path"] for item in group}
        remaining = [item for item in remaining if item["path"] not in used]
        yield group, geometry
    if leftovers:
        yield leftovers, None


def render(group, geometry, settings, output: Path, *, xmp: bytes = b"") -> None:
    height, widths, _ = geometry
    with Image.new("RGB", (sum(widths), height)) as canvas:
        offset = 0
        for source, width in zip(group, widths):
            path = Path(source["path"])
            verify(path, source["sha256"])
            with open_rgb(path) as original:
                with original.resize((width, height), Image.Resampling.LANCZOS) as scaled:
                    canvas.paste(scaled, (offset, 0))
            verify(path, source["sha256"])
            offset += width
        with ImageOps.fit(canvas, (settings.width, settings.height), method=Image.Resampling.LANCZOS) as result:
            with output.open("xb") as stream:
                result.save(stream, "JPEG", quality=95, subsampling=0, xmp=xmp)


def collage(settings, output: Path, *, max_candidates: int = DEFAULT_MAX_CANDIDATES,
            max_images: int = DEFAULT_MAX_IMAGES, shuffle: bool = False, seed: int | None = None) -> Path:
    if max_candidates < 1 or max_images < 1:
        raise ValueError("Maximum candidates and images must be positive integers")
    shuffle = shuffle or seed is not None
    if shuffle and seed is None:
        seed = random.SystemRandom().getrandbits(64)
    run, manifest = new_run(output, settings, "collage")
    manifest["limits"] = {"max_candidates": max_candidates, "max_images": max_images}
    manifest["ordering"] = {"shuffle": shuffle, "seed": seed}
    images, manifest["errors"] = scan(settings.source, settings.recursive, (output.resolve(),),
                                      max_images=max_images, shuffle_seed=seed)
    if not shuffle:
        images.sort(key=lambda item: item["path"])
    previews = {}
    (run / "wallpapers").mkdir()
    save_manifest(run, manifest)
    for group, geometry in groups(images, settings):
        if geometry is None:
            manifest["skipped"].extend({"path": image["path"], "reason": "No compatible group within crop/resolution limits in bounded search"} for image in group)
            continue
        candidate_id = f'c{len(manifest["candidates"]) + 1:04d}'
        path = run / "wallpapers" / f'{manifest["run_id"]}_{candidate_id}.jpg'
        source_tags = []
        for source in group:
            tags = read_tags(Path(source["path"]))
            source["tags"] = tags.as_dict()
            source_tags.append(tags)
        merged_tags = merge_tags(source_tags)
        render(group, geometry, settings, path, xmp=encode_xmp(merged_tags))
        record = {"id": candidate_id, "sources": group, "output": inspect(path),
                  "tags": merged_tags.as_dict(),
                  "crop_fraction": geometry[2], "status": "generated",
                  "layout": {"height": geometry[0], "widths": geometry[1], "policy": "center-crop"}}
        previews[candidate_id] = ('<h3>Wallpaper</h3>' + preview_image(path, candidate_id)
                                  + '<h3>Sources</h3>' + source_previews(group))
        manifest["candidates"].append(record)
        save_manifest(run, manifest)
        if len(manifest["candidates"]) >= max_candidates:
            break
    save_manifest(run, manifest)
    write_report(run, manifest, previews)
    return run
