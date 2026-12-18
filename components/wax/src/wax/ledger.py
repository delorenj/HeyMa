"""SQLite ledger: per-item state and an append-only transition log.

The filesystem stays the source of truth for *what exists* — a file in the
inbox is real whether or not the ledger knows about it, and the ledger is
rebuildable from disk plus S3 sidecars. The ledger's job is the things the
filesystem cannot express: which enrichment passes have run, what was backed
up where, and an ordered history of every state change so "it broke again" is
answerable instead of a shrug.

Identity is content, not path: item_id = sha256(bytes)[:16]. That kills two
bugs from the old pipeline at the root — n8n minting a fresh transcription_id
on every reprocess, and mtime-derived S3 keys producing byte-identical twins.

Hashing every file every tick would be absurd (there are multi-GB recordings
here), so `files_seen` caches (path, size, mtime_ns) -> item_id and we only
hash when that triple changes.
"""

import hashlib
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

from . import paths, sentinel

log = logging.getLogger("wax." + __name__.rsplit(".", 1)[-1])

# How many of the newest transcripts have to come back undiarized before we call
# diarization degraded. 5 is chosen to be longer than any plausible run of
# genuinely single-speaker recordings (a voice memo streak), yet short enough
# that a fix clears the flag within a day of normal recording volume — the
# whisperlivekit outage sat at 100% undiarized for a week with nothing to show
# for it.
DIARIZATION_SAMPLE = 5

# Authority is transcribe_adapter.transcribe_env(): diarization is ON unless
# WAX_DIARIZATION explicitly says otherwise. Duplicated rather than imported
# because transcribe_adapter imports this module.
_DIARIZATION_OFF = {"0", "false", "no", "off"}

# States that still need pipeline work, and where each resumes (process() re-archives
# from the file in all three). worker.WORK_STATES is this tuple.
WORK_STATES = ("pending", "archived", "transcribed")

