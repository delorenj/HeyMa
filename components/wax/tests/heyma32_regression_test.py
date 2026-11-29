"""Private Linux GUI, exact legacy entrypoint, installer migration regressions."""
import importlib.util
import json
import os
import subprocess
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def installer():
    loader = SourceFileLoader("heyma32_install", str(ROOT / "components/wax/deploy/install-desktop-entry"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def test_legacy_installer_outputs_migrate_backup_and_idempotent(tmp_path, monkeypatch):
    home = tmp_path / "home"
    share = tmp_path / "xdg-data"
    monkeypatch.setenv("XDG_DATA_HOME", str(share))
    launcher = home / ".local/bin/vinyl-settings"
    desktop = share / "applications/heyma-settings.desktop"
    for p in (launcher, desktop):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("old exact installer output\n")
    install = installer()
    install.install_legacy_launchers(ROOT, home, dry_run=True)
    assert launcher.read_text() == "old exact installer output\n"
    install.install_legacy_launchers(ROOT, home)
    expected = launcher.read_bytes(), desktop.read_bytes()
    assert "--page vinyl" in launcher.read_text()
    assert "--page vinyl" in desktop.read_text()
    for p in (launcher, desktop):
        assert p.with_name(p.name + ".pre-heyma32").read_text() == "old exact installer output\n"
    install.install_legacy_launchers(ROOT, home)
    assert expected == (launcher.read_bytes(), desktop.read_bytes())
    assert "StartupWMClass=sh.delo.HeyMa" in desktop.read_text()


def test_actual_isolated_linux_settings_walkthrough(tmp_path):
    import shutil
    if not shutil.which("xvfb-run") or not shutil.which("dbus-run-session"):
        pytest.skip("Linux GUI regression requires Xvfb and DBus")
    common = Path(subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"], text=True).strip())
    vinyl = common.parent / "components/vinyl"
    gitlink = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD:components/vinyl"], text=True).strip()
    legacy = tmp_path / "pinned-vinyl"
    for rel in ("bin/vinyl-settings", "vinyl/settings_control.py", "vinyl/__init__.py",
                "packaging/install-settings.sh", "packaging/icons/heyma-logo.png"):
        result = subprocess.run(["git", "-C", str(vinyl), "show", gitlink + ":" + rel], capture_output=True)
        if result.returncode:
            pytest.skip("Exact Vinyl gitlink objects unavailable for read-only legacy regression")
        target = legacy / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(result.stdout)
    home = tmp_path / "home"
    home.mkdir()
    runtime = tmp_path / "runtime"
    runtime.mkdir(mode=0o700)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    (stubs / "systemctl").write_text("#!/bin/sh\nprintf 'disabled\\n'\nexit 0\n")
    (stubs / "systemctl").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("WAX_", "VINYL_", "HEYMA_", "XDG_", "DBUS_", "PYTHON", "VIRTUAL_ENV", "DISPLAY", "WAYLAND_DISPLAY"))}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_DATA_HOME=str(home / ".local/share"),
               XDG_CACHE_HOME=str(home / ".cache"), XDG_STATE_HOME=str(home / ".local/state"),
               XDG_RUNTIME_DIR=str(runtime), XDG_CURRENT_DESKTOP="GNOME", GSETTINGS_BACKEND="keyfile",
               GTK_A11Y="none", PATH=str(stubs) + ":/usr/bin:/bin", WAX_ROOT=str(home / "wax"),
               WAX_VAULT=str(home / "vault"), WAX_EVENTS="off", WAX_CONTACTS="off", WAX_TRANSCRIPTS="0",
               WAX_HARVEST_DIR="off", HEYMA_PHONOGRAPH_URL="http://127.0.0.1:1/fixture",
               HEYMA32_LEGACY=str(legacy / "bin/vinyl-settings"), PYTHONDONTWRITEBYTECODE="1")
    installed = subprocess.run(["/bin/bash", str(legacy / "packaging/install-settings.sh")],
                               env=env, capture_output=True, text=True, timeout=15)
    assert installed.returncode == 0, installed.stderr
    old_launcher = home / ".local/bin/vinyl-settings"
    assert str(legacy / "bin/vinyl-settings") in old_launcher.read_text()
    migrated = subprocess.run(["/usr/bin/python3", str(ROOT / "components/wax/deploy/install-desktop-entry")],
                              env=env, capture_output=True, text=True, timeout=15)
    assert migrated.returncode == 0, migrated.stderr
    assert "--page vinyl" in old_launcher.read_text()
    assert str(legacy / "bin/vinyl-settings") in old_launcher.with_name("vinyl-settings.pre-heyma32").read_text()
    result = subprocess.run(["xvfb-run", "-a", "dbus-run-session", "--", "/usr/bin/python3",
                             str(Path(__file__).with_name("heyma32_gui_fixture.py"))],
                            env=env, capture_output=True, text=True, timeout=70)
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    reports = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    assert reports and all(reports[-1].values()), result.stdout + result.stderr
    print(json.dumps(reports[-1], sort_keys=True))
