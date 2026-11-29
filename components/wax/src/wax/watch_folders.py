"""Producer-accepted media, copied by waxd's existing intake pass only.

A .wav appearing in a directory is not a completion signal. After closing it,
producers/operators run ``wax watch-folders --accept /absolute/clip.wav``. That
publishes a digest-bound acceptance record atomically. Audio and records stay
in place for retry/recovery; an appended/replaced file requires new acceptance.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import stat
import uuid
from pathlib import Path

from . import ledger, paths, rename, settings, state

LOG = logging.getLogger("wax.watch_folders")
READY = ".wax-ready.json"


def folders() -> list[str]:
    value = settings.load().get("watch_folders", [])
    return value if isinstance(value, list) and all(isinstance(p, str) for p in value) else []


def _open_directory(path: Path) -> int:
    """Pin every ancestor without following symlinks, including after save."""
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError(f"Watch folder must be an absolute directory: {path}")
    forbidden = (paths.AUDIO, paths.INBOX, paths.DROPOFF, paths.STREAM, paths.ARCHIVE,
                 paths.SKIPPED, paths.QUARANTINE, paths.RECOVERED)
    if any(path == p.resolve() or path.is_relative_to(p.resolve()) or p.resolve().is_relative_to(path)
           for p in forbidden):
        raise ValueError(f"Watch folder overlaps Wax runtime or receive-only dropoff: {path}")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        actual = Path(os.readlink(f"/proc/self/fd/{fd}"))
        if any(actual == p.resolve() or actual.is_relative_to(p.resolve()) or p.resolve().is_relative_to(actual)
               for p in forbidden):
            raise ValueError(f"Watch folder moved into Wax runtime: {actual}")
        mode = os.fstat(fd).st_mode
        if not mode & 0o222 or not os.access(f"/proc/self/fd/{fd}", os.R_OK | os.W_OK | os.X_OK):
            raise ValueError(f"Watch folder must be readable and writable: {path}")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _identity(fd: int) -> list[int]:
    st = os.fstat(fd)
    return [st.st_dev, st.st_ino]


def validate(raw: list[str]) -> list[str]:
    result = []
    for item in raw:
        path = Path(item).expanduser()
        fd = _open_directory(path)
        os.close(fd)
        if str(path) not in result:
            result.append(str(path))
    return result


def save(raw: list[str]) -> list[str]:
    valid = validate(raw)
    identities = {}
    for item in valid:
        fd = _open_directory(Path(item))
        try:
            identities[item] = _identity(fd)
        finally:
            os.close(fd)
    with settings._locked():
        doc = settings.load()
        doc["watch_folders"] = valid
        doc["watch_folder_identities"] = identities
        settings._write(doc)
    return valid


def _configured_directory(folder: str) -> int:
    fd = _open_directory(Path(folder))
    identities = settings.load().get("watch_folder_identities", {})
    if not isinstance(identities, dict) or identities.get(folder) != _identity(fd):
        os.close(fd)
        raise ValueError(f"Watch folder identity changed; review and save folders again: {folder}")
    return fd


def _regular(fd: int, name: str) -> int:
    opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    if not stat.S_ISREG(os.fstat(opened).st_mode):
        os.close(opened)
        raise ValueError(f"Not a regular media/acceptance file: {name}")
    return opened


def accept(raw: str) -> str:
    """Explicit producer assertion: recording is closed and won't be modified."""
    source = Path(raw).expanduser()
    if not source.is_absolute() or str(source.parent) not in folders() \
            or source.name.startswith(".") or source.suffix.lower() not in state.MEDIA_SUFFIXES:
        raise ValueError("Accept an absolute media file directly in a configured watch folder, after closing it")
    fd = _configured_directory(str(source.parent))
    try:
        media = _regular(fd, source.name)
        try:
            digest = ledger.sha256_file(Path(f"/proc/self/fd/{media}"))
            record = {"schema": 1, "name": source.name, "sha256": digest, "identity": _identity(media)}
        finally:
            os.close(media)
        temporary = f".wax-accept-{uuid.uuid4().hex}.part"
        with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd), "w") as out:
            json.dump(record, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, source.name + READY, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        os.close(fd)
    return str(source) + READY


def _import(fd: int, record_name: str) -> Path | None:
    with os.fdopen(_regular(fd, record_name)) as accepted:
        record = json.loads(accepted.read(16384))
    if not isinstance(record, dict):
        raise ValueError(f"Invalid acceptance record: {record_name}")
    name = record.get("name", "")
    digest = record.get("sha256", "")
    if record.get("schema") != 1 or not isinstance(name, str) or Path(name).name != name \
            or name.startswith(".") or record_name != name + READY \
            or Path(name).suffix.lower() not in state.MEDIA_SUFFIXES \
            or not isinstance(digest, str) or len(digest) != 64 \
            or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError(f"Invalid acceptance record: {record_name}")
    media = _regular(fd, name)
    try:
        pinned = Path(f"/proc/self/fd/{media}")
        if _identity(media) != record.get("identity") or ledger.sha256_file(pinned) != digest:
            raise ValueError(f"Accepted source changed; close producer and --accept again: {name}")
        item_id = digest[:16]
        if ledger.connect().execute("SELECT 1 FROM items WHERE item_id=?", (item_id,)).fetchone():
            return None
        paths.INBOX.mkdir(parents=True, exist_ok=True)
        source = Path(name)
        plain = paths.INBOX / name
        alternate = paths.INBOX / f"{source.stem}--{item_id}{source.suffix}"
        # Recovery after rename/before ledger commit. Never trust a name, even
        # the digest-suffixed fallback; verify the full content of every match.
        candidates = [plain, alternate, *sorted(paths.INBOX.glob(alternate.stem + "-*" + source.suffix))]
        for candidate in candidates:
            if not candidate.is_symlink() and candidate.is_file() and ledger.sha256_file(candidate) == digest:
                ledger.upsert_item(candidate, origin="watch-folder")
                return candidate
        staging = paths.INBOX / f".watch-{uuid.uuid4().hex}.part"
        with os.fdopen(os.dup(media), "rb") as src, staging.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        if ledger.sha256_file(staging) != digest:
            raise ValueError(f"Accepted source changed during copy; partial preserved: {staging}")
        destination = rename.move_noclobber(staging, alternate if os.path.lexists(plain) else plain)
        if ledger.sha256_file(destination) != digest:
            raise ValueError(f"Inbox content changed before registration: {destination}")
        ledger.upsert_item(destination, origin="watch-folder")
        return destination
    finally:
        os.close(media)


def copy_received() -> list[Path]:
    imported = []
    for folder in folders():
        fd = None
        try:
            fd = _configured_directory(folder)
            for name in sorted(os.listdir(fd)):
                if not name.endswith(READY) or name.startswith("."):
                    continue
                try:
                    destination = _import(fd, name)
                    if destination is not None:
                        imported.append(destination)
                except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
                    LOG.exception("watch acceptance failed: %s/%s (source retained)", folder, name)
        except (OSError, RuntimeError, ValueError, TypeError):
            LOG.exception("watch folder unavailable: %s; existing inbox continues", folder)
        finally:
            if fd is not None:
                os.close(fd)
    return imported
