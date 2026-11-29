"""Copy closed selected-folder media in waxd's existing intake pass.

Linux read leases are a kernel completion fence: writable descriptors/mappings
prevent acquisition, and new writers must wait for release. This also recovers
files closed while waxd was down, without a second watcher or a size timer.
Explicit digest receipts remain supported for older producers.
"""
from __future__ import annotations

import errno
import fcntl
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


def _fingerprint(fd: int) -> list[int]:
    st = os.fstat(fd)
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def _import(fd: int, record_name: str, *, record: dict | None = None,
            completion_check=lambda: None) -> Path | None:
    if record is None:
        with os.fdopen(_regular(fd, record_name)) as accepted:
            receipt = _fingerprint(accepted.fileno())
            record = json.loads(accepted.read(16384))
    else:
        receipt = record["completed"]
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
        fingerprint = _fingerprint(media)
        if _identity(media) != record.get("identity"):
            raise ValueError(f"Accepted source changed; close producer and --accept again: {name}")
        item_id = digest[:16]
        conn = ledger.connect()
        known = conn.execute("SELECT sha256 FROM items WHERE item_id=?", (item_id,)).fetchone()
        directory = _identity(fd)
        cache_key = f"watch-accepted:{directory[0]}:{directory[1]}:{record_name}"
        cache_value = json.dumps([receipt, fingerprint, digest])
        validated = conn.execute("SELECT v FROM meta WHERE k=?", (cache_key,)).fetchone()
        # Only an unchanged, previously verified receipt/source AND a full ledger
        # digest can take the no-I/O path. New/reaccepted receipts always hash.
        if known and known["sha256"] == digest and validated and validated["v"] == cache_value:
            return None
        if ledger.sha256_file(pinned) != digest or _fingerprint(media) != fingerprint:
            raise ValueError(f"Accepted source changed; close producer and --accept again: {name}")

        def remember():
            if _fingerprint(media) != fingerprint:
                raise ValueError(f"Accepted source changed during intake: {name}")
            completion_check()
            conn.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                         (cache_key, cache_value))

        if known:
            if known["sha256"] != digest:
                raise ValueError(f"Ledger digest disagrees with accepted source: {name}")
            remember()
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
                completion_check()
                ledger.upsert_item(candidate, origin="watch-folder")
                remember()
                return candidate
        staging = paths.INBOX / f".watch-{uuid.uuid4().hex}.part"
        with os.fdopen(os.dup(media), "rb") as src, staging.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        if ledger.sha256_file(staging) != digest:
            raise ValueError(f"Accepted source changed during copy; partial preserved: {staging}")
        completion_check()
        destination = rename.move_noclobber(staging, alternate if os.path.lexists(plain) else plain)
        if ledger.sha256_file(destination) != digest:
            raise ValueError(f"Inbox content changed before registration: {destination}")
        completion_check()
        ledger.upsert_item(destination, origin="watch-folder")
        remember()
        return destination
    finally:
        os.close(media)


def _closed_media(fd: int, name: str) -> Path | None:
    """Kernel-fenced close handoff, including arrivals during daemon downtime."""
    import signal

    media = _regular(fd, name)
    leased = False
    try:
        # SIGURG is ignored by default, unlike SIGIO. A competing writer marks
        # the lease breaking; checking F_GETLEASE before publication refuses it.
        fcntl.fcntl(media, fcntl.F_SETOWN, os.getpid())
        fcntl.fcntl(media, fcntl.F_SETSIG, signal.SIGURG)
        try:
            fcntl.fcntl(media, fcntl.F_SETLEASE, fcntl.F_RDLCK)
            leased = True
        except OSError as exc:
            if exc.errno == errno.EAGAIN:  # open writer/mapping: retry next existing intake pass
                return None
            raise RuntimeError(f"Automatic intake needs Linux read-lease support on this filesystem: {name}") from exc

        fingerprint = _fingerprint(media)
        directory = _identity(fd)
        key = f"watch-closed:{directory[0]}:{directory[1]}:{name}"
        conn = ledger.connect()
        saved = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        record = json.loads(saved["v"]) if saved else None
        if record and record.get("completed") == fingerprint:
            digest = record["sha256"]
            known = conn.execute("SELECT sha256 FROM items WHERE item_id=?", (digest[:16],)).fetchone()
            if known and known["sha256"] == digest:
                return None
        else:
            digest = ledger.sha256_file(Path(f"/proc/self/fd/{media}"))
            record = {"schema": 1, "name": name, "sha256": digest,
                      "identity": _identity(media), "completed": fingerprint}

        def completed():
            if fcntl.fcntl(media, fcntl.F_GETLEASE) != fcntl.F_RDLCK or _fingerprint(media) != fingerprint:
                raise ValueError(f"Producer reopened source during intake; retry after close: {name}")
            current = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if [current.st_dev, current.st_ino] != _identity(media):
                raise ValueError(f"Source replaced during intake: {name}")

        completed()
        # The durable completion receipt is inside the existing ledger, never
        # in the producer folder. A crash retries this same verified identity.
        conn.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                     (key, json.dumps(record)))
        return _import(fd, name + READY, record=record, completion_check=completed)
    finally:
        if leased:
            fcntl.fcntl(media, fcntl.F_SETLEASE, fcntl.F_UNLCK)
        os.close(media)


def copy_received() -> list[Path]:
    imported = []
    for folder in folders():
        fd = None
        try:
            fd = _configured_directory(folder)
            names = sorted(os.listdir(fd))
            for name in names:
                if name.startswith("."):
                    continue
                explicit = name.endswith(READY)
                if not explicit and (Path(name).suffix.lower() not in state.MEDIA_SUFFIXES or name + READY in names):
                    continue
                try:
                    destination = _import(fd, name) if explicit else _closed_media(fd, name)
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
