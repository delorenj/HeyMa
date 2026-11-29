"""HEYMA-32 completion, collision, path safety and recovery regressions."""
import json
import shutil
import wave
from pathlib import Path
from unittest.mock import patch

import pytest
from wax import ledger, paths, watch_folders, worker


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
