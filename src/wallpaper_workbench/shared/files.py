"""Verified moves and durable JSON records."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def ensure_directory(path: Path) -> None:
    """Persist new directory entries, including newly created ancestors."""
    missing = []
    current = path
    while not current.exists():
        missing.append(current)
        current = current.parent
    for directory in reversed(missing):
        directory.mkdir(exist_ok=True)
        sync_directory(directory)
        sync_directory(directory.parent)


def write_json(path: Path, value) -> None:
    ensure_directory(path.parent)
    descriptor, temporary = tempfile.mkstemp(prefix=".record-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        sync_directory(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def checked_path(raw: str, root: Path) -> Path:
    path = Path(raw)
    if not path.is_absolute() or path.resolve() != path or not path.is_relative_to(root) or path == root:
        raise ValueError(f"Path escapes its allowed root or uses symlinks: {path}")
    return path


def verify(path: Path, expected: str) -> None:
    if path.is_symlink() or not path.is_file() or file_hash(path) != expected:
        raise ValueError(f"Missing or changed file: {path}")


def move_verified(source: Path, destination: Path, expected: str, *, resume=False) -> None:
    """Copy exclusively, verify and fsync the copy, then remove the source.

    Existing destinations are accepted only for journaled recovery. A crash
    during copying can leave a partial destination; recovery fails closed.
    """
    verify(source, expected)
    ensure_directory(destination.parent)
    if destination.exists() or destination.is_symlink():
        if not resume:
            raise FileExistsError(f"Destination already exists: {destination}")
        verify(destination, expected)
    else:
        created = False
        try:
            with destination.open("xb") as target:
                created = True
                with source.open("rb") as original:
                    shutil.copyfileobj(original, target)
                target.flush()
                os.fsync(target.fileno())
            verify(destination, expected)
        except BaseException:
            if created:
                destination.unlink(missing_ok=True)
            raise
    sync_directory(destination.parent)
    verify(source, expected)
    source.unlink()
    sync_directory(source.parent)
