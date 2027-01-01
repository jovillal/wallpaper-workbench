"""Search the selected batch for compatible groups with a work budget."""

from bisect import bisect_left, bisect_right
from dataclasses import asdict, dataclass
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
DEFAULT_MAX_SEARCH_STEPS = 250_000


class SearchLimitReached(Exception):
    """The search stopped before all remaining combinations were examined."""


@dataclass
class SearchState:
    max_steps: int = DEFAULT_MAX_SEARCH_STEPS
    steps: int = 0
    stop_reason: str = "searching"

    def step(self):
        if self.steps >= self.max_steps:
            raise SearchLimitReached
        self.steps += 1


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


def find_group(images, size, settings, search):
    """Find a group anywhere in this batch, pruning by summed aspect ratios."""
    target_ratio = settings.width / settings.height
    # Integer panel widths can move the realized ratio slightly. Widen the
    # pruning interval conservatively; layout() remains the final authority.
    slack = 4 / settings.height + 1e-9
    lower = target_ratio * (1 - settings.max_crop) - slack
    upper = target_ratio / (1 - settings.max_crop) + slack
    ranks = {image["path"]: index for index, image in enumerate(images)}
    ordered = sorted(images, key=lambda image: image["width"] / image["height"])

    for anchor_index, anchor in enumerate(images[:len(images) - size + 1]):
        search.step()
        pool = [image for image in ordered if ranks[image["path"]] > anchor_index]
        ratios = [image["width"] / image["height"] for image in pool]

        def visit(start, needed, chosen, total):
            search.step()
            if len(pool) - start < needed:
                return None
            if total + sum(ratios[start:start + needed]) > upper:
                return None
            if total + sum(ratios[-needed:]) < lower:
                return None
            if needed == 1:
                first = max(start, bisect_left(ratios, lower - total))
                last = bisect_right(ratios, upper - total)
                for index in range(first, last):
                    search.step()
                    group = sorted([anchor, *chosen, pool[index]], key=lambda image: ranks[image["path"]])
                    geometry = layout(group, settings)
                    if geometry is not None:
                        return group, geometry
                return None
            for index in range(start, len(pool) - needed + 1):
                search.step()
                partial = total + ratios[index]
                if partial + sum(ratios[index + 1:index + needed]) > upper:
                    break
                if partial + sum(ratios[-(needed - 1):]) < lower:
                    continue
                found = visit(index + 1, needed - 1, [*chosen, pool[index]], partial)
                if found is not None:
                    return found
            return None

        found = visit(0, size - 1, [], anchor["width"] / anchor["height"])
        if found is not None:
            return found
    return None


def groups(images: list[dict], settings, *, search: SearchState | None = None):
    search = search if search is not None else SearchState()
    remaining = list(images)
    try:
        while remaining:
            eligible = [image for image in remaining if settings.allow_upscale or image["height"] >= settings.height]
            found = None
            for size in range(2, min(4, len(eligible)) + 1):
                found = find_group(eligible, size, settings, search)
                if found is not None:
                    break
            if found is None:
                search.stop_reason = "search_exhausted"
                yield remaining, None
                return
            group, geometry = found
            used = {image["path"] for image in group}
            remaining = [image for image in remaining if image["path"] not in used]
            yield group, geometry
        search.stop_reason = "images_exhausted"
    except SearchLimitReached:
        search.stop_reason = "search_limit_reached"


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
            max_images: int = DEFAULT_MAX_IMAGES, shuffle: bool = False, seed: int | None = None,
            max_search_steps: int = DEFAULT_MAX_SEARCH_STEPS) -> Path:
    if max_candidates < 1 or max_images < 1:
        raise ValueError("Maximum candidates and images must be positive integers")
    if max_search_steps < 1:
        raise ValueError("Maximum search steps must be a positive integer")
    search = SearchState(max_steps=max_search_steps)
    shuffle = shuffle or seed is not None
    if shuffle and seed is None:
        seed = random.SystemRandom().getrandbits(64)
    run, manifest = new_run(output, settings, "collage")
    manifest["limits"] = {"max_candidates": max_candidates, "max_images": max_images}
    manifest["ordering"] = {"shuffle": shuffle, "seed": seed}
    manifest["search"] = asdict(search)
    images, manifest["errors"] = scan(settings.source, settings.recursive, (output.resolve(),),
                                      max_images=max_images, shuffle_seed=seed)
    if not shuffle:
        images.sort(key=lambda item: item["path"])
    previews = {}
    (run / "wallpapers").mkdir()
    save_manifest(run, manifest)
    for group, geometry in groups(images, settings, search=search):
        if geometry is None:
            for image in group:
                reason = ("Too short for target height without upscaling"
                          if not settings.allow_upscale and image["height"] < settings.height
                          else "No compatible 2–4-image group within crop/resolution limits remains in this batch")
                manifest["skipped"].append({"path": image["path"], "reason": reason})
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
        manifest["search"] = asdict(search)
        save_manifest(run, manifest)
        if len(manifest["candidates"]) >= max_candidates:
            search.stop_reason = "candidate_limit_reached"
            break
    used = {source["path"] for candidate in manifest["candidates"] for source in candidate["sources"]}
    listed = {item["path"] for item in manifest["skipped"]}
    pending_reason = ("Not searched to completion: search step limit reached"
                      if search.stop_reason == "search_limit_reached" else "Not used: requested wallpaper limit reached")
    manifest["skipped"].extend({"path": image["path"], "reason": pending_reason}
                              for image in images if image["path"] not in used | listed)
    manifest["search"] = {**asdict(search), "unused_images": len(images) - len(used)}
    save_manifest(run, manifest)
    write_report(run, manifest, previews)
    return run
