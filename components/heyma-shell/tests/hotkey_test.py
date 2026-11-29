"""Recorder binding replacement retains unrelated GNOME actions."""
from pathlib import Path
from unittest.mock import patch

import pytest

from heyma_shell import hotkey


def test_hotkey_replacement_and_refusal(tmp_path):
    toggle = tmp_path / "wax-toggle"
    toggle.write_text("#!/bin/sh\n")
    old = hotkey.BASE + "custom3/"
    unrelated = hotkey.BASE + "custom4/"
    duplicate = hotkey.BASE + "custom5/"
    slots = [old, unrelated, duplicate]
    values = {(old, "command"): str(toggle), (old, "binding"): "<Control>backslash",
              (unrelated, "command"): "other-command", (unrelated, "binding"): "<Alt>F7",
              (duplicate, "command"): str(toggle), (duplicate, "binding"): "<Shift>F8"}

    def run(*argv):
        if argv[:2] == ("set", hotkey.SCHEMA):
            slots[:] = list(__import__("ast").literal_eval(argv[3]))
        elif argv[0] == "set":
            path = argv[1].split(":", 1)[1]
            values[path, argv[2]] = argv[3]
        return ""

    with (patch.dict("os.environ", {"XDG_CURRENT_DESKTOP": "GNOME"}),
          patch.object(hotkey, "_paths", side_effect=lambda: list(slots)),
          patch.object(hotkey, "_value", side_effect=lambda path, key: values[path, key]),
          patch.object(hotkey, "_run", side_effect=run)):
        with pytest.raises(ValueError, match="another action"):
            hotkey.save("<Alt>F7", toggle)
        with pytest.raises(ValueError, match="accelerator"):
            hotkey.save("not-an-accelerator", toggle)
        assert hotkey.save("<Control><Alt>backslash", toggle) == "<Control><Alt>backslash"
        assert values[old, "command"] == str(toggle)
        assert slots == [old, unrelated]
        assert values[unrelated, "binding"] == "<Alt>F7"
    with patch.dict("os.environ", {"XDG_CURRENT_DESKTOP": "Hyprland"}):
        with pytest.raises(RuntimeError, match="GNOME"):
            hotkey.current(toggle)
