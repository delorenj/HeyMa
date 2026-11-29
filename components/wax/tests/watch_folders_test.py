"""HEYMA-32: isolated Wax watch-folder intake and validation."""
import json
import wave
from pathlib import Path
from unittest.mock import patch

import pytest

from wax import paths, watch_folders


def test_watch_save_and_copy_into_existing_intake(tmp_path):
    root = tmp_path / "wax"
    source = tmp_path / "source"
    source.mkdir()
    for directory in (root / "inbox", root / "var"):
        directory.mkdir(parents=True)
    with (patch.object(paths, "AUDIO", root), patch.object(paths, "INBOX", root / "inbox"),
          patch.object(paths, "DROPOFF", root / "dropoff"), patch.object(paths, "STREAM", root / "stream"),
          patch.object(paths, "ARCHIVE", root / "archive"), patch.object(paths, "SKIPPED", root / "skipped"),
          patch.object(paths, "QUARANTINE", root / "quarantine"), patch.object(paths, "RECOVERED", root / "recovered"),
          patch.object(paths, "VAR", root / "var"), patch.object(paths, "DB", root / "var/wax.db")):
        assert watch_folders.save([str(source)]) == [str(source)]
        assert watch_folders.folders() == [str(source)]
        with wave.open(str(source / "fixture.wav"), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\0\0" * 8000)
        assert watch_folders.copy_received() == [root / "inbox/fixture.wav"]
        assert (source / "fixture.wav").read_bytes() == (root / "inbox/fixture.wav").read_bytes()
        assert watch_folders.copy_received() == []
        before = (root / "var/settings.json").read_text()
        with pytest.raises(ValueError):
            watch_folders.save([str(root / "dropoff")])
        assert (root / "var/settings.json").read_text() == before
        with pytest.raises(ValueError):
            watch_folders.save([str(tmp_path / "missing")])
        blocked = tmp_path / "blocked"
        blocked.mkdir(mode=0o500)
        with pytest.raises(ValueError, match="writable"):
            watch_folders.save([str(blocked)])
        assert json.loads((root / "var/settings.json").read_text())["watch_folders"] == [str(source)]
