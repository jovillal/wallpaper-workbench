"""Local review artifacts with escaped paths and embedded thumbnails."""

from datetime import datetime, timezone
from html import escape
from pathlib import Path
import uuid

from .files import ensure_directory, sync_directory, write_json
from .images import thumbnail


def new_run(output: Path, settings, kind: str) -> tuple[Path, dict]:
    output = output.expanduser().resolve()
    if settings.source.is_relative_to(output):
        raise ValueError("Run output directory must not contain the source directory")
    run_id = uuid.uuid4().hex
    run = output / run_id
    ensure_directory(output)
    run.mkdir(exist_ok=False)
    sync_directory(output)
    manifest = {"schema_version": 1, "kind": kind, "run_id": run_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "source_root": str(settings.source), "recursive": settings.recursive,
                "target": {"width": settings.width, "height": settings.height,
                           "max_crop": settings.max_crop, "allow_upscale": settings.allow_upscale},
                "candidates": [], "skipped": [], "errors": []}
    return run, manifest


def save_manifest(run: Path, manifest: dict) -> None:
    write_json(run / "manifest.json", manifest)


def preview_image(path: Path, label: str) -> str:
    return (f'<a href="{escape(path.as_uri(), quote=True)}">'
            f'<img src="{thumbnail(path)}" alt="{escape(label, quote=True)}"></a>')


def source_previews(sources: list[dict]) -> str:
    return "".join('<figure>' + preview_image(Path(source["path"]), source["path"])
                   + f'<figcaption>{escape(source["path"])}</figcaption></figure>' for source in sources)


def search_summary(search: dict) -> str:
    messages = {
        "candidate_limit_reached": "Requested wallpaper limit reached.",
        "search_exhausted": "No compatible 2–4-image groups remain in the selected batch.",
        "images_exhausted": "No unused readable images remain in the selected batch.",
        "search_limit_reached": "Search work limit reached; remaining combinations were not exhausted. Rerun with a larger --max-search-steps for a longer search.",
        "searching": "Search in progress.",
    }
    return f'{messages[search["stop_reason"]]} Search steps: {search["steps"]:,}/{search["max_steps"]:,}.'


def write_report(run: Path, manifest: dict, previews: dict[str, str]) -> None:
    limits_note = ""
    if "limits" in manifest:
        limits = manifest["limits"]
        limits_note = (f'<p>Batch limits: at most {limits["max_candidates"]} wallpapers '
                       f'from at most {limits["max_images"]} source images examined. '
                       'This report may cover only part of the collection. '
                       'Files outside this batch are not listed as skipped.</p>')
    ordering_note = ""
    if "ordering" in manifest:
        ordering = manifest["ordering"]
        ordering_note = (f'<p>Image order: shuffled. Seed: <code>{ordering["seed"]}</code>. '
                         'Reuse this seed with the same collection and settings to repeat the search.</p>'
                         if ordering["shuffle"] else '<p>Image order: sorted by filename.</p>')
    search_note = '<p>' + escape(search_summary(manifest["search"])) + '</p>' if "search" in manifest else ""
    sections = []
    for candidate in manifest["candidates"]:
        output = candidate["output"]["path"]
        tags_note = ""
        if "tags" in candidate:
            tags = candidate["tags"]["hierarchical"]
            tags_note = '<p>Tags: ' + (escape(", ".join(tags)) if tags else 'none found in file metadata') + '</p>'
        sections.append(f'<section><h2>{escape(candidate["id"])}</h2>'
                        f'<p>Output: <code>{escape(output)}</code></p>'
                        f'<p>Status: {escape(candidate["status"])}, '
                        f'crop: {candidate["crop_fraction"]:.2%}</p>'
                        + tags_note + previews[candidate["id"]] + '</section>')
    diagnostics = "".join(f'<li>{escape(item["path"])}: {escape(item["reason"])}</li>'
                          for item in manifest["skipped"] + manifest["errors"])
    body = ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Wallpaper review</title><style>'
            'body{font:16px system-ui;max-width:1200px;margin:2rem auto;padding:1rem}'
            'section{border-top:1px solid #aaa;padding:1rem 0}'
            'figure{display:inline-block;vertical-align:top;margin:8px;max-width:400px}'
            'img{max-width:100%;height:auto}figcaption,code{overflow-wrap:anywhere}'
            '</style><h1>Wallpaper review</h1>'
            f'<p>Run <code>{escape(manifest["run_id"])}</code>; '
            f'{len(manifest["candidates"])} candidates. '
            'Use the candidate IDs below with finalize --candidate, or approve this entire run with finalize --all. '
            'This report does not approve or delete anything. '
            'After finalization, see finalize.json in this run directory for destination and archive roots.</p>'
            + limits_note + ordering_note + search_note + "".join(sections) + '<h2>Skipped files and errors</h2><ul>' + diagnostics + '</ul></html>')
    (run / "report.html").write_text(body)
