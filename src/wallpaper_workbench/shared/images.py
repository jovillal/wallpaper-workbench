"""Orientation-aware image inspection and conservative directory scanning."""

import base64
from io import BytesIO
import os
from pathlib import Path
import random
import warnings

from PIL import Image, ImageOps

from .files import file_hash


EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".avif"}


def open_rgb(path: Path) -> Image.Image:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(path) as image:
            if getattr(image, "n_frames", 1) != 1:
                raise ValueError("Animated or multipage images are not supported")
            oriented = ImageOps.exif_transpose(image)
            # Flatten transparent pixels onto white instead of making them black.
            rgba = oriented.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            background.alpha_composite(rgba)
            return background.convert("RGB")


def inspect(path: Path) -> dict:
    image = open_rgb(path)
    width, height = image.size
    image.close()
    return {"path": str(path), "width": width, "height": height,
            "bytes": path.stat().st_size, "sha256": file_hash(path)}


def scan(source: Path, recursive: bool, excluded=(), *, max_images: int | None = None,
         shuffle_seed: int | None = None) -> tuple[list[dict], list[dict]]:
    if max_images is not None and max_images < 1:
        raise ValueError("Maximum images must be a positive integer")
    images, errors = [], []
    excluded = tuple(path.resolve() for path in excluded)

    def ignored(path):
        return path.is_symlink() or any(path.is_relative_to(root) for root in excluded)

    def on_error(error):
        errors.append({"path": str(error.filename), "reason": str(error)})

    def image_paths():
        for directory, folders, files in os.walk(source, followlinks=False, onerror=on_error):
            base = Path(directory)
            folders[:] = sorted(name for name in folders if recursive and not ignored(base / name))
            for name in sorted(files):
                path = base / name
                if not ignored(path) and path.suffix.lower() in EXTENSIONS and path.is_file():
                    yield path

    paths = image_paths()
    if shuffle_seed is not None:
        # Enumerate filenames, not image pixels, before choosing a random batch.
        paths = sorted(paths)
        random.Random(shuffle_seed).shuffle(paths)
    for examined, path in enumerate(paths):
        if max_images is not None and examined >= max_images:
            break
        try:
            images.append(inspect(path))
        except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            errors.append({"path": str(path), "reason": str(error)})
    return images, errors


def crop_fraction(width: float, height: float, target_width: int, target_height: int) -> float:
    relative = (width / height) / (target_width / target_height)
    return 1 - min(relative, 1 / relative)


def fits_resolution(width: float, height: float, target_width: int, target_height: int) -> bool:
    return min(width / target_width, height / target_height) >= 1


def thumbnail(path: Path) -> str:
    with open_rgb(path) as image:
        image.thumbnail((400, 225))
        stream = BytesIO()
        image.save(stream, "JPEG", quality=75)
    return "data:image/jpeg;base64," + base64.b64encode(stream.getvalue()).decode("ascii")
