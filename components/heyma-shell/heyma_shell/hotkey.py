"""GNOME Wax recording shortcut: update only Wax-owned custom bindings."""
from __future__ import annotations

import ast
import os
import re
import shlex
import subprocess
from pathlib import Path

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
ENTRY = SCHEMA + ".custom-keybinding"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
BINDING = re.compile(r"^(?:<(?:Control|Alt|Shift|Super)>)+(?:[A-Za-z0-9_]+|\\)$")


def _run(*argv: str) -> str:
    result = subprocess.run(["gsettings", *argv], capture_output=True, text=True, timeout=8)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or "gsettings failed")
    return result.stdout.strip()


def _value(path: str, key: str) -> str:
    return ast.literal_eval(_run("get", f"{ENTRY}:{path}", key))


def _paths() -> list[str]:
    value = _run("get", SCHEMA, "custom-keybindings")
    return list(ast.literal_eval(value.removeprefix("@as ")))


def _owned(command: str, toggle: Path) -> bool:
    try:
        args = shlex.split(command)
    except ValueError:
        return False
    if not args:
        return False
    if len(args) == 1 and Path(args[0]).expanduser().resolve() == toggle.resolve():
        return True
    if len(args) == 1 and Path(args[0]).name == "wax-toggle":
        return True
    return (len(args) >= 3 and Path(args[0]).name == "wax" and args[1:] == ["rec", "toggle"])


def _desktop() -> None:
    if os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")[0] not in ("GNOME", "UBUNTU"):
        raise RuntimeError("Recorder shortcut requires GNOME custom shortcuts; use your desktop's keyboard settings")


def current(toggle: Path) -> str:
    _desktop()
    for path in _paths():
        if _owned(_value(path, "command"), toggle):
            return _value(path, "binding")
    return ""


def save(binding: str, toggle: Path) -> str:
    _desktop()
    if not BINDING.fullmatch(binding) or binding.count("<") > 3:
        raise ValueError("Use a GNOME accelerator, e.g. <Control><Alt>backslash")
    if not toggle.is_file():
        raise RuntimeError(f"Wax toggle missing: {toggle}; install the tracked wax-toggle first")
    paths = _paths()
    owned = [path for path in paths if _owned(_value(path, "command"), toggle)]
    for path in paths:
        if path not in owned and _value(path, "binding") == binding:
            raise ValueError("Shortcut already belongs to another action; choose a different binding")
    destination = owned[0] if owned else next(
        (BASE + f"heyma-wax-{n}/" for n in range(1, 1000)
         if BASE + f"heyma-wax-{n}/" not in paths), None)
    if destination is None:
        raise RuntimeError("No free GNOME custom shortcut slot")
    # Existing binding remains in place until the new command is configured.
    _run("set", f"{ENTRY}:{destination}", "name", "Wax record toggle")
    _run("set", f"{ENTRY}:{destination}", "command", shlex.quote(str(toggle)))
    _run("set", f"{ENTRY}:{destination}", "binding", binding)
    if destination not in paths:
        _run("set", SCHEMA, "custom-keybindings", repr(paths + [destination]))
    for extra in owned[1:]:
        _run("set", f"{ENTRY}:{extra}", "binding", "")
        _run("set", f"{ENTRY}:{extra}", "command", "")
    if owned[1:]:
        _run("set", SCHEMA, "custom-keybindings", repr([p for p in paths if p not in owned[1:]]))
    return current(toggle)