# `source_missing` (HEYMA-54): a WORK_STATES item whose audio is PROVABLY gone from
# disk, written by the waxd sweep (worker.sweep_missing_sources). Not `failed`:
# `wax retry` cannot help a file that is not there, and `failed` hides behind the
# "audio gone, so history" filters. The cause says what is left of the recording:
#   source_missing      no verified backup: the only copy, if any, is outside Wax
#   source_in_s3_only   a verified S3 backup exists, so it is restorable
# and the way out of the state is `source_restored` (the same bytes came back under
# inbox/) or `source_missing_acknowledged` (`wax skip <id>`: a known, accepted loss).
SOURCE_MISSING = "source_missing"
# A failed or suspect item with NO verified backup (archive_failed, s3_reverify_failed) holds the
# only copy of its recording on disk, exactly like a pending one: when that file vanishes the
# loss is the same, so the sweep covers these states too (when no backup row exists).
SWEEP_TERMINAL_STATES = ("failed", "suspect")
SOURCE_MISSING_CAUSE_LOST = "source_missing"
SOURCE_MISSING_CAUSE_IN_S3 = "source_in_s3_only"
SOURCE_RESTORED_CAUSE = "source_restored"
SOURCE_ACKNOWLEDGED_CAUSE = "source_missing_acknowledged"
# A loss younger than this still FAILS doctor and holds `wax status` unhealthy; an
# older one is a WARN, so a loss that was seen and accepted does not hold exit 2 forever.
SOURCE_MISSING_FRESH_S = 72 * 3600.0

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE IF NOT EXISTS items (
    item_id     TEXT PRIMARY KEY,
    sha256      TEXT NOT NULL,
    path        TEXT NOT NULL,
    orig_name   TEXT,
    bytes       INTEGER,
    duration_s  REAL,
    origin      TEXT,
    audio_mean_db REAL,
    audio_max_db  REAL,
    audio_gain_db REAL,
    state       TEXT NOT NULL DEFAULT 'pending',
    first_seen  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS items_state ON items(state);

-- Cheap identity cache so we never re-hash an unchanged file.
CREATE TABLE IF NOT EXISTS files_seen (
    path      TEXT PRIMARY KEY,
    size      INTEGER NOT NULL,
    mtime_ns  INTEGER NOT NULL,
    item_id   TEXT NOT NULL,
    sha256    TEXT
);

-- Append-only. Never updated, never deleted.
CREATE TABLE IF NOT EXISTS transitions (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    machine    TEXT NOT NULL,
    subject    TEXT,
    from_state TEXT,
    to_state   TEXT NOT NULL,
    cause_code TEXT,
    evidence   TEXT,
    at         TEXT NOT NULL,
    generation INTEGER
);
CREATE INDEX IF NOT EXISTS transitions_machine ON transitions(machine, seq);

CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS backups (
    item_id     TEXT NOT NULL,
    s3_key      TEXT NOT NULL,
    bucket      TEXT NOT NULL,
    bytes       INTEGER NOT NULL,
    verified_at TEXT,
    method      TEXT,
    PRIMARY KEY (item_id, s3_key)
);

CREATE TABLE IF NOT EXISTS transcripts (
    item_id        TEXT PRIMARY KEY,
    md_path        TEXT NOT NULL,
    audio_duration REAL,
    asr_duration   REAL,
    duration_ratio REAL,
    word_count     INTEGER,
    diarized       INTEGER,
    engine_model   TEXT,
    created_at     TEXT NOT NULL
);

-- One row per (item, enrichment pass). Passes are INDEPENDENT except through an
-- explicit registry `requires:` (state failed, reason_code dependency_failed);
-- a failure never blocks a pass that does not require it.
CREATE TABLE IF NOT EXISTS passes (
    item_id    TEXT NOT NULL,
    ep_slug    TEXT NOT NULL,
    version    INTEGER NOT NULL DEFAULT 1,
    state      TEXT NOT NULL,
    attempt    INTEGER NOT NULL DEFAULT 1,
    command_id TEXT,
    updated_at TEXT NOT NULL,
    detail     TEXT,
    PRIMARY KEY (item_id, ep_slug)
);
"""

_local = threading.local()


class _ThreadGuard:
    """Closes a thread's ledger connection when the thread's locals are torn down.

    A sqlite3 connection sits in a reference cycle (its statement cache holds the
    connection), so dropping the last reference does NOT close it: only the cyclic
    GC ever does. A short-lived thread that touched the ledger therefore left two
    descriptors behind (wax.db and wax.db-wal) until a GC pass got to it, and waxd
    reached ~15k of each over a day. The guard is not part of any cycle: it dies
    with the thread, and its finaliser closes the connection deterministically.
    """

    __slots__ = ("conn",)

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def __del__(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001 - a finaliser must never raise
            pass


def close() -> None:
    """Close this thread's ledger connection now (the next connect() reopens it).

    Short-lived threads call this in a ``finally``; the guard covers the ones that forget.
    """
    conn = getattr(_local, "conn", None)
    _local.__dict__.pop("conn", None)
    _local.__dict__.pop("guard", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def open_fd_count(pid: Optional[int] = None) -> int:
    """Descriptors on the ledger file (wax.db and its -wal/-shm) held by `pid` (default: this process).

    -1 when /proc cannot be read. Used by `wax doctor` (waxd open fds) and the leak test.
    """
    root = f"/proc/{pid if pid is not None else 'self'}/fd"
    base = str(paths.DB)
    count = 0
    try:
        names = os.listdir(root)
    except OSError:
        return -1
    for name in names:
        try:
            target = os.readlink(os.path.join(root, name))
        except OSError:
            continue
        if target == base or target.startswith(base + "-"):
            count += 1
    return count


def connect() -> sqlite3.Connection:
    """One connection per thread; waxd polls on the main loop while the CLI reads."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        paths.VAR.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: the guard (or close()) may finalise it from another thread.
        conn = sqlite3.connect(paths.DB, timeout=10.0, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        # CREATE TABLE IF NOT EXISTS does not evolve ledgers created by older
        # Wax versions. Pass versions are what let an upgraded EP run once
        # again without repeatedly rerunning an already-completed definition.
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(passes)")}
        if "version" not in columns:
            try:
                conn.execute("ALTER TABLE passes ADD COLUMN version INTEGER NOT NULL DEFAULT 1")
            except sqlite3.OperationalError as exc:
                # A simultaneous CLI/daemon cold start may have won the same
                # additive migration after our PRAGMA read.
                if "duplicate column" not in str(exc).lower():
                    raise
        additions = {
            "passes": {"reason_code": "TEXT", "result": "TEXT", "definition_id": "TEXT",
                       "exhausted_at": "TEXT"},
            # pruned_at: `wax transcripts prune` moved the note to the vault
            # trash (prune.py); its leftover pass rows are history.
            # wax_body_sha256: the body Wax itself last wrote (ASR render, then every
            # pass body_replace); body_sha256 stays the ASR render. See wax_body_digests.
            "transcripts": {"asr_path": "TEXT", "body_sha256": "TEXT", "processing_seconds": "REAL",
                            "pruned_at": "TEXT", "wax_body_sha256": "TEXT"},
            # A matched legless Telnyx recording is retained but never given a second note.
            # audio_*_db: sanity.audio_levels, measured once per item before ASR (any source).
            "items": {"duplicate_of_call_session_id": "TEXT", "twin_of_recording_key": "TEXT",
                      "audio_mean_db": "REAL", "audio_max_db": "REAL",
                      # audio_gain_db: quiet speech under a silent level, transcribed from a
                      # gained copy (worker._quiet_speech); NULL for everything else.
                      "audio_gain_db": "REAL"},
            # Receipts surface through the catalog (Holocene/n8n): the raw
            # last_error stays operator-only, the machine cause travels in
            # reason_code. Additive for ledgers that predate the column.
            "document_receipts": {"reason_code": "TEXT"},
        }
        for table, fields in additions.items():
            known = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not known:
                # Table not created yet (fresh DB): its CREATE TABLE below
                # already carries the newest columns.
                continue
            for name, kind in fields.items():
                if name not in known:
                    try:
                        conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise
        conn.execute("CREATE TABLE IF NOT EXISTS processing_plans ("
                     "item_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, definitions TEXT NOT NULL, "
                     "created_at TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS completions ("
                     "item_id TEXT NOT NULL, plan_id TEXT NOT NULL, event_id TEXT NOT NULL, "
                     "outbox_id INTEGER NOT NULL, artifact_sha256 TEXT NOT NULL, created_at TEXT NOT NULL, "
                     "PRIMARY KEY(item_id,plan_id))")
        # Receipt for every event a pass DECLARED and finalize() enqueued. event_id
        # is a uuid5 over (item, slug, type, key) -- independent of plan and
        # attempt -- so this primary key is what stops a re-plan, a re-run or a
        # backfill from publishing the same ticket twice. outbox_id is NULL only
        # transiently; the row is written in the same transaction as its outbox row.
        conn.execute("CREATE TABLE IF NOT EXISTS pass_events ("
                     "event_id TEXT PRIMARY KEY, item_id TEXT NOT NULL, ep_slug TEXT NOT NULL, "
                     "command_id TEXT, type TEXT NOT NULL, outbox_id INTEGER, created_at TEXT NOT NULL)")
        conn.execute("CREATE INDEX IF NOT EXISTS pass_events_item ON pass_events(item_id)")
        # Compiled pipelines: the execution authority. The authored YAML under
        # config/pipelines.d is the authoring source; nothing runs from it until
        # `wax pipeline compile` stores it here with a content-addressed
        # definition_id, and drift between the two is always computable.
        # source/source_ref/authored_id record WHERE the graph was authored
        # ('yaml' file path / 'n8n' workflow export) so an import can name its
        # origin and discovery can show it.
        conn.execute("CREATE TABLE IF NOT EXISTS pipelines ("
                     "name TEXT PRIMARY KEY, version INTEGER NOT NULL, definition_id TEXT NOT NULL, "
                     "definition TEXT NOT NULL, compiled_at TEXT NOT NULL, "
                     "source TEXT NOT NULL DEFAULT 'yaml', source_ref TEXT, authored_id TEXT)")
        for name, kind in {"source": "TEXT NOT NULL DEFAULT 'yaml'",
                           "source_ref": "TEXT", "authored_id": "TEXT"}.items():
            known = {row["name"] for row in conn.execute("PRAGMA table_info(pipelines)")}
            if name not in known:
                try:
                    conn.execute(f"ALTER TABLE pipelines ADD COLUMN {name} {kind}")
                except sqlite3.OperationalError as exc:
                    if "duplicate column" not in str(exc).lower():
                        raise
        # The plan provenance: which authority (live registry vs one compiled
        # transcription pipeline) minted this item's plan.
        conn.execute("CREATE TABLE IF NOT EXISTS processing_plans ("
                     "item_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, definitions TEXT NOT NULL, "
                     "created_at TEXT NOT NULL)")
        known = {row["name"] for row in conn.execute("PRAGMA table_info(processing_plans)")}
        if "source" not in known:
            try:
                conn.execute("ALTER TABLE processing_plans ADD COLUMN source TEXT")
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise
        # Document enrichment scenario, per folder binding. Identity is
        # content AT FIRST SIGHT (doc_id) tracked per binding, so the same
        # content under two pipelines keeps separate outcomes, and Wax's own
        # frontmatter writes (current_sha256) can never re-register a document
        # it just enriched. state: pending|processing|processed|failed|seeded,
        # plus the terminal trashed|gone (hygiene moved the file to the vault
        # trash / the file vanished).
        shape = {row["name"] for row in conn.execute("PRAGMA table_info(documents)")}
        if shape and "binding_id" not in shape:
            # Pre-binding layout (no production data ever ran it): keep the
            # rows, rename the table out of the way rather than dropping.
            conn.execute("ALTER TABLE documents RENAME TO documents_prebinding")
            conn.execute("DROP INDEX IF EXISTS documents_pipeline")
        conn.execute("CREATE TABLE IF NOT EXISTS documents ("
                     "binding_id TEXT NOT NULL, doc_id TEXT NOT NULL, path TEXT NOT NULL, "
                     "sha256 TEXT NOT NULL, current_sha256 TEXT, bytes INTEGER, origin TEXT, "
                     "state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0, "
                     "last_attempt_at TEXT, run_started_at TEXT, last_error TEXT, "
                     "first_seen TEXT NOT NULL, updated_at TEXT NOT NULL, "
                     "PRIMARY KEY (binding_id, doc_id))")
        conn.execute("CREATE INDEX IF NOT EXISTS documents_doc ON documents(doc_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS documents_path ON documents(binding_id, path)")
        # One effective run per (binding, document, pipeline, compiled
        # definition): the durable receipt that makes a duplicate arrival a
        # no-op while a FAILED arrival stays retryable until its attempt bound.
        conn.execute("CREATE TABLE IF NOT EXISTS document_receipts ("
                     "binding_id TEXT NOT NULL, doc_id TEXT NOT NULL, pipeline TEXT NOT NULL, "
                     "definition_id TEXT NOT NULL, state TEXT NOT NULL, "
                     "attempts INTEGER NOT NULL DEFAULT 0, last_attempt_at TEXT, "
                     "completed_at TEXT, exhausted_at TEXT, last_error TEXT, "
                     "reason_code TEXT, "
                     "PRIMARY KEY (binding_id, doc_id, pipeline, definition_id))")
        # Folder bindings are compiled from a pipeline's authored folders. They
        # are new-arrivals-only: the first scan seeds every existing file as a
        # known document WITHOUT processing it, and historical coverage always
        # needs an explicit backfill.
        conn.execute("CREATE TABLE IF NOT EXISTS document_bindings ("
                     "binding_id TEXT PRIMARY KEY, pipeline TEXT NOT NULL, folder TEXT NOT NULL, "
                     "enabled INTEGER NOT NULL DEFAULT 1, seeded_at TEXT, last_scan_at TEXT, "
                     "documents_seen INTEGER NOT NULL DEFAULT 0, documents_processed INTEGER NOT NULL DEFAULT 0, "
                     "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        # `wax split` (HEYMA-18, docs/WAX-SPLIT.md). A fence marks ONE item whose
        # in-flight work was halted for a split: nothing may publish for it any more.
        # item_children tracks the subprocesses a worker spawned for an item (so the
        # split can stop exactly those). split_segments is the ledger half of the
        # provenance every derived part also carries in its split.json sidecar.
        conn.execute("CREATE TABLE IF NOT EXISTS item_fences ("
                     "item_id TEXT PRIMARY KEY, split_id TEXT NOT NULL, reason TEXT, created_at TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS item_children ("
                     "item_id TEXT NOT NULL, pid INTEGER NOT NULL, starttime INTEGER, boot_id TEXT, "
                     "argv0 TEXT, started_at TEXT NOT NULL, PRIMARY KEY (item_id, pid))")
        conn.execute("CREATE TABLE IF NOT EXISTS split_segments ("
                     "split_id TEXT NOT NULL, idx INTEGER NOT NULL, item_id TEXT NOT NULL, "
                     "source_item_id TEXT, source_sha256 TEXT NOT NULL, source_path TEXT, "
                     "start_s REAL NOT NULL, end_s REAL NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, "
                     "state TEXT NOT NULL DEFAULT 'held', submitted_as TEXT, created_at TEXT NOT NULL, "
                     "PRIMARY KEY (split_id, idx))")
        conn.execute("CREATE INDEX IF NOT EXISTS split_segments_item ON split_segments(item_id)")
        _local.conn = conn
        _local.guard = _ThreadGuard(conn)
    return conn


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def identify(path: Path) -> Optional[str]:
    """item_id for a file, hashing only when (size, mtime_ns) has changed."""
    try:
        st = path.stat()
    except OSError:
        return None
    conn = connect()
    row = conn.execute(
        "SELECT item_id FROM files_seen WHERE path=? AND size=? AND mtime_ns=?",
        (str(path), st.st_size, st.st_mtime_ns),
    ).fetchone()
    if row:
        return row["item_id"]

    digest = sha256_file(path)
    item_id = digest[:16]
    # Persist the FULL digest, not just the 16-char prefix. Storing only the
    # prefix meant upsert_item could not reuse it and re-hashed every brand-new
    # file a second time — measured 2x sha256 per file, which at 4.2 GB is
    # ~9 wasted seconds and 950 MB read twice for one recording.
    conn.execute(
        "INSERT INTO files_seen(path,size,mtime_ns,item_id,sha256) VALUES(?,?,?,?,?) "
        "ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime_ns=excluded.mtime_ns, "
        "item_id=excluded.item_id, sha256=excluded.sha256",
        (str(path), st.st_size, st.st_mtime_ns, item_id, digest),
    )
    return item_id


def cached_sha(path: Path) -> Optional[str]:
    """Full digest for a file, computing and backfilling it if the cache lacks one.

    Rows written before files_seen gained a sha256 column carry NULL, and
    identify() returns early on any cache hit — so a NULL would silently
    propagate as "no digest". That defeated the migration's content-dedup and
    made a re-run non-idempotent. Backfill instead of returning None.
    """
    try:
        st = path.stat()
    except OSError:
        return None
    conn = connect()
    row = conn.execute(
        "SELECT sha256 FROM files_seen WHERE path=? AND size=? AND mtime_ns=?",
        (str(path), st.st_size, st.st_mtime_ns),
    ).fetchone()
    if row and row["sha256"]:
        return row["sha256"]
    digest = sha256_file(path)
    conn.execute(
        "INSERT INTO files_seen(path,size,mtime_ns,item_id,sha256) VALUES(?,?,?,?,?) "
        "ON CONFLICT(path) DO UPDATE SET size=excluded.size, mtime_ns=excluded.mtime_ns, "
        "item_id=excluded.item_id, sha256=excluded.sha256",
        (str(path), st.st_size, st.st_mtime_ns, digest[:16], digest),
    )
    return digest


def upsert_item(path: Path, *, origin: str = "manual") -> Optional[str]:
    """Register a file as a pipeline item. Idempotent on content."""
    item_id = identify(path)
    if item_id is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    now = sentinel.utcnow()
    conn = connect()
    existing = conn.execute("SELECT item_id, path, state FROM items WHERE item_id=?", (item_id,)).fetchone()
    if existing:
        if _revive_source(conn, existing, path, now):
            return item_id
        # Same content seen at another path (moved, or a duplicate copy). Keep
        # the original state — reprocessing identical bytes is exactly what
        # content-addressing prevents. Only re-point `path` when the recorded
        # one is GONE: with two copies present, "track the newest path" makes
        # them fight and rewrites the row on every tick forever.
        # A source_missing row is the exception (HEYMA-54): a copy in archive/ (found by
        # `reconcile --rebuild`) is not something the worker can process, so re-pointing
        # would leave the row a loss that "has audio on disk": doctor would still say
        # "NO audio" and `wax skip` would refuse it. Only the inbox revives it, above.
        if (existing["path"] != str(path) and not Path(existing["path"]).exists()
                and existing["state"] != SOURCE_MISSING):
            conn.execute("UPDATE items SET path=?, updated_at=? WHERE item_id=?", (str(path), now, item_id))
        return item_id

    conn.execute(
        "INSERT INTO items(item_id,sha256,path,orig_name,bytes,origin,state,first_seen,updated_at) "
        "VALUES(?,?,?,?,?,?,'pending',?,?)",
        (item_id, _full_sha(path, item_id),
         str(path), path.name, st.st_size, origin, now, now),
    )
    record_transition("item", item_id, None, "pending", "discovered", f"origin={origin} path={path}")
    _emit_safe("file", "recorded", {
        "item_id": item_id, "orig_name": path.name, "bytes": st.st_size,
        "origin": origin, "path": str(path),
    }, ordering_key=item_id)
    return item_id


def _under_inbox(path: Path) -> bool:
    try:
        Path(path).resolve().relative_to(paths.INBOX.resolve())
        return True
    except (OSError, ValueError):
        return False


def path_holds_other_item(path: str, item_id: str) -> bool:
    """True when the file at `path` is KNOWN to be a different recording than `item_id`.

    A recorded path that exists proves nothing when a new file reused the name
    (`New Recording.m4a`): the ledger then holds two rows for one path, the worker
    reaches only the new one (identify() resolves the path to the new bytes), and
    the old row would stay `pending` unseen, the HEYMA-54 failure one level down.
    Cache-only by design: files_seen says which item the bytes at (path, size,
    mtime_ns) were hashed to, and that id must be ANOTHER row in `items`. No hit,
    or a stale cache entry, is "unknown", never "other": this never hashes a file
    (the sweep runs inside waxd's tick) and never guesses.
    """
    try:
        st = os.stat(path)
    except OSError:
        return False
    conn = connect()
    seen = conn.execute("SELECT item_id FROM files_seen WHERE path=? AND size=? AND mtime_ns=?",
                        (str(path), st.st_size, st.st_mtime_ns)).fetchone()
    if not seen or not seen["item_id"] or seen["item_id"] == item_id:
        return False
    return conn.execute("SELECT 1 FROM items WHERE item_id=?", (seen["item_id"],)).fetchone() is not None


def _restore_state(conn: sqlite3.Connection, item_id: str, state: str) -> Optional[str]:
    """Where a source-lost item resumes when its audio is back, or None if it was not lost.

    The state it left (`from_state` of its newest `source_missing` transition) is
    where it goes back to: a `pending` row restarts at archive, an `archived` or
    `transcribed` one resumes where process() would have. Also covers an
    acknowledged loss (`wax skip` on a source_missing row): the acknowledgement is
    reversible, so the bytes coming back must not leave it parked as `skipped`.
    """
    if state == SOURCE_MISSING:
        pass
    elif state == "skipped":
        last = conn.execute("SELECT cause_code FROM transitions WHERE machine='item' AND subject=? "
                            "ORDER BY seq DESC LIMIT 1", (item_id,)).fetchone()
        if not last or last["cause_code"] != SOURCE_ACKNOWLEDGED_CAUSE:
            return None
    else:
        return None
    row = conn.execute("SELECT from_state FROM transitions WHERE machine='item' AND subject=? "
                       "AND to_state=? ORDER BY seq DESC LIMIT 1", (item_id, SOURCE_MISSING)).fetchone()
    frm = row["from_state"] if row else None
    return frm if frm in WORK_STATES else "pending"


def _revive_source(conn: sqlite3.Connection, existing: sqlite3.Row, path: Path, now: str) -> bool:
    """The same bytes are back under inbox/: bring a source_missing row back to work.

    `reconcile_inbox` calls upsert_item for every inbox file every second, so
    putting the audio back is all an operator has to do. Only the inbox counts (a
    copy in archive/ or skipped/ is not something the worker can process), and a
    fenced item stays where `wax split` put it.
    """
    if existing["state"] not in (SOURCE_MISSING, "skipped") or not _under_inbox(path):
        return False
    restore = _restore_state(conn, existing["item_id"], existing["state"])
    if restore is None or fence_of(existing["item_id"]) is not None:
        return False
    conn.execute("UPDATE items SET path=?, updated_at=? WHERE item_id=?",
                 (str(path), now, existing["item_id"]))
    set_item_state(existing["item_id"], restore, cause=SOURCE_RESTORED_CAUSE,
                   evidence=f"path={path} was={existing['state']}")
    return True


def _full_sha(path: Path, item_id: str) -> str:
    """Full digest, preferring any cache over re-reading the file."""
    cached = cached_sha(path)
    if cached:
        return cached
    row = connect().execute("SELECT sha256 FROM items WHERE item_id=?", (item_id,)).fetchone()
    return row["sha256"] if row else sha256_file(path)


class Fenced(RuntimeError):
    """The item was fenced by `wax split`; whatever was about to be published is stale."""


def fence_of(item_id: Optional[str]) -> Optional[sqlite3.Row]:
    """The fence on this item, or None. Cheap enough for every commit point."""
    if not item_id:
        return None
    return connect().execute("SELECT * FROM item_fences WHERE item_id=?", (item_id,)).fetchone()


def guard_fence(item_id: Optional[str]) -> None:
    """Raise Fenced when `wax split` has halted this item. Called right before a publish."""
    row = fence_of(item_id)
    if row is not None:
        raise Fenced(f"item {item_id} was halted by split {row['split_id']}; refusing a stale write")


def set_item_state(item_id: str, to_state: str, *, cause: str = "", evidence: str = "") -> None:
    # The backstop of the split fence: a late worker (or any caller) cannot move a
    # fenced item. `wax split` itself writes causes that start with "split".
    if not cause.startswith("split"):
        guard_fence(item_id)
    conn = connect()
    row = conn.execute("SELECT state FROM items WHERE item_id=?", (item_id,)).fetchone()
    frm = row["state"] if row else None
    if frm == to_state:
        return
    conn.execute("UPDATE items SET state=?, updated_at=? WHERE item_id=?",
                 (to_state, sentinel.utcnow(), item_id))
    record_transition("item", item_id, frm, to_state, cause, evidence)
    ent_act = _ITEM_EVENTS.get(to_state)
    if ent_act:
        _emit_safe(ent_act[0], ent_act[1], {
            "item_id": item_id, "from_state": frm, "to_state": to_state,
            "cause_code": cause, "evidence": evidence,
        }, ordering_key=item_id)


# ---------------------------------------------------------------- meta ----

def generation() -> int:
    row = connect().execute("SELECT v FROM meta WHERE k='generation'").fetchone()
    return int(row["v"]) if row else 0


def meta_get(key: str, default: Optional[str] = None) -> Optional[str]:
    """One value from the ledger's key/value `meta` table, or `default`."""
    row = connect().execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default


def meta_set(key: str, value: str) -> None:
    """Upsert one `meta` value. Durable, so cadence survives a waxd restart."""
    connect().execute("INSERT INTO meta(k,v) VALUES(?,?) "
                      "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))


def bump_generation() -> int:
    conn = connect()
    g = generation() + 1
    conn.execute("INSERT INTO meta(k,v) VALUES('generation',?) "
                 "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (str(g),))
    return g


def record_transition(machine: str, subject: Optional[str], from_state: Optional[str],
                      to_state: str, cause_code: str = "", evidence: str = "") -> None:
    connect().execute(
        "INSERT INTO transitions(machine,subject,from_state,to_state,cause_code,evidence,at,generation) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (machine, subject, from_state, to_state, cause_code or None, evidence or None,
         sentinel.utcnow(), generation()),
    )


def last_state(machine: str, subject: Optional[str] = None) -> Optional[str]:
    conn = connect()
    if subject is None:
        row = conn.execute(
            "SELECT to_state FROM transitions WHERE machine=? ORDER BY seq DESC LIMIT 1", (machine,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT to_state FROM transitions WHERE machine=? AND subject=? ORDER BY seq DESC LIMIT 1",
            (machine, subject),
        ).fetchone()
    return row["to_state"] if row else None


def note_machine(machine: str, snap: dict[str, Any]) -> bool:
    """Record a machine transition if its state actually changed. True if logged."""
    to_state = snap.get("state")
    if not to_state:
        return False
    frm = last_state(machine)
    if frm == to_state:
        return False
    gen = bump_generation()
    record_transition(machine, None, frm, to_state,
                      snap.get("cause_code") or "", snap.get("evidence") or "")
    _emit_safe("status", "updated", {
        "machine": machine, "from": frm, "to": to_state,
        "cause_code": snap.get("cause_code"), "evidence": snap.get("evidence"),
        "generation": gen, "pending": snap.get("pending"),
    })
    return True


def _emit_safe(entity: str, action: str, data: dict[str, Any], **kw: Any) -> None:
    """Queue a Bloodbank event. Publishing is fail-open by design: a bus
    problem must never break recording or corrupt the ledger."""
    try:
        from . import events
        events.emit(entity, action, data, **kw)
    except Exception:  # noqa: BLE001
        pass


# Which item transition maps to which Bloodbank event.
_ITEM_EVENTS = {
    "pending": ("file", "recorded"),
    "archived": ("file", "sent"),
    "complete": ("file", "closed"),
    "suspect": ("transcription", "failed"),
    "failed": ("transcription", "failed"),
}


# --------------------------------------------------------- reconciliation ----

def _mid_publication(path: Path) -> bool:
    """True while watch-folder intake has published this exact inode but not registered it.

    Watch intake writes a `watch-publishing:*` intent (names + staging inode)
    before the visible rename and deletes it in the transaction that mints the
    item. Minting it here inside that window left a row that outlived a crash
    or lease rejection (the file is then hidden), so the source never imported
    again. Read per file, after the file was listed: an absent intent means
    the item row already exists.
    """
    try:
        st = path.stat()
    except OSError:
        return False
    for row in connect().execute("SELECT v FROM meta WHERE k LIKE 'watch-publishing:%'"):
        try:
            value = json.loads(row["v"])
            if path.name in value["names"] and list(value["identity"]) == [st.st_dev, st.st_ino]:
                return True
        except (ValueError, TypeError, KeyError):
            continue
    return False


def reconcile_inbox(origin: str = "manual") -> dict[str, Any]:
    """Mint ledger rows for anything sitting in the inbox.

    This is the INBOX IS INBOX guarantee: a file dropped in by hand, by
    Syncthing, by a script, or by Wax itself is all the same thing — an item.
    """
    from . import state as state_mod

    minted, present = [], []
    for p in state_mod.inbox_items():
        if _mid_publication(p):
            continue  # watch-folder intake registers it, or hides it on rejection
        item_id = upsert_item(p, origin=origin)
        if item_id is None:
            continue
        present.append(item_id)
        row = connect().execute(
            "SELECT first_seen, updated_at FROM items WHERE item_id=?", (item_id,)
        ).fetchone()
        if row and row["first_seen"] == row["updated_at"]:
            minted.append(item_id)

    return {"present": len(present), "minted": len(minted), "item_ids": present}


def counts(live_only: bool = False) -> dict[str, int]:
    """Item states by count. `live_only` drops rows whose file is gone.

    Both views are legitimate and they answer different questions, so callers
    must pick deliberately. The unfiltered view is the HISTORICAL record — it
    includes items whose audio now exists only in S3, which is the normal end
    state for an archived recording and must not read as data loss. It ALSO
    includes `source_missing` rows (HEYMA-54): audio that is gone and, for the
    ones with no verified backup, nowhere else Wax can see. A gone row is not
    automatically safe; gone_breakdown() says which kind each one is. The live
    view is the only one comparable to inbox/queue counts, which are derived
    from disk: 3 rows still pointing under the retired /home/delorenj/audio/
    root pinned items.pending at 2 forever while inbox.pending and queue.total
    were 0, and every human reading that pair concluded the wrong thing.

    Filtering costs one stat() per row — measured 0.139 ms for all 206 rows via
    os.path.exists (Path.exists is 3.5x that), which is affordable at waxd's
    1 Hz tick.
    """
    conn = connect()
    if not live_only:
        out = {r["state"]: r["n"] for r in
               conn.execute("SELECT state, COUNT(*) AS n FROM items GROUP BY state")}
    else:
        out = {}
        for row in conn.execute("SELECT state, path FROM items"):
            if not os.path.exists(row["path"]):
                continue
            out[row["state"]] = out.get(row["state"], 0) + 1
    out["total"] = sum(out.values())
    return out


def gone_breakdown() -> dict[str, int]:
    """Rows whose file is gone, by what is left of the recording.

    `in_s3`: a verified S3 backup exists (the normal end state of an archived
    recording). `source_missing`: the sweep wrote the row off (see
    SOURCE_MISSING; `source_missing_rows()` says which of those have a backup).
    `no_copy`: gone, no verified backup, and a state the sweep WILL write off
    (WORK_STATES, or failed/suspect with no copy) but has not yet (it needs two
    looks and a grace). `acknowledged`: a loss `wax skip` accepted (state
    `skipped`, cause source_missing_acknowledged): never swept again, so it must
    not read as "waiting to be swept". `other`: gone with no verified backup in a
    state the sweep does not track at all. One stat() per row, like
    counts(live_only=True).
    """
    conn = connect()
    backed = {r["item_id"] for r in
              conn.execute("SELECT DISTINCT item_id FROM backups WHERE verified_at IS NOT NULL")}
    out = {"in_s3": 0, "source_missing": 0, "no_copy": 0, "acknowledged": 0, "other": 0}
    sweepable = WORK_STATES + SWEEP_TERMINAL_STATES
    for row in conn.execute("SELECT item_id, state, path FROM items"):
        if os.path.exists(row["path"]):
            continue
        if row["state"] == SOURCE_MISSING:
            out["source_missing"] += 1
        elif row["item_id"] in backed:
            out["in_s3"] += 1
        elif row["state"] in sweepable:
            out["no_copy"] += 1
        elif row["state"] == "skipped" and _last_cause(conn, row["item_id"]) == SOURCE_ACKNOWLEDGED_CAUSE:
            out["acknowledged"] += 1
        else:
            out["other"] += 1
    return out


def _last_cause(conn: sqlite3.Connection, item_id: str) -> Optional[str]:
    row = conn.execute("SELECT cause_code FROM transitions WHERE machine='item' AND subject=? "
                       "ORDER BY seq DESC LIMIT 1", (item_id,)).fetchone()
    return row["cause_code"] if row else None


def source_missing_rows() -> list[dict[str, Any]]:
    """Every `source_missing` item with the facts of the transition that wrote it off.

    Each row: item_id, orig_name, path, bytes, cause_code (source_missing = no
    verified backup, source_in_s3_only = restorable), evidence, previous_state
    (where it resumes when the audio is back), at. Newest write-off first.
    """
    conn = connect()
    items = conn.execute("SELECT item_id, orig_name, path, bytes, updated_at FROM items "
                         "WHERE state=?", (SOURCE_MISSING,)).fetchall()
    if not items:
        return []
    last: dict[str, sqlite3.Row] = {}
    for t in conn.execute("SELECT subject, cause_code, evidence, from_state, at FROM transitions "
                          "WHERE machine='item' AND to_state=? ORDER BY seq", (SOURCE_MISSING,)):
        last[t["subject"]] = t
    out = []
    for r in items:
        t = last.get(r["item_id"])
        out.append({
            "item_id": r["item_id"],
            "orig_name": r["orig_name"] or Path(r["path"]).name,
            "path": r["path"],
            "bytes": r["bytes"] or 0,
            "cause_code": (t["cause_code"] if t else None) or SOURCE_MISSING_CAUSE_LOST,
            "evidence": (t["evidence"] if t else None) or "",
            "previous_state": (t["from_state"] if t else None) or "pending",
            "at": (t["at"] if t else None) or r["updated_at"],
        })
    out.sort(key=lambda r: (str(r["at"] or ""), r["item_id"]), reverse=True)
    return out


def source_missing_summary(now: Optional[float] = None) -> dict[str, Any]:
    """The status/doctor tally of source_missing rows.

    `lost`: no verified backup (data at risk); `restorable`: a verified S3 copy
    exists. `fresh`: lost rows written off less than SOURCE_MISSING_FRESH_S ago;
    only those hold `wax status` unhealthy. Cheap when there are none (one
    indexed COUNT), because enrich() runs on waxd's 1 Hz tick.
    """
    out = {"count": 0, "lost": 0, "restorable": 0, "fresh": 0, "lost_bytes": 0, "newest_at": None}
    conn = connect()
    if not conn.execute("SELECT 1 FROM items WHERE state=? LIMIT 1", (SOURCE_MISSING,)).fetchone():
        return out
    clock = time.time() if now is None else now
    for r in source_missing_rows():
        out["count"] += 1
        if r["cause_code"] == SOURCE_MISSING_CAUSE_IN_S3:
            out["restorable"] += 1
            continue
        out["lost"] += 1
        out["lost_bytes"] += int(r["bytes"] or 0)
        stamp = _utc_epoch(r["at"])
        if stamp is not None and clock - stamp < SOURCE_MISSING_FRESH_S:
            out["fresh"] += 1
        if out["newest_at"] is None or str(r["at"]) > str(out["newest_at"]):
            out["newest_at"] = r["at"]
    return out


def item_enrichment(item_id: str) -> Optional[dict[str, Any]]:
    """One item's enrichment status, read-only: the read behind `wax --json items --id`.

    The authority for "every enrichment pass is done" is the `completions` row
    finalize() writes once every planned pass is completed or skipped at the
    plan's version; a completed plan is history, so the newest row is the one
    reported. `items.state == 'complete'` also counts, for items finished before
    completions existed. `exhausted` names the passes the retry sweep gave up on
    (exhausted_at set, and not since completed or skipped): they will not finish without a human, so a caller waiting
    for completion should stop waiting on them. Returns None for an unknown item.
    The pilot harvest worker polls this before it runs `px harvest`.
    """
    conn = connect()
    item = conn.execute("SELECT item_id, state FROM items WHERE item_id=?", (item_id,)).fetchone()
    if item is None:
        return None
    done = conn.execute("SELECT plan_id, event_id, created_at FROM completions WHERE item_id=? "
                        "ORDER BY created_at DESC LIMIT 1", (item_id,)).fetchone()
    plan = conn.execute("SELECT plan_id FROM processing_plans WHERE item_id=?", (item_id,)).fetchone()
    rows = conn.execute("SELECT ep_slug, state, version, attempt, updated_at, reason_code, exhausted_at "
                        "FROM passes WHERE item_id=? ORDER BY ep_slug", (item_id,)).fetchall()
    return {
        "item_id": item["item_id"],
        "state": item["state"],
        "enrichment_complete": done is not None or item["state"] == "complete",
        "completion": dict(done) if done else None,
        "plan_id": plan["plan_id"] if plan else None,
        # Why a failed/suspect item is stuck: its newest transition. None otherwise.
        "error": (describe_failure(item_id) or None) if item["state"] in ("failed", "suspect") else None,
        # a pass that later completed or was skipped keeps its old exhausted_at; it is not stuck
        "exhausted": [r["ep_slug"] for r in rows
                      if r["exhausted_at"] and r["state"] not in ("completed", "skipped")],
        "passes": [{k: r[k] for k in ("ep_slug", "state", "version", "attempt", "updated_at", "reason_code")}
                   for r in rows],
    }


def inbox_counts() -> dict[str, int]:
    """Ledger states for files physically present in the live inbox.

    The buckets sum to ``total``: ``waiting`` (the worker will pick it up, which
    includes a file the ledger has not minted a row for yet, because
    worker.next_item() treats that as pending), ``failed`` (failed or suspect:
    the worker will NOT touch it, a human must), and ``parked`` (everything
    else, e.g. a completed duplicate about to be moved out). ``actionable`` is
    the deprecated name for ``waiting``; the tray and failures.py still read it.
    """
    from . import state as state_mod
    paths_now = [str(path) for path in state_mod.inbox_items()]
    out = {"total": len(paths_now), "waiting": 0, "failed": 0, "parked": 0,
           "known": 0, "actionable": 0}
    if not paths_now:
        return out
    placeholders = ",".join("?" for _ in paths_now)
    rows = connect().execute(
        f"SELECT state,COUNT(*) AS n FROM items WHERE path IN ({placeholders}) GROUP BY state",
        paths_now,
    ).fetchall()
    by_state = {row["state"]: row["n"] for row in rows}
    known = sum(by_state.values())
    failed = sum(by_state.get(state, 0) for state in ("failed", "suspect"))
    waiting = (sum(by_state.get(state, 0) for state in ("pending", "archived", "transcribed"))
               + (out["total"] - known))
    out.update(waiting=waiting, actionable=waiting, failed=failed, known=known,
               parked=max(0, out["total"] - waiting - failed))
    return out


# -------------------------------------------------------- failed inbox items ----
#
# ONE definition of "an item that needs a human". `wax status`, the tray's
# snapshot, `wax queue`, `wax drain` and the failure rows all read it, so no
# surface can call a failed item "queued" or leave out why it failed.


def describe_failure(item_id: str) -> dict[str, Any]:
    """Why an item is failed or suspect: its newest ITEM transition, as
    {cause_code, evidence, at}. Empty dict when the ledger holds no transition.

    machine='item' matters: the `transcript` machine (prune/restore) also uses
    the item id as its subject, and a newer `pruned` row must never be read as
    the reason an item failed."""
    row = connect().execute(
        "SELECT cause_code,evidence,at FROM transitions WHERE machine='item' AND subject=? "
        "ORDER BY seq DESC LIMIT 1", (item_id,)).fetchone()
    return dict(row) if row else {}


# A failed item with one of these causes has NO verified S3 backup: the worker
# stopped before transcription. `wax retry` re-archives it; `wax skip` would
# only move the one copy (it says so), so it is not offered as the next step.
DURABILITY_CAUSES = ("archive_failed", "s3_reverify_failed")


def next_step(item_id: Optional[str], cause: Optional[str] = None) -> str:
    """The operator verbs for a failed/suspect item: one definition for status,
    queue, drain, items --id, doctor, the notification and the ledger evidence."""
    if not item_id:
        return "wax queue"
    if cause in (SOURCE_MISSING_CAUSE_LOST, SOURCE_MISSING_CAUSE_IN_S3):
        return source_missing_next_step(item_id)
    if cause in DURABILITY_CAUSES:
        return f"wax retry {item_id} (re-archives: no verified backup yet, so do not skip it)"
    return f"wax retry {item_id} | wax skip {item_id}"


def source_missing_next_step(item_id: str) -> str:
    """What an operator can do about a source_missing item: one wording for every surface."""
    return (f"put the same file back in inbox/ to revive {item_id}; "
            f"or wax skip {item_id} to acknowledge the loss")


def first_line(text: Any, width: int = 160) -> str:
    head = str(text or "").strip().split("\n", 1)[0].strip()
    return head if len(head) <= width else head[:width - 1] + "\u2026"


FAILED_SHOWN = 5  # rows attached to the status snapshot; the rest are counted


def failed_inbox_items() -> list[dict[str, Any]]:
    """Failed or suspect items whose audio is in the live inbox (any depth, the
    same walk the worker uses), newest failure first.

    Each row: item_id, orig_name, state, path, cause_code, evidence (first line
    only), at. Rows for failed items whose audio is gone are history, not
    something a human can act on, so they are not here.
    """
    from . import state as state_mod
    paths_now = [str(path) for path in state_mod.inbox_items()]
    if not paths_now:
        return []
    conn = connect()
    placeholders = ",".join("?" for _ in paths_now)
    rows = conn.execute(
        "SELECT item_id,orig_name,path,state,updated_at FROM items "
        f"WHERE state IN ('failed','suspect') AND path IN ({placeholders})",
        paths_now).fetchall()
    out = []
    for row in rows:
        why = describe_failure(row["item_id"])
        out.append({
            "item_id": row["item_id"],
            "orig_name": row["orig_name"] or Path(row["path"]).name,
            "state": row["state"],
            "path": row["path"],
            "cause_code": why.get("cause_code") or "unknown",
            "evidence": first_line(why.get("evidence")),
            "at": why.get("at") or row["updated_at"],
        })
    out.sort(key=lambda r: (str(r["at"] or ""), r["item_id"]), reverse=True)
    return out


def group_failures(failed: list[dict[str, Any]]) -> str:
    """'3 failed: 3x transcribe_failed' (or '4 failed: 3x a, 1x b')."""
    causes: dict[str, int] = {}
    for row in failed:
        causes[row["cause_code"]] = causes.get(row["cause_code"], 0) + 1
    ordered = sorted(causes.items(), key=lambda kv: (-kv[1], kv[0]))
    return f"{len(failed)} failed: " + ", ".join(f"{n}x {cause}" for cause, n in ordered)


# ------------------------------------------------------------ silent audio ----
#
# A silent recording is a SOURCE problem (a muted Voice Memos input, a dead mic),
# not an ASR problem and not an item failure: the worker measures the level before
# ASR (sanity.audio_levels) and parks hard silence as `junk_silent`. These helpers
# make that visible: `wax status`, the state.json mirror and waxd's `source_silent`
# condition all read the same facts, keyed on the measured level, never on a name.

SILENT_RECENT_H = 24      # how far back "recent" silent recordings look
SILENT_SOURCE_MIN = 2     # silent recordings in a row from one source before it is a condition
SILENT_SHOWN = 5


def record_audio_levels(item_id: str, levels: Optional[dict[str, Any]]) -> None:
    """Remember the measured level on the item. A None measurement (fail open) is not recorded."""
    if not levels or levels.get("mean_db") is None:
        return
    connect().execute("UPDATE items SET audio_mean_db=?, audio_max_db=? WHERE item_id=?",
                      (levels["mean_db"], levels.get("max_db"), item_id))


def record_audio_gain(item_id: str, gain_db: Optional[float]) -> None:
    """Remember that this item was transcribed from a +gain_db copy (quiet speech, not silence)."""
    connect().execute("UPDATE items SET audio_gain_db=? WHERE item_id=?", (gain_db, item_id))


def audio_gain(item_id: str) -> Optional[float]:
    """The gain an item's audio needs to be heard (quiet speech), or None for normal audio."""
    try:
        row = connect().execute("SELECT audio_gain_db FROM items WHERE item_id=?", (item_id,)).fetchone()
    except sqlite3.Error:
        return None
    return row["audio_gain_db"] if row else None


def record_wax_body(item_id: str, digest: str) -> None:
    """Remember the sha256 of the transcript body Wax just wrote (ASR render or a pass's body_replace)."""
    connect().execute("UPDATE transcripts SET wax_body_sha256=? WHERE item_id=?", (digest, item_id))


def wax_body_digests(item_id: str) -> set[str]:
    """Transcript body digests Wax wrote itself and can vouch for: not a human edit.

    The ASR render (`body_sha256`) and the body Wax last wrote (`wax_body_sha256`).
    A body-rebuilding pass (diarization re-rendering from the timed ASR) may replace
    either; anything else is a human's text. passes._apply_result advances
    `wax_body_sha256` only when the body a pass replaced was itself vouched for, so a
    pass that edits around a human's paragraph never launders it. Rows older than the
    column (2026-12-17) vouch only for the ASR render: transcript snapshots do not
    record the body a pass started from, so they cannot prove it.
    """
    try:
        row = connect().execute(
            "SELECT body_sha256, wax_body_sha256 FROM transcripts WHERE item_id=?", (item_id,)).fetchone()
    except sqlite3.Error:
        return set()
    if not row:
        return set()
    return {d for d in (row["body_sha256"], row["wax_body_sha256"]) if d}


def source_of(origin: Optional[str], name: Optional[str]) -> str:
    """The intake source of an item: its origin, with Telnyx calls split out of the shared inbox."""
    if str(name or "").lower().startswith("telnyx-"):
        return "telnyx"
    return str(origin or "unknown")


def silent_items(hours: float = SILENT_RECENT_H) -> list[dict[str, Any]]:
    """Recordings parked as silent (`junk_silent`, still parked) in the last `hours`, newest first.

    "Still parked" is the item's NEWEST item transition being the silent park (or a re-dropped copy
    of it), so an item released with `wax retry` and later skipped by hand is not reported as silent.
    """
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")
    rows = connect().execute(
        "SELECT i.item_id,i.orig_name,i.origin,i.audio_mean_db,i.audio_max_db,i.duration_s,i.path,"
        "MAX(t.at) AS at FROM items i JOIN transitions t "
        "ON t.machine='item' AND t.subject=i.item_id AND t.cause_code='junk_silent' "
        "WHERE i.state='skipped' AND t.at>=? "
        "AND (SELECT l.cause_code FROM transitions l WHERE l.machine='item' AND l.subject=i.item_id "
        "     ORDER BY l.seq DESC LIMIT 1) IN ('junk_silent','junk_redropped') "
        "GROUP BY i.item_id ORDER BY at DESC", (cutoff,)).fetchall()
    return [{
        "item_id": r["item_id"], "orig_name": r["orig_name"] or Path(r["path"]).name,
        "source": source_of(r["origin"], r["orig_name"]), "mean_db": r["audio_mean_db"],
        "max_db": r["audio_max_db"], "duration_s": r["duration_s"], "at": r["at"],
    } for r in rows]


def silent_sources(hours: float = SILENT_RECENT_H, minimum: int = SILENT_SOURCE_MIN) -> list[dict[str, Any]]:
    """Sources whose newest measured recordings are silent: >= `minimum` silent in a row within
    `hours`, ended by nothing audible. The next audible item from the source clears it."""
    from datetime import datetime, timedelta, timezone
    from . import sanity
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")
    rows = connect().execute(
        "SELECT item_id,orig_name,origin,audio_mean_db,audio_max_db,audio_gain_db,first_seen FROM items "
        "WHERE audio_mean_db IS NOT NULL AND first_seen>=? ORDER BY first_seen ASC, rowid ASC",
        (cutoff,)).fetchall()
    streaks: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        # Quiet speech (transcribed from a gained copy) is not silence: it ends the run too.
        silent = (r["audio_gain_db"] is None and r["audio_mean_db"] <= sanity.SILENT_MEAN_DB
                  and (r["audio_max_db"] is None or r["audio_max_db"] <= sanity.SILENT_MAX_DB))
        key = source_of(r["origin"], r["orig_name"])
        streak = streaks.setdefault(key, [])
        if silent:
            streak.append({"item_id": r["item_id"], "orig_name": r["orig_name"], "at": r["first_seen"]})
        else:
            streak.clear()      # an audible item from this source ends the run
    return [{"source": key, "count": len(rows_), "names": [x["orig_name"] for x in rows_][-3:],
             "last_at": rows_[-1]["at"]}
            for key, rows_ in sorted(streaks.items()) if len(rows_) >= minimum]


def quiet_items(hours: float = SILENT_RECENT_H) -> list[dict[str, Any]]:
    """Recordings transcribed from a gained copy (quiet input) first seen in the last `hours`."""
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(
        timespec="milliseconds").replace("+00:00", "Z")
    rows = connect().execute(
        "SELECT item_id,orig_name,origin,path,audio_mean_db,audio_gain_db,first_seen FROM items "
        "WHERE audio_gain_db IS NOT NULL AND first_seen>=? ORDER BY first_seen DESC", (cutoff,)).fetchall()
    return [{"item_id": r["item_id"], "orig_name": r["orig_name"] or Path(r["path"]).name,
             "source": source_of(r["origin"], r["orig_name"]), "mean_db": r["audio_mean_db"],
             "gain_db": r["audio_gain_db"], "at": r["first_seen"]} for r in rows]


def silent_health() -> dict[str, Any]:
    """The snapshot block: {count, recent: [...], sources: [...], quiet: {...}}; lists are bounded.

    `quiet` is input that was too low but held speech: transcribed with gain, still a device
    level to fix, so it is reported (a warning), never parked."""
    recent = silent_items()
    quiet = quiet_items()
    by_source: dict[str, int] = {}
    for q in quiet:
        by_source[q["source"]] = by_source.get(q["source"], 0) + 1
    return {"count": len(recent), "recent": recent[:SILENT_SHOWN],
            "more": max(0, len(recent) - SILENT_SHOWN), "sources": silent_sources(),
            "quiet": {"count": len(quiet), "recent": quiet[:SILENT_SHOWN],
                      "sources": [{"source": k, "count": v} for k, v in sorted(by_source.items())]}}


# ------------------------------------------------------------ stage health ----
#
# Item state answers "did the file get through the pipeline"; it says nothing
# about whether the value-producing sub-stages actually produced value. Both
# outages of 2026-08 (a deleted Ollama model, a deleted whisperlivekit subtree)
# degraded by returning EMPTY rather than failing, so every item still reached
# `complete` and every human-facing surface stayed green for a week. These
# helpers give the snapshot somewhere to put that.


def _enabled_pass_versions() -> dict[str, int]:
    """{slug: version} for currently-ENABLED passes, from the YAML registry.

    Imported lazily: passes.py imports this module at module scope, so a
    top-level `from . import passes` is a genuine cycle.

    Not cached. registry() measures 1.46 ms per load (6 YAML files); at the 1 Hz
    waxd tick that is ~0.15% of a core, cheap enough to prefer freshness over a
    cache that could pin a stale version across an EP version bump — and clearing
    stale-version failures is precisely what the version gate below exists for.
    """
    from . import passes
    return {slug: int(ep.get("version") or 1)
            for slug, ep in passes.registry().items() if ep.get("enabled")}


def _current_pass_gate() -> tuple[str, list[Any]]:
    """SQL predicate + params matching pass rows of enabled passes AT their
    currently-registered version, and the empty predicate when none qualify.

    The version half is load-bearing: bumping an EP's version is how a fixed
    pass is declared different from the one that failed, so a v1 failure must
    stop counting the moment the registry says v2 — otherwise the 11 title-slug
    failures from the dead-model outage stay red forever and the signal is dead.

    No MAX(attempt) subquery is needed: passes' PRIMARY KEY is (item_id,
    ep_slug), so the single stored row per pair IS the latest attempt.
    """
    try:
        versions = _enabled_pass_versions()
    except Exception as exc:  # noqa: BLE001 - registry trouble must not blind status
        log.warning("pass registry unreadable, pass health suppressed: %s: %s",
                    type(exc).__name__, exc)
        return "0", []
    if not versions:
        return "0", []
    params: list[Any] = []
    for slug, version in sorted(versions.items()):
        params.extend((slug, version))
    return "(" + " OR ".join("(ep_slug=? AND version=?)" for _ in versions) + ")", params


# A document whose file is gone (trashed by hygiene, or vanished) can never be
# re-driven, so its failed pass rows are history, not a live failure. The key
# arithmetic mirrors documents.doc_key: `doc-<sha16>@<binding>`, bare when
# unbound. Spelled out in SQL (documents imports this module).
_VANISHED_DOC_KEYS = (
    "SELECT CASE WHEN binding_id='' THEN doc_id ELSE doc_id||'@'||binding_id END "
    "FROM documents WHERE state IN ('trashed','gone')")

# A failed document whose note was since rewritten and processed again under a
# newer identity (same binding, same path) is superseded. Content-addressed ids
# mean the old row can never be re-driven, so its failure is history as well.
# Typical case: a manual `wax documents run` that failed, then succeeded on a
# later try after the note's bytes changed.
_SUPERSEDED_DOC_KEYS = (
    "SELECT CASE WHEN d.binding_id='' THEN d.doc_id ELSE d.doc_id||'@'||d.binding_id END "
    "FROM documents d WHERE d.state='failed' AND EXISTS ("
    "SELECT 1 FROM documents n WHERE n.binding_id=d.binding_id AND n.path=d.path "
    "AND n.state='processed' AND n.first_seen > d.first_seen)")


# An item whose note `wax transcripts prune` moved to the vault trash can never
# run a pass again (passes.md_for finds no file), so its failed pass rows are
# history too. Restoring the note clears pruned_at and they count again.
_PRUNED_ITEMS = "SELECT item_id FROM transcripts WHERE pruned_at IS NOT NULL"


def failed_pass_rows() -> list[sqlite3.Row]:
    """(item_id, ep_slug) of every failure `wax status` counts: the latest
    attempt of a current, enabled pass, minus vanished/superseded documents and
    pruned notes. The sweeps select from this same set, so a status line never
    names a failure that `wax ep sweep` cannot see."""
    gate, params = _current_pass_gate()
    return connect().execute(
        "SELECT DISTINCT item_id, ep_slug FROM passes "
        f"WHERE state='failed' AND {gate} AND item_id NOT IN ({_VANISHED_DOC_KEYS}) "
        f"AND item_id NOT IN ({_SUPERSEDED_DOC_KEYS}) AND item_id NOT IN ({_PRUNED_ITEMS})",
        params,
    ).fetchall()


def passes_failed() -> dict[str, Any]:
    """Distinct items whose latest attempt of a current, enabled pass failed.

    Document keys whose file is trashed or gone are excluded: nothing can fix
    them, and a phantom failure here keeps `wax status` red forever.
    """
    rows = failed_pass_rows()
    return {
        "failed": len({row["item_id"] for row in rows}),
        "slugs": sorted({row["ep_slug"] for row in rows}),
    }


def diarization_health() -> dict[str, Any]:
    """Whether the newest transcripts came back with speakers attached."""
    if os.environ.get("WAX_DIARIZATION", "").lower() in _DIARIZATION_OFF:
        return {"degraded": False, "recent_undiarized": 0}
    rows = connect().execute(
        "SELECT t.item_id,t.diarized,p.state AS pass_state FROM transcripts t "
        "LEFT JOIN passes p ON p.item_id=t.item_id AND p.ep_slug='diarization' "
        "ORDER BY t.created_at DESC LIMIT ?", (DIARIZATION_SAMPLE,),
    ).fetchall()
    rows = [row for row in rows if row["pass_state"] != "skipped"]
    # NULL counts as undiarized: it means no diarization evidence was recorded,
    # which is the same operational fact as a 0. (Only 4 such rows exist, all
    # from 2026-07-25 before transcribe_adapter started writing the column, and
    # created_at ordering keeps them out of the newest-5 window from now on.)
    undiarized = sum(1 for row in rows if not row["diarized"])
    return {
        # A short ledger must not read as degraded — with fewer than
        # DIARIZATION_SAMPLE transcripts there is no run to judge.
        "degraded": len(rows) == DIARIZATION_SAMPLE and undiarized == DIARIZATION_SAMPLE,
        "recent_undiarized": undiarized,
    }


TRANSCRIPTION_SAMPLE = 5         # newest recordings judged (junk/skipped excluded)
TRANSCRIPTION_RUN = 3            # this many newest in a row that failed = degraded
TRANSCRIPTION_MIN_AGE_S = 300.0  # ...once the oldest of them has been failed this long


def _utc_epoch(text: Any) -> Optional[float]:
    from datetime import datetime, timezone
    try:
        when = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()


def transcription_health(now: Optional[float] = None) -> dict[str, Any]:
    """Whether the newest recordings are coming out the other end as transcripts.

    The outcome-rate twin of diarization_health(): item state alone says "this
    one failed", never "everything lately is failing". Looks at the newest
    TRANSCRIPTION_SAMPLE items by first_seen, leaving out `skipped` (junk, silent
    audio, call policy and operator skips are decisions, not transcription
    outcomes). Degraded when the newest TRANSCRIPTION_RUN of them are ALL
    failed/suspect and the oldest of those has been failed for TRANSCRIPTION_MIN_AGE_S,
    so three quick failures of one batch do not flash red before anyone can look.
    Keyed on item state for every source and every cause, never on a name.
    """
    rows = connect().execute(
        "SELECT item_id,orig_name,path,state,updated_at FROM items WHERE state!='skipped' "
        "ORDER BY first_seen DESC, rowid DESC LIMIT ?", (TRANSCRIPTION_SAMPLE,)).fetchall()
    failed_rows = [r for r in rows if r["state"] in ("failed", "suspect")]
    newest = rows[:TRANSCRIPTION_RUN]
    run_failed = len(newest) == TRANSCRIPTION_RUN and all(r["state"] in ("failed", "suspect") for r in newest)
    oldest_age = None
    if run_failed:
        stamps = [t for t in (_utc_epoch(r["updated_at"]) for r in newest) if t is not None]
        if stamps:
            oldest_age = (time.time() if now is None else now) - min(stamps)
    degraded = bool(run_failed and oldest_age is not None and oldest_age >= TRANSCRIPTION_MIN_AGE_S)
    return {
        "degraded": degraded,
        "sample": len(rows),
        "recent_failed": len(failed_rows),
        "newest_failed": [
            {"item_id": r["item_id"], "orig_name": r["orig_name"] or Path(r["path"]).name,
             "cause_code": describe_failure(r["item_id"]).get("cause_code") or "unknown"}
            for r in newest if r["state"] in ("failed", "suspect")],
    }


def _age_cutoff(min_age_s: float) -> str:
    """ISO-8601 'Z' timestamp (the format `passes.updated_at` is stored in) `min_age_s` ago."""
    from datetime import datetime, timedelta, timezone
    when = datetime.now(timezone.utc) - timedelta(seconds=max(0.0, float(min_age_s or 0.0)))
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


# A pass that found the shared GPU full (gpu.GPU_BUSY) gets this many attempts
# on top of the normal bound: at the scheduled sweep's 15-minute spacing, about a
# day. A render queue held ~10 GiB for three hours on 2026-12-17 and a 3-attempt
# budget runs out in half an hour.
GPU_BUSY_EXTRA_ATTEMPTS = 93


def failed_passes_for_sweep(max_attempts: int, min_age_s: float = 0.0) -> list[tuple[str, str, int]]:
    """Stranded failed passes worth re-driving, as (item_id, slug, next_attempt).

    The third element is the attempt number the caller should hand to
    `passes.run(...)` — i.e. the recorded attempt PLUS ONE, matching how
    run_auto numbers a retry. Passing back the recorded attempt would overwrite
    the failure row in place and lose the count that bounds this sweep.

    Deliberately NOT gated on version, unlike passes_failed(): a version bump
    means the definition changed, which is the strongest possible reason to run
    it again. Gated on `enabled` so a retired pass is never resurrected, and
    joined to transcripts because a pass has nothing to operate on until the
    markdown exists.

    `min_age_s` is the minimum spacing between attempts: a row whose last
    attempt is younger than that is not a candidate yet. The scheduled sweep
    passes WAX_SWEEP_INTERVAL_S so a provider outage cannot spend a pass's whole
    budget in the seconds after its first failure; the on-demand `wax ep sweep`
    leaves it 0 (an operator asking for a retry now means now).
    """
    try:
        slugs = sorted(_enabled_pass_versions())
    except Exception as exc:  # noqa: BLE001
        log.warning("pass registry unreadable, sweep found nothing: %s: %s",
                    type(exc).__name__, exc)
        return []
    if not slugs:
        return []
    placeholders = ",".join("?" for _ in slugs)
    # `dependency_failed` is exempt from the attempt bound: the pass itself never
    # ran, so there is no provider to stop hammering, and the gate is lifted by
    # a DIFFERENT pass succeeding. Now that a gated pass records real attempts, a
    # bounded row would age out together with its exhausted dependency and leave
    # an item that nothing -- not even this sweep -- would ever re-drive.
    rows = connect().execute(
        "SELECT p.item_id, p.ep_slug, p.attempt FROM passes p JOIN transcripts t USING(item_id) "
        f"WHERE p.state='failed' AND p.ep_slug IN ({placeholders}) "
        "AND (p.attempt < ? OR p.reason_code='dependency_failed' "
        "     OR (p.reason_code='gpu_busy' AND p.attempt < ?)) "
        "AND p.updated_at <= ? AND t.pruned_at IS NULL "
        "AND p.item_id NOT IN (SELECT item_id FROM item_fences) "
        "ORDER BY p.updated_at",
        (*slugs, max_attempts, max_attempts + GPU_BUSY_EXTRA_ATTEMPTS, _age_cutoff(min_age_s)),
    ).fetchall()
    return [(row["item_id"], row["ep_slug"], int(row["attempt"] or 0) + 1) for row in rows]


def tray_items(active_item: Optional[str] = None,
               active_stage: Optional[str] = None) -> list[dict[str, Any]]:
    """Current inbox plus completed items not yet dismissed from the tray."""
    conn = connect()
    marker = conn.execute("SELECT v FROM meta WHERE k='tray_completed_after'").fetchone()
    completed_after = marker["v"] if marker else ""
    # Aggregate the pass rows BEFORE joining them. 46 of the 47 items with pass
    # history carry two rows each, so a plain `LEFT JOIN passes` fans every one
    # of them out into duplicate tray entries.
    gate, gate_params = _current_pass_gate()
    select = (
        "SELECT i.item_id,i.orig_name,i.path,i.bytes,i.duration_s,i.state,i.updated_at,"
        "t.md_path,pf.passes_failed,pf.passes_failed_slugs "
        "FROM items i LEFT JOIN transcripts t USING(item_id) "
        "LEFT JOIN (SELECT item_id, COUNT(*) AS passes_failed, "
        "group_concat(ep_slug) AS passes_failed_slugs FROM passes "
        f"WHERE state='failed' AND {gate} GROUP BY item_id) pf USING(item_id) "
    )
    queued_rows = conn.execute(
        select + "WHERE i.state IN ('pending','archived','transcribed','failed','suspect')",
        gate_params,
    ).fetchall()
    completed = conn.execute(
        select + "WHERE i.state IN ('complete','enrichment_pending') AND i.updated_at>? AND t.md_path IS NOT NULL "
        "AND t.pruned_at IS NULL "
        "ORDER BY i.updated_at DESC",
        (*gate_params, completed_after),
    ).fetchall()
    # Match worker.next_item() exactly: it walks state.inbox_items(), whose
    # ordering is the lexical Path order. Ledger first_seen order is not the
    # processing order and made the tray actively misleading.
    queued_by_path = {row["path"]: row for row in queued_rows}
    # state.inbox_items() is recursive, like the worker and inbox_counts(); a
    # flat iterdir hid nested failed items from the tray while `wax status`
    # counted them.
    from . import state as state_mod
    queued = [queued_by_path[str(path)] for path in state_mod.inbox_items()
              if str(path) in queued_by_path]
    out = []
    for row in [*queued, *completed]:
        item = dict(row)
        # group_concat's ordering is unspecified; sort so a tray row's badge is
        # stable between ticks instead of shuffling its slugs.
        item["passes_failed"] = int(item.get("passes_failed") or 0)
        item["passes_failed_slugs"] = sorted(
            slug for slug in (item.get("passes_failed_slugs") or "").split(",") if slug)
        # (Old ledgers can contain resumable states whose audio was parked in a
        # previous runtime root. Those never reach here: `queued` is built from
        # files actually in the inbox, so no Skip action is offered that can
        # never succeed.)
        if item["state"] in ("failed", "suspect"):
            reason = describe_failure(item["item_id"])
            item["error"] = {k: reason[k] for k in ("cause_code", "evidence") if k in reason}
        item["active"] = item["item_id"] == active_item
        item["stage"] = active_stage if item["active"] else None
        out.append(item)
    # Defensive: a resumed/nonstandard active item is always visually first,
    # even if a future worker policy changes its selection order.
    return sorted(out, key=lambda item: (
        not item["active"],
        item["state"] in ("failed", "suspect", "complete"),
        item["state"] == "complete",
    ))


def clear_tray_completed() -> None:
    """Persistently dismiss completed rows without deleting ledger history."""
    connect().execute(
        "INSERT INTO meta(k,v) VALUES('tray_completed_after',?) "
        "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
        (sentinel.utcnow(),),
    )


def history(limit: int = 20, machine: Optional[str] = None) -> list[dict[str, Any]]:
    conn = connect()
    if machine:
        rows = conn.execute(
            "SELECT * FROM transitions WHERE machine=? ORDER BY seq DESC LIMIT ?", (machine, limit)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM transitions ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def enrich(snap: dict[str, Any]) -> dict[str, Any]:
    """Layer ledger facts onto a pure filesystem snapshot.

    Kept separate so state.py stays a pure function of disk + /proc: the cold
    path must keep working when the DB is missing, locked, or being rebuilt.
    """
    try:
        inbox = snap.setdefault("inbox", {})
        fs_entries = inbox.get("pending", 0)
        queue = inbox_counts()
        inbox["ledger_rows"] = queue.get("known", 0)
        inbox["reconciled"] = (queue.get("known", 0) == fs_entries)
        snap["queue"] = queue
        # A failed item intentionally remains visible, but it is not queued
        # work and must never be diagnosed as a dead worker/stranded claim, nor
        # (inside the 60 s arrival grace) as "queued": nothing will ever pick it
        # up. This is the single authority on that; state.py stays a pure
        # function of disk. waxd runs enrich() BEFORE note_machine so the
        # recorded transition, the event and `wax history` say the same thing.
        failed = failed_inbox_items() if queue["failed"] else []
        snap["failed"] = failed[:FAILED_SHOWN]
        snap["failed_more"] = max(0, len(failed) - FAILED_SHOWN)
        if (failed and not queue["waiting"]
                and inbox.get("cause_code") in ("queued", "stranded_work")):
            inbox["state"] = "error"
            inbox["cause_code"] = "failed_items"
            inbox["evidence"] = group_failures(failed)
            inbox["active_stage"] = None
        try:
            snap["silent"] = silent_health()
        except Exception as e:  # noqa: BLE001 - silence reporting must never take the tray down
            log.warning("silent-audio health unavailable: %s: %s", type(e).__name__, e)
            snap["silent"] = {"count": 0, "recent": [], "more": 0, "sources": [],
                              "quiet": {"count": 0, "recent": [], "sources": []}}
        snap["generation"] = generation()
        # `items` stays the historical record (every row ever minted, including
        # items whose audio now lives only in S3); `items_live` is the same
        # tally restricted to files still on disk. Only the latter is comparable
        # to `inbox`/`queue`, which are derived from disk — see counts().
        snap["items"] = counts()
        snap["items_live"] = counts(live_only=True)
        # Audio the waxd sweep proved gone (HEYMA-54). `items` counts it, `items_live`
        # cannot (its file is gone), and `inbox`/`queue` read the disk: without this
        # block nothing in `wax status` could tell "safe in S3" from "lost".
        snap["source_missing"] = source_missing_summary()
        # Sub-stage health. enrich() runs on the 1 Hz waxd tick, so neither block
        # may raise: a broken pass registry must degrade to "nothing to report"
        # in the snapshot and shout in the journal, never take the tray down.
        try:
            snap["passes"] = passes_failed()
        except Exception as e:  # noqa: BLE001
            log.warning("pass health unavailable: %s: %s", type(e).__name__, e)
            snap["passes"] = {"failed": 0, "slugs": []}
        # A switched-off pass is a deliberate gap in every new note; it must be
        # as visible in `wax status` and state.json as a failing one.
        from . import settings as operator_settings
        snap["passes"]["operator_disabled"] = sorted(operator_settings.disabled_passes())
        try:
            snap["diarization"] = diarization_health()
        except Exception as e:  # noqa: BLE001
            log.warning("diarization health unavailable: %s: %s", type(e).__name__, e)
            snap["diarization"] = {"degraded": False, "recent_undiarized": 0}
        try:
            # Singular: the recordings-to-transcripts outcome rate. (`transcriptions`
            # below is the versioned Postgres store's lag, a different fact.)
            snap["transcription"] = transcription_health()
        except Exception as e:  # noqa: BLE001
            log.warning("transcription health unavailable: %s: %s", type(e).__name__, e)
            snap["transcription"] = {"degraded": False, "sample": 0, "recent_failed": 0, "newest_failed": []}
        # Keep `wax status` and the state.json mirror reporting the SAME fields;
        # a key present in one and absent in the other reads as an error.
        try:
            from . import events
            snap["outbox_backlog"] = events.backlog()
        except Exception as e:  # noqa: BLE001
            snap["outbox_error"] = f"{type(e).__name__}: {e}"
        # The versioned transcriptions store (docs/TRANSCRIPTIONS-STORE.md D.8). SQLite only: status
        # never waits on Postgres. A store outage is lag here, never a pass or worker failure.
        try:
            from .transcriptions import health as transcriptions_health
            snap["transcriptions"] = transcriptions_health.snapshot()
        except Exception as e:  # noqa: BLE001
            snap["transcriptions"] = {"state": "error", "reason": f"{type(e).__name__}: {e}"}
    except sqlite3.Error as e:
        snap["ledger_error"] = str(e)
    return snap
