"""Wax watch folders: configured by the CLI, copied into the existing inbox by waxd.

No independent watcher. The existing worker's intake pass calls copy_received().
Sources are never moved or removed; the inbox is the only processing queue.
"""
from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path

from . import ledger, paths, rename, settings, state


def folders() -> list[str]:
    value = settings.load().get("watch_folders", [])
    return value if isinstance(value, list) and all(isinstance(p, str) for p in value) else []


def validate(raw: list[str]) -> list[str]:
    result = []
    forbidden = (paths.AUDIO.resolve(), paths.INBOX.resolve(), paths.DROPOFF.resolve(),
                 paths.STREAM.resolve(), paths.ARCHIVE.resolve(), paths.SKIPPED.resolve(),
                 paths.QUARANTINE.resolve(), paths.RECOVERED.resolve())
    for item in raw:
        path = Path(item).expanduser()
        if not path.is_absolute() or not path.is_dir() or path.is_symlink():
            raise ValueError(f"Watch folder must be an existing absolute directory (not a symlink): {item}")
        resolved = path.resolve()
        if any(resolved == p or resolved.is_relative_to(p) or p.is_relative_to(resolved)
               for p in forbidden):
            raise ValueError(f"Watch folder overlaps Wax runtime or receive-only dropoff: {item}")
        if not os.access(resolved, os.R_OK | os.W_OK | os.X_OK) or not (resolved.stat().st_mode & 0o222):
            raise ValueError(f"Watch folder must be readable and writable: {item}")
        if str(resolved) not in result:
            result.append(str(resolved))
    return result


def save(raw: list[str]) -> list[str]:
    valid = validate(raw)
    with settings._locked():
        doc = settings.load()
        doc["watch_folders"] = valid
        settings._write(doc)
    return valid


def copy_received() -> list[Path]:
    """Run inside waxd's existing intake pass. Failed copies keep the source."""
    imported = []
    for folder in folders():
        base = Path(folder)
        if not base.is_dir() or base.is_symlink():
            continue
        for source in sorted(base.iterdir()):
            if not source.is_file() or source.is_symlink() or source.name.startswith(".") \
                    or source.suffix.lower() not in state.MEDIA_SUFFIXES:
                continue
            try:
                item_id = ledger.identify(source)
                if item_id is None:
                    continue
                conn = ledger.connect()
                if conn.execute("SELECT 1 FROM items WHERE item_id=?", (item_id,)).fetchone():
                    continue
                digest = ledger.cached_sha(source)
                paths.INBOX.mkdir(parents=True, exist_ok=True)
                destination = paths.INBOX / source.name
                if destination.exists() and ledger.identify(destination) != item_id:
                    destination = paths.INBOX / f"{source.stem}--{item_id}{source.suffix}"
                if not destination.exists():
                    staging = paths.INBOX / f".watch-{uuid.uuid4().hex}.part"
                    with source.open("rb") as src, staging.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                        os.fsync(dst.fileno())
                    if ledger.sha256_file(staging) != digest:
                        raise RuntimeError(f"Source changed during copy; partial preserved at {staging}")
                    destination = rename.move_noclobber(staging, destination)
                ledger.upsert_item(destination, origin="watch-folder")
                imported.append(destination)
            except (OSError, RuntimeError, ValueError):
                # Intake failure must not take down waxd or delete source bytes.
                import logging
                logging.getLogger("wax.watch_folders").exception("watch intake failed: %s", source)
    return imported
