"""HEYMA-32 completion, collision, path safety and recovery regressions."""
import json
import fcntl
import os
import select
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path
from unittest.mock import patch

import pytest
from wax import ledger, paths, state, watch_folders, worker


@pytest.fixture
def watch(tmp_path, monkeypatch):
    root = tmp_path / "wax"
    source = tmp_path / "source"
    source.mkdir()
    ledger.close()
    for key, value in {"AUDIO": root, "VAR": root / "var", "DB": root / "var/wax.db",
                       **{key: root / key.lower() for key in
                          ("INBOX", "DROPOFF", "STREAM", "ARCHIVE", "SKIPPED", "QUARANTINE", "RECOVERED")}}.items():
        monkeypatch.setattr(paths, key, value)
    paths.INBOX.mkdir(parents=True)
    paths.DROPOFF.mkdir()
    watch_folders.save([str(source)])
    yield source
    ledger.close()


def audio(path, sample=1):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        w.writeframes(bytes([sample, 0]) * 8000)
    return path


def test_persistence_validation_and_automatic_completion(watch):
    source = audio(watch / "fixture.wav")
    assert watch_folders.folders() == [str(watch)]
    assert watch_folders.copy_received() == [paths.INBOX / source.name]
    assert source.read_bytes() == (paths.INBOX / source.name).read_bytes()
    assert watch_folders.copy_received() == []
    before = (paths.VAR / "settings.json").read_bytes()
    blocked = watch.parent / "blocked"
    blocked.mkdir(mode=0o500)
    for invalid in (paths.DROPOFF, watch.parent / "missing", blocked):
        with pytest.raises((ValueError, OSError)):
            watch_folders.save([str(invalid)])
    assert (paths.VAR / "settings.json").read_bytes() == before
    assert list(paths.DROPOFF.iterdir()) == []


