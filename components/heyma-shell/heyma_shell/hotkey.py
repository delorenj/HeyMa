"""GNOME Wax shortcut editing with semantic conflicts and verified rollback."""
from __future__ import annotations

import ast
import importlib
import os
import re
import shlex
import subprocess
from pathlib import Path

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
ENTRY = SCHEMA + ".custom-keybinding"
BASE = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/"
KEYS = ("name", "command", "binding")


def _run(*argv: str) -> str:
    try:
        result = subprocess.run(["gsettings", *argv], capture_output=True, text=True, timeout=8)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("GNOME shortcut settings timed out; retry or inspect GNOME Settings > Keyboard") from exc
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or "gsettings failed")
    return result.stdout.strip()


def _value(path: str, key: str) -> str:
    return ast.literal_eval(_run("get", f"{ENTRY}:{path}", key))


def _paths() -> list[str]:
    value = _run("get", SCHEMA, "custom-keybindings")
    return list(ast.literal_eval(value.removeprefix("@as ")))


def _owned(command: str, toggle: Path) -> bool:
    """A Wax recorder binding, by the same rule `wax doctor` uses.

    Any `wax-toggle` alone, or any `wax rec toggle`: a binding to a retired
    checkout or /usr/bin/wax is still the Wax recorder binding, so replacing the
    shortcut must repoint it rather than leave a second Wax binding enabled.
    """
    try:
        args = shlex.split(command)
    except ValueError:
        return False
    if not args:
        return False
    executable = os.path.basename(args[0])
    return (executable == "wax-toggle" and len(args) == 1) or \
        (executable == "wax" and args[1:] == ["rec", "toggle"])


def _desktop() -> None:
    if not {"GNOME", "UBUNTU"}.intersection(os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":")):
        raise RuntimeError("Recorder shortcut requires GNOME custom shortcuts; use your desktop's keyboard settings")


def _accelerator(binding: str, *, strict: bool = True) -> tuple[int, int, str]:
    try:
        gi = importlib.import_module("gi")
        gi.require_version("Gtk", "4.0")
        Gtk = importlib.import_module("gi.repository.Gtk")
    except (ImportError, ValueError) as exc:
        raise RuntimeError("Shortcut validation needs system GTK4 Python bindings; use /usr/bin/python3") from exc
    modifiers = re.findall(r"<([^>]+)>", binding)
    # Gtk accepts duplicate modifiers; reject typos rather than normalize them
    # into an unintended accelerator. Primary and Control denote the same bit.
    normalized = [m.lower().replace("primary", "control").replace("ctrl", "control") for m in modifiers]
    ok, key, mods = Gtk.accelerator_parse(binding)
    # A bare key is only sane for dedicated keys (XF86AudioRecord, F9).
    vendor = 0x1008FF00 <= key <= 0x1008FFFF  # XF86 keysyms; GTK4 drops the prefix
    bare_ok = vendor or bool(re.fullmatch(r"F([1-9]|[12]\d|3[0-5])", Gtk.accelerator_name(key, 0) if ok else ""))
    if not ok or not (mods or bare_ok) or not Gtk.accelerator_valid(key, mods) \
            or (strict and len(set(normalized)) != len(normalized)):
        raise ValueError("Invalid GTK accelerator; use e.g. <Control><Alt>backslash (not a literal backslash)")
    name = Gtk.accelerator_name(key, mods)
    if vendor:  # GNOME's media-keys parses X keysym names: XF86AudioRecord
        bare = Gtk.accelerator_name(key, 0)
        if not bare.startswith("XF86"):
            name = name[:len(name) - len(bare)] + "XF86" + bare
    return key, int(mods), name


def _same(binding: str, target: tuple[int, int, str]) -> bool:
    try:
        return _accelerator(binding, strict=False)[:2] == target[:2]
    except ValueError:
        return False


