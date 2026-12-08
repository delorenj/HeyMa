"""Real CLI interruption and contention probes for split handoff."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

COMPONENT = Path(__file__).resolve().parents[1]
CLI = COMPONENT / "bin/wax"


def make_split(root, split_id, payload):
    hold = root / "skipped" / "split" / split_id
    hold.mkdir(parents=True)
    name = "same-part1of2.ogg"
    (hold / name).write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    (hold / "split.json").write_text(json.dumps({"schema": 1, "split_id": split_id,
        "origin": "item", "original_settled": True, "source": {"sha256": "a" * 64},
        "segments": [{"index": 1, "file": name, "sha256": sha, "state": "held"}]}))


def env_for(root, fault=None):
    env = dict(os.environ, WAX_ROOT=str(root), WAX_VAULT=str(root / "vault"),
               TRANSCRIPTS=str(root / "vault"), PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONPATH", None)
    if fault:
        env.update(PYTHONPATH=str(fault), H18_SOURCE=str(COMPONENT / "src"))
    return env


def command(root, split_id, fault=None):
    return subprocess.run([sys.executable, str(CLI), "--json", "split", "submit", split_id, "1"],
                          env=env_for(root, fault), text=True, capture_output=True, timeout=40)


def injector(tmp_path, mode):
    fault = tmp_path / "fault"
    fault.mkdir()
    (fault / "sitecustomize.py").write_text('''import os, sys
sys.path.insert(0, os.environ["H18_SOURCE"])
from wax import rename, ledger, paths
original = rename.move_noclobber
def injected(src, dst, *args, **kwargs):
    if os.environ.get("H18_MODE") in ("fallback-consumed", "fallback-vanished"):
        candidate = dst
        kwargs["on_destination"](candidate)
        os.link(src, candidate)
        if os.environ["H18_MODE"] == "fallback-consumed":
            item = ledger.upsert_item(candidate, origin="split")
        moved = paths.ARCHIVE / candidate.name
        moved.parent.mkdir(parents=True, exist_ok=True)
        os.rename(candidate, moved)
        if os.environ["H18_MODE"] == "fallback-consumed":
            ledger.connect().execute("UPDATE items SET path=? WHERE item_id=?", (str(moved), item))
        os._exit(83)
    result = original(src, dst, *args, **kwargs)
    if os.environ.get("H18_MODE") == "consumed":
        item = ledger.upsert_item(result, origin="split")
        moved = paths.ARCHIVE / result.name
        moved.parent.mkdir(parents=True, exist_ok=True)
        os.rename(result, moved)
        ledger.connect().execute("UPDATE items SET path=? WHERE item_id=?", (str(moved), item))
    if os.environ.get("H18_MODE") == "vanished":
        moved = paths.ARCHIVE / result.name
        moved.parent.mkdir(parents=True, exist_ok=True)
        os.rename(result, moved)
    os._exit(83)
rename.move_noclobber = injected
''')
    return fault


@pytest.mark.parametrize("mode", ["inbox", "consumed", "vanished", "fallback-consumed", "fallback-vanished"])
def test_real_cli_crash_reconciles_without_second_copy(tmp_path, monkeypatch, mode):
    root = tmp_path / "runtime"
    make_split(root, "alpha", b"synthetic segment alpha")
    fault = injector(tmp_path, mode)
    monkeypatch.setenv("H18_MODE", mode)
    crash = command(root, "alpha", fault)
    assert crash.returncode == 83, crash.stderr
    retry = command(root, "alpha")
    if mode in ("vanished", "fallback-vanished"):
        assert retry.returncode == 2, retry.stdout + retry.stderr
        assert "ambiguous" in retry.stderr
    else:
        assert retry.returncode == 0, retry.stderr
    copies = list(root.glob("inbox/*.ogg")) + list(root.glob("archive/*.ogg"))
    assert len(copies) == 1
    assert copies[0].read_bytes() == b"synthetic segment alpha"
    expected = "held" if mode in ("vanished", "fallback-vanished") else "submitted"
    assert json.loads((root / "skipped/split/alpha/split.json").read_text())["segments"][0]["state"] == expected


def test_concurrent_cli_different_splits_same_filename_and_same_split(tmp_path):
    root = tmp_path / "runtime"
    make_split(root, "alpha", b"content alpha")
    make_split(root, "beta", b"content beta")
    cmds = [[sys.executable, str(CLI), "--json", "split", "submit", sid, "1"] for sid in
            ("alpha", "alpha", "beta", "beta")]
    processes = [subprocess.Popen(c, env=env_for(root), text=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) for c in cmds]
    for process in processes:
        out, err = process.communicate(timeout=40)
        assert process.returncode == 0, (out, err)
    assert sorted(p.read_bytes() for p in (root / "inbox").glob("*.ogg")) == [b"content alpha", b"content beta"]
