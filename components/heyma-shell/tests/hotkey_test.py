"""Semantic GNOME accelerator validation, ownership and rollback regressions."""
import ast
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest
from heyma_shell import hotkey


@pytest.fixture
def world(tmp_path, monkeypatch):
    toggle = tmp_path / "wax-toggle"
    toggle.write_text("#!/bin/sh\n")
    old, other, duplicate = [hotkey.BASE + p + "/" for p in ("old", "other", "duplicate")]
    slots = [old, other, duplicate]
    values = {old: {"name": "Old Wax", "command": str(toggle), "binding": "<Control>backslash"},
              other: {"name": "Other", "command": "/bin/true", "binding": "<Primary>F8"},
              duplicate: {"name": "Duplicate", "command": str(toggle), "binding": "<Shift>F8"}}
    writes = []
    def run(*args):
        if args[0] == "list-schemas":
            return "org.gnome.desktop.wm.keybindings"
        if args[0] == "list-recursively":
            return "org.gnome.desktop.wm.keybindings close ['<Alt>F4']"
        if args[0] == "set":
            writes.append(args)
            if args[1] == hotkey.SCHEMA:
                slots[:] = ast.literal_eval(args[3])
            else:
                values.setdefault(args[1].split(":", 1)[1], {})[args[2]] = ast.literal_eval(args[3])
        return ""
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    monkeypatch.setattr(hotkey, "_paths", lambda: list(slots))
    monkeypatch.setattr(hotkey, "_value", lambda p, k: values.get(p, {}).get(k, ""))
    monkeypatch.setattr(hotkey, "_run", run)
    return toggle, slots, values, writes, run


@pytest.mark.parametrize("binding", ["not-an-accelerator", "<Control>ThisKeyDoesNotExist", "<Control>\\", "<Control><Control>a"])
def test_invalid_gtk_accelerator_never_writes(world, binding):
    toggle, _, _, writes, _ = world
    with pytest.raises(ValueError, match="accelerator"):
        hotkey.save(binding, toggle)
    assert not writes


@pytest.mark.parametrize("binding", ["<Control>F8", "<Alt>F4"])
def test_semantic_custom_and_builtin_collisions(world, binding):
    toggle, _, _, writes, _ = world
    with pytest.raises(ValueError, match="already belongs"):
        hotkey.save(binding, toggle)
    assert not writes


def test_reordered_modifier_collision(world):
    toggle, slots, values, writes, _ = world
    values[slots[1]]["binding"] = "<Alt><Control>x"
    with pytest.raises(ValueError, match="another action"):
        hotkey.save("<Control><Alt>x", toggle)
    assert not writes


def test_replacement_and_dedup_preserves_unrelated(world):
    toggle, slots, values, _, _ = world
    old, other, duplicate = slots
    unrelated = deepcopy(values[other])
    result = hotkey.save("<Alt><Control>backslash", toggle)
    assert hotkey._accelerator(result)[:2] == hotkey._accelerator("<Control><Alt>backslash")[:2]
    assert slots == [old, other]
    assert values[other] == unrelated
    assert values[old]["command"] == str(toggle)
    assert values[duplicate]["command"] == values[duplicate]["binding"] == ""
    assert hotkey.current(toggle) == result


@pytest.mark.parametrize("fail_at", range(1, 6))
def test_each_multistep_failure_rolls_back_and_verifies(world, fail_at):
    toggle, slots, values, writes, run = world
    before = deepcopy(values), list(slots)
    count = 0
    def fail(*args):
        nonlocal count
        if args[0] == "set":
            count += 1
            if count == fail_at:
                raise RuntimeError("injected write refusal")
        return run(*args)
    with patch.object(hotkey, "_run", fail), pytest.raises(RuntimeError, match="rollback verified"):
        hotkey.save("<Control><Alt>F10", toggle)
    assert (values, slots) == before


def test_rollback_failure_reports_partial_state_not_unchanged(world):
    toggle, slots, values, _, run = world
    count = 0
    def fail(*args):
        nonlocal count
        if args[0] == "set":
            count += 1
            if count >= 3:
                raise RuntimeError("permanent backend refusal")
        return run(*args)
    with patch.object(hotkey, "_run", fail), pytest.raises(RuntimeError, match="PARTIAL SHORTCUT STATE"):
        hotkey.save("<Control><Alt>F10", toggle)


def test_false_success_readback_triggers_recovery(world):
    toggle, slots, values, _, run = world
    before = deepcopy(values), list(slots)
    def ignored(*args):
        if args[:2] == ("set", hotkey.SCHEMA):
            return ""
        return run(*args)
    with patch.object(hotkey, "_run", ignored), pytest.raises(RuntimeError, match="rollback verified"):
        hotkey.save("<Control><Alt>F10", toggle)
    assert (values, slots) == before


def test_new_slot_and_unsupported_desktop(world, monkeypatch):
    toggle, slots, values, _, _ = world
    slots.clear()
    assert hotkey.save("<Control><Alt>F10", toggle)
    assert len(slots) == 1 and values[slots[0]]["command"] == str(toggle)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "Hyprland")
    with pytest.raises(RuntimeError, match="GNOME"):
        hotkey.current(toggle)


def test_ownership_matches_wax_doctor(tmp_path):
    toggle = tmp_path / "wax-toggle"
    for command in ("/foreign/wax-toggle", "wax-toggle", "/usr/bin/wax rec toggle",
                    "/home/u/.local/bin/wax rec toggle", str(toggle)):
        assert hotkey._owned(command, toggle), command
    for command in ("/usr/bin/vinyl-toggle", "wax-toggle --x", "/usr/bin/wax status", "", "'unclosed"):
        assert not hotkey._owned(command, toggle), command


def test_replacing_a_legacy_wax_binding_leaves_no_duplicate(world):
    toggle, slots, values, _, _ = world
    values[slots[0]]["command"] = "/usr/bin/wax rec toggle"
    values[slots[2]]["command"] = "/home/u/.local/bin/wax-toggle"
    assert hotkey.current(toggle) == "<Control>backslash"
    hotkey.save("<Control><Alt>F10", toggle)
    wax = [p for p in slots if hotkey._owned(values[p]["command"], toggle) and values[p]["binding"]]
    assert len(wax) == 1 and values[wax[0]]["binding"] == "<Control><Alt>F10"
    assert values[wax[0]]["command"] == "/usr/bin/wax rec toggle"  # command kept
    assert values[slots[1]]["binding"] == "<Primary>F8"  # unrelated shortcut untouched


@pytest.mark.parametrize("binding", ["XF86AudioRecord", "F9"])
def test_dedicated_keys_need_no_modifier(world, binding):
    toggle, slots, values, _, _ = world
    assert hotkey.save(binding, toggle) == binding


def test_bare_letter_still_refused(world):
    toggle = world[0]
    with pytest.raises(ValueError, match="Invalid GTK accelerator"):
        hotkey.save("a", toggle)


def test_existing_duplicate_modifier_still_conflicts(world):
    toggle, slots, values, writes, _ = world
    values[slots[1]]["binding"] = "<Primary><Control>F8"
    with pytest.raises(ValueError, match="another action"):
        hotkey.save("<Control>F8", toggle)
    assert not writes


def test_timeout_is_actionable():
    import subprocess
    with patch.object(hotkey.subprocess, "run", side_effect=subprocess.TimeoutExpired("gsettings", 8)), \
            pytest.raises(RuntimeError, match="timed out.*GNOME Settings"):
        hotkey._run("get", hotkey.SCHEMA, "custom-keybindings")
