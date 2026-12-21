"""Manifest-based finalization with preflight checks and resumable actions."""

from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import re

from ..shared.files import checked_path, file_hash, move_verified, sync_directory, verify, write_json
from ..shared.images import open_rgb


@contextmanager
def locked_manifest(path: Path):
    with path.open() as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("This run is already being finalized") from None
        yield json.load(stream)


def load_candidates(manifest: dict, run: Path, source_root: Path) -> dict:
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
            or manifest.get("kind") != "collage"):
        raise ValueError("Expected a version 1 collage manifest")
    if not isinstance(manifest.get("run_id"), str) or not re.fullmatch(r"[0-9a-f]{32}", manifest["run_id"]):
        raise ValueError("Invalid run ID")
    if manifest.get("source_root") != str(source_root):
        raise ValueError("Manifest source root does not match --source or local configuration")
    records = manifest.get("candidates")
    if not isinstance(records, list):
        raise ValueError("Manifest candidates must be a list")
    candidates, sources_seen = {}, set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("id"), str) or not re.fullmatch(r"c[0-9]{4,}", record["id"]):
            raise ValueError("Invalid candidate record")
        candidate_id = record["id"]
        if candidate_id in candidates:
            raise ValueError("Duplicate candidate IDs")
        sources = record.get("sources")
        if not isinstance(sources, list) or not 2 <= len(sources) <= 4:
            raise ValueError("Each collage must have between two and four sources")
        for info in [*sources, record.get("output")]:
            if (not isinstance(info, dict) or not isinstance(info.get("path"), str)
                    or not isinstance(info.get("sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", info["sha256"])):
                raise ValueError("Invalid image path or SHA-256 record")
        expected = {
            run / "wallpapers" / f'{manifest["run_id"]}_{candidate_id}.jpg',
            # Keep existing manifests and their finalization journals usable.
            run / "wallpapers" / f"{candidate_id}.jpg",
        }
        if checked_path(record["output"]["path"], run) not in expected:
            raise ValueError("Wallpaper path must match the candidate in this run")
        for source in sources:
            path = checked_path(source["path"], source_root)
            if path in sources_seen:
                raise ValueError("A source is shared by multiple candidates")
            sources_seen.add(path)
        candidates[candidate_id] = record
    return candidates


def finalize(settings, manifest_path: Path, approved: list[str] | None, destination: Path,
             archive: Path, *, apply=False, delete_sources=False, all_candidates=False) -> list[dict]:
    manifest_path = manifest_path.expanduser().resolve()
    destination, archive = destination.expanduser().resolve(), archive.expanduser().resolve()
    # Keep the journal and generated wallpapers distinct from collection storage.
    run = manifest_path.parent
    roots = [settings.source, run, destination, archive]
    for index, first in enumerate(roots):
        for second in roots[index + 1:]:
            if first.is_relative_to(second) or second.is_relative_to(first):
                raise ValueError("Source, run, destination, and archive directories must not overlap")
    if all_candidates and approved is not None:
        raise ValueError("Use either --all or --candidate, not both")
    if not all_candidates and (not approved or len(approved) != len(set(approved))):
        raise ValueError("Supply distinct candidate IDs with --candidate or approve the run with --all")
    with locked_manifest(manifest_path) as manifest:
        candidates = load_candidates(manifest, run, settings.source)
        if all_candidates:
            approved = list(candidates)
            if not approved:
                return []
        if set(approved) - candidates.keys():
            raise ValueError("Unknown candidate ID; use IDs from report.html")
        journal_path = checked_path(str(run / "finalize.json"), run)
        identity = {"manifest_sha256": file_hash(manifest_path), "destination": str(destination),
                    "archive": str(archive), "delete_sources": delete_sources}
        journal = {**identity, "actions": {}}
        if journal_path.exists():
            journal = json.loads(journal_path.read_text())
            if any(journal.get(key) != value for key, value in identity.items()):
                raise ValueError("Finalization settings or manifest changed since the previous apply")
            if not isinstance(journal.get("actions"), dict):
                raise ValueError("Invalid finalization journal")

        plan = []
        # Validate every selected candidate before moving or deleting any file.
        for candidate_id in approved:
            record = candidates[candidate_id]
            output = record["output"]
            original = Path(output["path"])
            target = checked_path(str(destination / manifest["run_id"] / original.name), destination)
            actions = journal["actions"].get(candidate_id, {})
            if actions.get("output"):
                if target.exists() or target.is_symlink() or not original.exists():
                    verify(target, output["sha256"])
                if original.exists():
                    verify(original, output["sha256"])
            else:
                verify(original, output["sha256"])
                if target.exists() or target.is_symlink():
                    raise FileExistsError(f"Destination already exists: {target}")
            available = original if original.exists() else target
            with open_rgb(available) as image:
                target_size = manifest.get("target", {})
                if image.size != (target_size.get("width"), target_size.get("height")):
                    raise ValueError(f"Wallpaper dimensions do not match the manifest: {available}")
            source_actions = []
            for index, source in enumerate(record["sources"]):
                path = Path(source["path"])
                archived = checked_path(str(archive / manifest["run_id"] / candidate_id / f"{index + 1:02d}_{path.name}"), archive)
                initiated = actions.get("sources", {}).get(str(index))
                if path.exists():
                    verify(path, source["sha256"])
                    if not delete_sources and (archived.exists() or archived.is_symlink()):
                        if not initiated:
                            raise FileExistsError(f"Archive destination already exists: {archived}")
                        verify(archived, source["sha256"])
                elif not initiated:
                    raise ValueError(f"Source missing without a journaled action: {path}")
                elif not delete_sources:
                    verify(archived, source["sha256"])
                source_actions.append({"path": str(path), "archive": str(archived), "sha256": source["sha256"]})
            plan.append({"id": candidate_id, "wallpaper": str(target),
                         "source_action": "delete" if delete_sources else "archive", "sources": source_actions})

        if not apply:
            return plan
        write_json(journal_path, journal)
        for item in plan:
            candidate_id = item["id"]
            record = candidates[candidate_id]
            actions = journal["actions"].setdefault(candidate_id, {"sources": {}})
            original, target = Path(record["output"]["path"]), Path(item["wallpaper"])
            if original.exists():
                resumed = bool(actions.get("output"))
                actions["output"] = "pending"
                write_json(journal_path, journal)
                move_verified(original, target, record["output"]["sha256"], resume=resumed)
            verify(target, record["output"]["sha256"])
            actions["output"] = "done"
            write_json(journal_path, journal)
            for index, source in enumerate(item["sources"]):
                path, archived = Path(source["path"]), Path(source["archive"])
                if path.exists():
                    verify(target, record["output"]["sha256"])
                    verify(path, source["sha256"])
                    resumed = bool(actions["sources"].get(str(index)))
                    actions["sources"][str(index)] = "pending"
                    write_json(journal_path, journal)
                    if delete_sources:
                        path.unlink()
                        sync_directory(path.parent)
                    else:
                        move_verified(path, archived, source["sha256"], resume=resumed)
                actions["sources"][str(index)] = "done"
                write_json(journal_path, journal)
        return plan
