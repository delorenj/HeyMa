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


def test_persistence_validation_and_explicit_completion(watch):
    source = audio(watch / "fixture.wav")
    assert watch_folders.folders() == [str(watch)]
    assert watch_folders.copy_received() == []  # filename is not producer completion
    watch_folders.accept(str(source))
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


def test_open_producer_never_enters_intake_until_accepted(watch):
    source = watch / "live.wav"
    with source.open("wb") as raw, wave.open(raw, "wb") as w:
        w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        w.writeframes(b"\x01\0" * 8000)
        raw.flush()
        assert watch_folders.copy_received() == []
        w.writeframes(b"\x02\0" * 8000)
        raw.flush()
        assert watch_folders.copy_received() == []
    watch_folders.accept(str(source))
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