def test_open_producer_never_enters_intake_until_closed(watch):
    source = watch / "live.wav"
    with source.open("wb") as raw, wave.open(raw, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        w.writeframes(b"\x01\0" * 8000)
        raw.flush()
        assert watch_folders.copy_received() == []
        w.writeframes(b"\x02\0" * 8000)
        raw.flush()
        assert watch_folders.copy_received() == []
    reached = []
    with patch.object(worker.dropoff, "copy_received", return_value=[]), \
            patch.object(worker, "next_item", side_effect=lambda: reached.extend(
                ledger.connect().execute("select origin from items").fetchall()) or None):
        worker.run_once()
    assert len(reached) == 1 and reached[0]["origin"] == "watch-folder"
    assert source.read_bytes() == (paths.INBOX / source.name).read_bytes()
    assert ledger.connect().execute("select count(*) from items").fetchone()[0] == 1


def test_changed_acceptance_requires_explicit_reaccept(watch, caplog):
    source = audio(watch / "change.wav")
    watch_folders.accept(str(source))
    audio(source, 2)
    assert watch_folders.copy_received() == []
    assert "Accepted source changed" in caplog.text
    watch_folders.accept(str(source))
    assert len(watch_folders.copy_received()) == 1


def test_both_collision_names_verified_not_trusted(watch):
    source = audio(watch / "collision.wav")
    digest = ledger.sha256_file(source)
    plain = audio(paths.INBOX / source.name, 2)
    alternate = audio(paths.INBOX / f"collision--{digest[:16]}.wav", 3)
    before = {p: p.read_bytes() for p in (plain, alternate)}
    watch_folders.accept(str(source))
    result = watch_folders.copy_received()
    assert result == [paths.INBOX / f"collision--{digest[:16]}-1.wav"]
    assert result[0].read_bytes() == source.read_bytes()
    assert all(p.read_bytes() == content for p, content in before.items())
    assert watch_folders.copy_received() == []


def test_directory_failure_does_not_stall_existing_inbox(watch, caplog):
    with patch.object(watch_folders.os, "listdir", side_effect=PermissionError("fixture denied")), \
            patch.object(worker.dropoff, "copy_received", return_value=[]), \
            patch.object(worker, "next_item", return_value=None) as select:
        worker.run_once()
    assert select.called
    assert "existing inbox continues" in caplog.text


def test_intermediate_symlink_and_directory_replacement_refuse(watch, caplog):
    parent = watch.parent / "parent"
    nested = parent / "archive"
    nested.mkdir(parents=True)
    watch_folders.save([str(nested)])
    paths.ARCHIVE.mkdir()
    audio(paths.ARCHIVE / "own.wav")
    parent.rename(watch.parent / "old-parent")
    parent.symlink_to(paths.AUDIO, target_is_directory=True)
    assert watch_folders.copy_received() == []
    assert "watch folder unavailable" in caplog.text
    watch_folders.save([str(watch)])
    watch.rename(watch.parent / "old-source")
    watch.mkdir()
    source = audio(watch / "replacement.wav")
    with pytest.raises(ValueError, match="identity changed"):
        watch_folders.accept(str(source))


@pytest.mark.parametrize("when", ["copy", "register"])
def test_crash_restart_recovers_one_verified_copy(watch, when):
    source = audio(watch / "crash.wav")
    watch_folders.accept(str(source))
    class Crash(BaseException):
        pass
    def abort(src, dst):
        dst.write(src.read(80))
        raise Crash()
    with pytest.raises(Crash):
        with patch.object(shutil, "copyfileobj", side_effect=abort) if when == "copy" else \
                patch.object(ledger, "upsert_item", side_effect=Crash()):
            watch_folders.copy_received()
    result = watch_folders.copy_received()
    assert len(result) == 1 and result[0].read_bytes() == source.read_bytes()
    assert len(list(paths.INBOX.glob("crash*.wav"))) == 1
    assert watch_folders.copy_received() == []


def test_matching_file_symlink_not_registered(watch):
    source = audio(watch / "linked.wav")
    (paths.INBOX / source.name).symlink_to(source)
    watch_folders.accept(str(source))
    result = watch_folders.copy_received()
    assert len(result) == 1 and not result[0].is_symlink()
    assert result[0].read_bytes() == source.read_bytes()


def test_copy_mismatch_never_registers_visible_media(watch, caplog):
    source = audio(watch / "changing.wav")
    watch_folders.accept(str(source))
    real_copy = shutil.copyfileobj
    def changed(src, dst):
        real_copy(src, dst)
        dst.write(b"unexpected producer bytes")
    with patch.object(shutil, "copyfileobj", side_effect=changed):
        assert watch_folders.copy_received() == []
    assert "changed during copy" in caplog.text
    assert not list(paths.INBOX.glob("*.wav"))
    assert ledger.connect().execute("select count(*) from items").fetchone()[0] == 0
    assert len(list(paths.INBOX.glob(".watch-*.part"))) == 1  # preserved, invisible to intake
    result = watch_folders.copy_received()
    assert len(result) == 1 and result[0].read_bytes() == source.read_bytes()


def test_noop_intake_reuses_validated_receipt_and_full_ledger_digest(watch):
    source = audio(watch / "already-imported.wav")
    watch_folders.accept(str(source))
    assert watch_folders.copy_received() == [paths.INBOX / source.name]
    ledger.close()  # the validation receipt survives daemon/connection restart
    with patch.object(ledger, "sha256_file", side_effect=AssertionError("no-op must not hash audio")):
        assert watch_folders.copy_received() == []
        assert watch_folders.copy_received() == []
    assert source.exists()


def test_reaccepted_known_content_gets_full_source_verification(watch):
    source = audio(watch / "reaccepted.wav")
    watch_folders.accept(str(source))
    watch_folders.copy_received()
    watch_folders.accept(str(source))  # new atomic receipt, same content and inode
    with patch.object(ledger, "sha256_file", wraps=ledger.sha256_file) as hashed:
        assert watch_folders.copy_received() == []
        assert hashed.call_count == 1
        assert str(hashed.call_args.args[0]).startswith("/proc/self/fd/")
        assert watch_folders.copy_received() == []
        assert hashed.call_count == 1


def test_changed_known_source_cannot_use_noop_receipt(watch, caplog):
    import os
    source = audio(watch / "changed-known.wav")
    watch_folders.accept(str(source))
    watch_folders.copy_received()
    before = source.stat()
    audio(source, 2)  # same inode/size, then restore mtime: ctime still invalidates
    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
    with patch.object(ledger, "sha256_file", wraps=ledger.sha256_file) as hashed:
        assert watch_folders.copy_received() == []
        assert hashed.call_count == 1
    assert "Accepted source changed" in caplog.text
    assert (paths.INBOX / source.name).read_bytes() != source.read_bytes()


def test_unverified_receipt_cannot_skip_hash_for_known_ledger_item(watch, caplog):
    source = audio(watch / "known.wav")
    watch_folders.accept(str(source))
    watch_folders.copy_received()
    other = audio(watch / "unverified.wav", 2)
    watch_folders.accept(str(other))
    record_path = Path(str(other) + watch_folders.READY)
    record = json.loads(record_path.read_text())
    record["sha256"] = ledger.sha256_file(source)
    record_path.write_text(json.dumps(record))
    with patch.object(ledger, "sha256_file", wraps=ledger.sha256_file) as hashed:
        assert watch_folders.copy_received() == []
        assert hashed.call_count == 1  # known original skipped; unverified source hashed
    assert "Accepted source changed" in caplog.text
    assert not (paths.INBOX / other.name).exists()


def test_validated_receipt_requires_matching_full_ledger_identity(watch):
    source = audio(watch / "ledger-identity.wav")
    watch_folders.accept(str(source))
    watch_folders.copy_received()
    digest = ledger.sha256_file(source)
    ledger.connect().execute("UPDATE items SET sha256=? WHERE item_id=?", ("f" * 64, digest[:16]))
    with patch.object(ledger, "sha256_file", wraps=ledger.sha256_file) as hashed:
        assert watch_folders.copy_received() == []
        assert hashed.call_count == 1


@pytest.mark.parametrize("when", ["copy", "register"])
def test_automatic_crash_restart_recovers_without_producer_action(watch, when):
    source = audio(watch / "automatic-crash.wav")
    class Crash(BaseException):
        pass
    def abort(src, dst):
        dst.write(src.read(80))
        raise Crash()
    with pytest.raises(Crash):
        with patch.object(shutil, "copyfileobj", side_effect=abort) if when == "copy" else \
                patch.object(ledger, "upsert_item", side_effect=Crash()):
            watch_folders.copy_received()
    ledger.close()
    result = watch_folders.copy_received()
    assert len(result) == 1 and result[0].read_bytes() == source.read_bytes()
    assert len(list(paths.INBOX.glob("automatic-crash*.wav"))) == 1
    with patch.object(ledger, "sha256_file", side_effect=AssertionError("consumed audio rehashed")):
        assert watch_folders.copy_received() == []
    assert sorted(p.name for p in watch.iterdir()) == [source.name]


def test_automatic_atomic_rename_and_downtime_arrival(watch):
    # No monitor/process was alive when this file was completed.
    temporary = audio(watch / ".producer.part")
    source = watch / "renamed.wav"
    temporary.rename(source)
    ledger.close()
    assert watch_folders.copy_received() == [paths.INBOX / source.name]
    assert source.read_bytes() == (paths.INBOX / source.name).read_bytes()
    assert list(paths.DROPOFF.iterdir()) == []


def test_renamed_but_still_open_writer_waits_for_close(watch):
    temporary = watch / ".producer.part"
    with temporary.open("wb") as out:
        out.write(b"first chunk")
        out.flush()
        temporary.rename(watch / "renamed-open.wav")
        assert watch_folders.copy_received() == []
        out.write(b"last chunk")
    source = watch / "renamed-open.wav"
    assert watch_folders.copy_received() == [paths.INBOX / source.name]
    assert source.read_bytes() == (paths.INBOX / source.name).read_bytes()


def test_automatic_noop_survives_restart_without_hashing(watch):
    source = audio(watch / "consumed.wav")
    watch_folders.copy_received()
    ledger.close()
    with patch.object(ledger, "sha256_file", side_effect=AssertionError("consumed audio rehashed")):
        assert watch_folders.copy_received() == []
    audio(source, 2)
    assert len(watch_folders.copy_received()) == 1
    assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 2


def test_competing_writer_breaks_lease_before_visible_publication(watch):
    import fcntl
    import subprocess
    import time
    source = audio(watch / "reopened.wav")
    real_copy = shutil.copyfileobj
    writers = []
    def request_write(src, dst):
        # Child's open blocks on our read lease. No host process/config involved.
        import os
        lease_fd = next(int(p.name) for p in Path('/proc/self/fd').iterdir()
                        if p.name.isdigit() and os.path.exists(p) and
                        os.readlink(p) == str(source) and
                        fcntl.fcntl(int(p.name), fcntl.F_GETLEASE) == fcntl.F_RDLCK)
        p = subprocess.Popen(["/usr/bin/python3", "-c",
                              "import sys; f=open(sys.argv[1], 'ab'); f.write(b'new'); f.close()", str(source)])
        writers.append(p)
        deadline = time.monotonic() + 5
        while fcntl.fcntl(lease_fd, fcntl.F_GETLEASE) == fcntl.F_RDLCK:
            assert time.monotonic() < deadline
            time.sleep(.01)
        real_copy(src, dst)
    try:
        with patch.object(shutil, "copyfileobj", side_effect=request_write):
            assert watch_folders.copy_received() == []
        for p in writers:
            assert p.wait(timeout=5) == 0
        assert not list(paths.INBOX.glob("*.wav"))
        result = watch_folders.copy_received()
        assert len(result) == 1 and result[0].read_bytes() == source.read_bytes()
    finally:
        for p in writers:
            if p.poll() is None:
                p.kill()
                p.wait()


def test_lease_unsupported_fails_closed_and_inbox_still_selected(watch, caplog):
    import errno
    import fcntl
    audio(watch / "unsupported.wav")
    real = fcntl.fcntl
    def unsupported(fd, cmd, *args):
        if cmd == fcntl.F_SETLEASE:
            raise OSError(errno.EOPNOTSUPP, "fixture filesystem")
        return real(fd, cmd, *args)
    with patch.object(fcntl, "fcntl", side_effect=unsupported), \
            patch.object(worker.dropoff, "copy_received", return_value=[]), \
            patch.object(worker, "next_item", return_value=None) as select:
        worker.run_once()
    assert select.called
    assert "needs Linux read-lease support" in caplog.text
    assert not list(paths.INBOX.iterdir())


def _writer_at_lease_boundary(source):
    lease = next(fd for entry in Path("/proc/self/fd").iterdir()
                 if entry.name.isdigit() for fd in [int(entry.name)]
                 if os.path.exists(entry) and os.readlink(entry) == str(source)
                 and fcntl.fcntl(fd, fcntl.F_GETLEASE) == fcntl.F_RDLCK)
    proc = subprocess.Popen([sys.executable, "-c",
                             "import sys; print('REQUEST',flush=True); f=open(sys.argv[1],'ab'); "
                             "f.write(b'-partial'); f.flush(); print('OPEN',flush=True); "
                             "sys.stdin.readline(); f.write(b'-final'); f.close()", str(source)],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert select.select([proc.stdout], [], [], 5)[0] and proc.stdout.readline().strip() == "REQUEST"
    deadline = time.monotonic() + 5
    while fcntl.fcntl(lease, fcntl.F_GETLEASE) == fcntl.F_RDLCK:
        assert time.monotonic() < deadline
        select.select([], [], [], .005)
    return proc


def _finish_writer(proc):
    try:
        if proc.poll() is None:
            proc.stdin.write("close\n")
            proc.stdin.flush()
        stdout, stderr = proc.communicate(timeout=5)
        assert proc.returncode == 0, stderr
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.parametrize("boundary", ["rename", "upsert"])
def test_lease_break_at_publication_boundary_never_selects_or_commits(watch, boundary):
    source = audio(watch / f"race-{boundary}.wav")
    writer = []
    selected = []
    def race_move(src, dst, *args, **kwargs):
        writer.append(_writer_at_lease_boundary(source))
        return move(src, dst, *args, **kwargs)
    def race_upsert(path, **kwargs):
        writer.append(_writer_at_lease_boundary(source))
        return upsert(path, **kwargs)
    move, upsert = watch_folders.rename.move_noclobber, ledger.upsert_item
    try:
        with patch.object(watch_folders.rename, "move_noclobber", side_effect=race_move) if boundary == "rename" else \
             patch.object(ledger, "upsert_item", side_effect=race_upsert), \
             patch.object(worker.dropoff, "copy_received", return_value=[]), \
             patch.object(worker, "process", side_effect=lambda *args: selected.append(args)):
            assert worker.run_once() is None
        assert select.select([writer[0].stdout], [], [], 5)[0]
        assert writer[0].stdout.readline().strip() == "OPEN"
        assert selected == []
        assert not list(paths.INBOX.glob("*.wav"))
        assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 0
        _finish_writer(writer[0])
        result = watch_folders.copy_received()
        assert len(result) == 1 and result[0].read_bytes() == source.read_bytes()
        assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 1
        assert list(paths.INBOX.glob(".watch-rejected-*.part"))
    finally:
        for proc in writer:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


@pytest.mark.parametrize("corruption", ["missing-digest", "invalid-json"])
def test_corrupt_completion_receipt_rebuilt_and_inbox_continues(watch, corruption):
    source = audio(watch / "receipt-repair.wav")
    class Crash(BaseException):
        pass
    with pytest.raises(Crash), patch.object(shutil, "copyfileobj", side_effect=Crash()):
        watch_folders.copy_received()
    conn = ledger.connect()
    row = conn.execute("SELECT k,v FROM meta WHERE k LIKE 'watch-closed:%'").fetchone()
    assert row
    receipt = json.loads(row["v"])
    receipt.pop("sha256")
    conn.execute("UPDATE meta SET v=? WHERE k=?", (
        json.dumps(receipt) if corruption == "missing-digest" else "{invalid-json", row["k"]))
    ledger.close()
    existing = audio(paths.INBOX / "existing.wav", 2)
    selected = []
    with patch.object(worker.dropoff, "copy_received", return_value=[]), \
         patch.object(worker, "process", side_effect=lambda *args: selected.append(args)), \
         patch.object(worker, "_write_claim", return_value=None), \
         patch.object(worker, "_clear_claim", return_value=None):
        worker.run_once()
    assert selected and selected[0][1] == existing
    assert (paths.INBOX / source.name).read_bytes() == source.read_bytes()
    repaired = json.loads(ledger.connect().execute("SELECT v FROM meta WHERE k=?", (row["k"],)).fetchone()["v"])
    assert repaired["sha256"] == ledger.sha256_file(source)
    ledger.close()
    with patch.object(ledger, "sha256_file", side_effect=AssertionError("repaired receipt rehashed")):
        assert watch_folders.copy_received() == []

def test_crash_after_rename_fences_visible_candidate_before_next_selection(watch):
    source = audio(watch / "post-rename.wav")
    class Crash(BaseException):
        pass
    real_move = watch_folders.rename.move_noclobber
    def interrupted(src, dst, *args, **kwargs):
        real_move(src, dst, *args, **kwargs)
        raise Crash()
    with pytest.raises(Crash), patch.object(watch_folders.rename, "move_noclobber", side_effect=interrupted):
        watch_folders.copy_received()
    assert not (paths.INBOX / source.name).exists()
    assert list(paths.INBOX.glob(".watch-rejected-*.part"))
    ledger.close()
    selected = []
    with patch.object(worker.dropoff, "copy_received", return_value=[]), \
         patch.object(worker, "next_item", side_effect=lambda: selected.extend(state.inbox_items()) or None):
        worker.run_once()
    assert selected == [paths.INBOX / source.name]
    assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 1
    assert (paths.INBOX / source.name).read_bytes() == source.read_bytes()

def test_interrupted_publication_intent_fences_exact_inode_on_restart(watch):
    source = audio(watch / "restart-rename.wav")
    class Crash(BaseException):
        pass
    real_move = watch_folders.rename.move_noclobber
    def interrupted(src, dst, *args, **kwargs):
        real_move(src, dst, *args, **kwargs)
        raise Crash()
    recover = watch_folders._recover_pending
    calls = []
    def interrupt_recovery(conn):
        calls.append(1)
        if len(calls) > 1:
            raise Crash()
        return recover(conn)
    with pytest.raises(Crash), \
         patch.object(watch_folders.rename, "move_noclobber", side_effect=interrupted), \
         patch.object(watch_folders, "_recover_pending", side_effect=interrupt_recovery):
        watch_folders.copy_received()
    assert (paths.INBOX / source.name).exists()  # simulate process death after real rename
    assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 0
    ledger.close()
    selected = []
    with patch.object(worker.dropoff, "copy_received", return_value=[]), \
         patch.object(worker, "next_item", side_effect=lambda: selected.extend(state.inbox_items()) or None):
        worker.run_once()
    assert selected == [paths.INBOX / source.name]
    assert (paths.INBOX / source.name).read_bytes() == source.read_bytes()
    assert list(paths.INBOX.glob(".watch-rejected-*.part"))
    assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 1


def test_source_symlink_refused_and_malformed_record_contained(watch, caplog):
    source = audio(watch / "original.wav")
    link = watch / "linked.wav"
    link.symlink_to(source)
    with pytest.raises(OSError):
        watch_folders.accept(str(link))
    (watch / "invalid.wav.wax-ready.json").write_text("[]")
    watch_folders.accept(str(source))
    result = watch_folders.copy_received()
    assert len(result) == 1 and result[0].read_bytes() == source.read_bytes()
    assert "Invalid acceptance record" in caplog.text


def test_reconcile_tick_during_interrupted_publication_does_not_strand_the_source(watch):
    """waxd's 1 Hz reconcile_inbox must not mint a row for media mid-publication.

    Review of a2de4d1: a tick between the rename and registration minted a
    pending row; crash recovery then hid the file, the row pointed at nothing,
    and the `known` check treated the source as consumed forever.
    """
    source = audio(watch / "crash-tick.wav")
    class Crash(BaseException):
        pass
    real_move = watch_folders.rename.move_noclobber
    def interrupted(src, dst, *args, **kwargs):
        real_move(src, dst, *args, **kwargs)
        raise Crash()
    recover = watch_folders._recover_pending
    calls = []
    def die_before_recovery(conn):
        calls.append(1)
        if len(calls) > 1:
            raise Crash()
        return recover(conn)
    with pytest.raises(Crash), \
         patch.object(watch_folders.rename, "move_noclobber", side_effect=interrupted), \
         patch.object(watch_folders, "_recover_pending", side_effect=die_before_recovery):
        watch_folders.copy_received()
    assert (paths.INBOX / source.name).exists()
    ledger.close()
    # waxd restarts: its main-thread tick runs before the worker's first pass.
    assert ledger.reconcile_inbox()["present"] == 0
    assert ledger.connect().execute("SELECT count(*) FROM items").fetchone()[0] == 0
    selected = []
    with patch.object(worker.dropoff, "copy_received", return_value=[]), \
         patch.object(worker, "next_item", side_effect=lambda: selected.extend(state.inbox_items()) or None):
        worker.run_once()
    assert selected == [paths.INBOX / source.name]
    row = ledger.connect().execute("SELECT path, origin FROM items").fetchone()
    assert Path(row["path"]).exists() and row["origin"] == "watch-folder"
    assert ledger.reconcile_inbox()["present"] == 1  # registered: ordinary reconcile again


def test_malformed_publication_intent_never_stops_selection(watch, caplog):
    existing = audio(paths.INBOX / "existing.wav", 3)
    conn = ledger.connect()
    conn.execute("INSERT INTO meta(k,v) VALUES('watch-publishing:bad','{not json')")
    selected = []
    with patch.object(worker.dropoff, "copy_received", return_value=[]), \
         patch.object(worker, "next_item", side_effect=lambda: selected.extend(state.inbox_items()) or None):
        worker.run_once()
    assert existing in selected
    keys = [r["k"] for r in conn.execute("SELECT k FROM meta WHERE k LIKE 'watch-publishing%'")]
    assert keys == ["watch-publishing-invalid:bad"]
    assert "unreadable watch publication intent" in caplog.text