def _builtin_conflict(target: tuple[int, int, str]) -> str | None:
    schemas = _run("list-schemas").splitlines()
    for schema in schemas:
        if not (schema.startswith("org.gnome.") and
                ("keybindings" in schema or schema in (SCHEMA, "org.gnome.mutter"))):
            continue
        for line in _run("list-recursively", schema).splitlines():
            fields = line.split(None, 2)
            if len(fields) != 3:
                continue
            try:
                value = ast.literal_eval(fields[2].removeprefix("@as "))
            except (SyntaxError, ValueError):
                continue
            bindings = [value] if isinstance(value, str) else value if isinstance(value, list) else []
            if any(isinstance(b, str) and _same(b, target) for b in bindings):
                return f"{fields[0]} {fields[1]}"
    return None


def current(toggle: Path) -> str:
    _desktop()
    for path in _paths():
        if _owned(_value(path, "command"), toggle):
            return _value(path, "binding")
    return ""


def save(binding: str, toggle: Path) -> str:
    _desktop()
    target = _accelerator(binding)
    binding = target[2]
    if not toggle.is_file():
        raise RuntimeError(f"Wax toggle missing: {toggle}; install the tracked wax-toggle first")
    paths = _paths()
    original = {p: {k: _value(p, k) for k in KEYS} for p in paths}
    owned = [p for p in paths if _owned(original[p]["command"], toggle)]
    for path in paths:
        if path not in owned and _same(original[path]["binding"], target):
            raise ValueError("Shortcut already belongs to another action; choose a different binding")
    builtin = _builtin_conflict(target)
    if builtin:
        raise ValueError(f"Shortcut already belongs to GNOME action {builtin}; choose a different binding")
    destination = owned[0] if owned else next(
        (BASE + f"heyma-wax-{n}/" for n in range(1, 1000)
         if BASE + f"heyma-wax-{n}/" not in paths), None)
    if destination is None:
        raise RuntimeError("No free GNOME custom shortcut slot")
    if destination not in original:
        original[destination] = {k: _value(destination, k) for k in KEYS}
    original = {p: original[p] for p in dict.fromkeys([*owned, destination])}
    expected = {p: dict(v) for p, v in original.items()}
    # Keep an existing Wax binding's command (the hub's ~/.local/bin/wax-toggle
    # link); only a new slot gets the tracked toggle's path.
    command = original[destination]["command"] if destination in owned else shlex.quote(str(toggle))
    expected[destination] = {"name": "Wax record toggle", "command": command, "binding": binding}
    for extra in owned[1:]:
        expected[extra]["binding"] = ""
        expected[extra]["command"] = ""
    final_paths = [p for p in paths if p not in owned[1:]]
    if destination not in final_paths:
        final_paths.append(destination)

    def matches(values, membership):
        return _paths() == membership and all(_value(p, k) == v for p, row in values.items() for k, v in row.items())

    try:
        for p, row in expected.items():
            for key, value in row.items():
                if value != original[p][key]:
                    _run("set", f"{ENTRY}:{p}", key, repr(value))
        _run("set", SCHEMA, "custom-keybindings", repr(final_paths))
        if not matches(expected, final_paths):
            raise RuntimeError("gsettings readback did not match requested shortcut")
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        # Attempt every restore even if one fails. Readback, not exit status,
        # determines whether it is honest to tell the operator 'unchanged'.
        for p, row in original.items():
            for key, value in row.items():
                try:
                    if _value(p, key) != value:
                        _run("set", f"{ENTRY}:{p}", key, repr(value))
                except (RuntimeError, OSError, subprocess.SubprocessError):
                    pass
        try:
            _run("set", SCHEMA, "custom-keybindings", repr(paths))
        except (RuntimeError, OSError, subprocess.SubprocessError):
            pass
        try:
            restored = matches(original, paths)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            restored = False
        if restored:
            raise RuntimeError(f"Shortcut unchanged (rollback verified): {exc}") from exc
        raise RuntimeError(f"PARTIAL SHORTCUT STATE: rollback could not be verified: {exc}. "
                           "Open GNOME Settings > Keyboard > Custom Shortcuts and inspect Wax entries before retrying") from exc
    return binding
