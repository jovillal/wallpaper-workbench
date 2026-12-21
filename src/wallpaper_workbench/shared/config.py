"""Explicit, local configuration without shell evaluation."""

from dataclasses import dataclass
from pathlib import Path
import os
import shlex


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not key.strip().isidentifier():
            raise ValueError(f"Invalid configuration at {path.name}:{number}")
        tokens = shlex.split(value, comments=True, posix=True)
        if len(tokens) > 1:
            raise ValueError(f"Quote values containing spaces at {path.name}:{number}")
        values[key.strip()] = tokens[0] if tokens else ""
    return values


@dataclass(frozen=True)
class Settings:
    source: Path
    recursive: bool = False
    width: int = 1920
    height: int = 1080
    max_crop: float = 0.10
    allow_upscale: bool = False


def load_settings(args, environ=None) -> Settings:
    environ = os.environ if environ is None else environ
    env_path = Path(args.config).expanduser().resolve() if args.config else Path.cwd() / ".env"
    if args.config and not env_path.is_file():
        raise ValueError(f"Configuration file does not exist: {env_path}")
    local = read_env(env_path) if env_path.is_file() else {}

    def setting(attribute, key, default):
        supplied = getattr(args, attribute, None)
        if supplied is not None:
            return supplied
        return environ.get(key, local.get(key, default))

    source = setting("source", "WALLPAPER_SOURCE_DIR", "")
    if not source:
        raise ValueError("Set WALLPAPER_SOURCE_DIR in .env or pass --source DIRECTORY")
    source = Path(source).expanduser()
    if not source.is_absolute():
        base = Path.cwd() if args.source is not None or "WALLPAPER_SOURCE_DIR" in environ else env_path.parent
        source = base / source
    source = source.resolve()
    if not source.is_dir() or not os.access(source, os.R_OK | os.X_OK):
        raise ValueError(f"Source must be a readable directory: {source}")
    recursive = setting("recursive", "WALLPAPER_RECURSIVE", "false")
    if isinstance(recursive, str):
        if recursive.lower() not in ("true", "false"):
            raise ValueError("WALLPAPER_RECURSIVE must be true or false")
        recursive = recursive.lower() == "true"
    width = int(setting("width", "WALLPAPER_WIDTH", 1920))
    height = int(setting("height", "WALLPAPER_HEIGHT", 1080))
    crop = float(setting("max_crop", "WALLPAPER_MAX_CROP", 0.10))
    if width < 1 or height < 1 or width * height > 50_000_000:
        raise ValueError("Target dimensions must be positive and at most 50 million pixels")
    if not 0 <= crop <= 0.5:
        raise ValueError("Maximum crop must be between 0 and 0.5 (area fraction)")
    return Settings(source, recursive, width, height, crop, getattr(args, "allow_upscale", False))
