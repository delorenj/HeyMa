"""Actual GTK4/DBus settings regression driver; run in private Xvfb + HOME.

The pytest wrapper owns the sandbox. This driver never uses operator services.
"""
import importlib.util
import json
import os
import shlex
import subprocess
import sys
import time
import wave
from importlib.machinery import SourceFileLoader
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "components/wax/src"), str(ROOT / "components/heyma-shell")]
from wax import heyma_window as h, watch_folders, paths, worker, ledger
from heyma_shell import hotkey

h._load_gtk()
home = Path.home()
config = home / ".config/vinyl/client.json"
config.parent.mkdir(parents=True)
original = {"server": "old.example:7733", "microphone": "fixture", "other": {"kept": True}}
config.write_text(json.dumps(original))
status = {"state": "idle", "server": "old.example:7733", "trace_ref": "old-trace"}
calls = []

def vinyl(*args):
    calls.append(args)
    if args == ("status",):
        return True, dict(status), ""
    # Fixture at the product CLI boundary; real installed CLI preservation is
    # separately covered by the reviewer's private socket walkthrough.
    if args[:3] == ("setup", "--mode", "client") and args[-1] == "--no-enable":
        doc = json.loads(config.read_text())
        doc["server"] = args[4]
        config.write_text(json.dumps(doc))
        return True, None, ""
    raise AssertionError(args)

h.vinyl_cli = vinyl
real_wax = h.wax

def wax(*args, **kwargs):
    if args[0] == "watch-folders":
        return real_wax(*args, **kwargs)
    return True, {"pipelines": {}} if args[0] == "catalog" else {"enabled": False} if args[0] == "pipeline" else [], ""

h.wax = wax
# Watch-folder and hotkey reads/saves use their real isolated CLI boundaries.
opened = []
patch.object(h.Gio.AppInfo, "launch_default_for_uri", side_effect=lambda uri, ctx: opened.append(uri) or True).start()

# Exercise GNOME's real isolated keyfile backend, including command dispatch
# through the existing tracked toggle source, with only its child wax mocked.
old, duplicate, other = [hotkey.BASE + p + "/" for p in ("old", "duplicate", "other")]
hotkey._run("set", hotkey.SCHEMA, "custom-keybindings", repr([old, duplicate, other]))
for p, cmd, key in ((old, str(ROOT / "components/wax/bin/wax-toggle"), "<Control>backslash"),
                    (duplicate, str(ROOT / "components/wax/bin/wax-toggle"), "<Shift>F8"),
                    (other, "/bin/true", "<Control>F8")):
    for k, v in (("name", "fixture"), ("command", cmd), ("binding", key)):
        hotkey._run("set", f"{hotkey.ENTRY}:{p}", k, repr(v))
binding = hotkey.save("<Control><Alt><Shift>F10", ROOT / "components/wax/bin/wax-toggle")
assert hotkey._paths() == [old, other]
assert hotkey._value(other, "binding") == "<Control>F8"
command = shlex.split(hotkey._value(old, "command"))
loader = SourceFileLoader("wax_toggle_fixture", command[0])
spec = importlib.util.spec_from_loader(loader.name, loader)
assert spec is not None
toggle = importlib.util.module_from_spec(spec)
loader.exec_module(toggle)
child_calls = []
def run(argv, **kwargs):
    child_calls.append(argv)
    return subprocess.CompletedProcess(argv, 0, '{"action":"started","target":"fixture"}', '')
with patch.object(toggle.subprocess, "run", side_effect=run):
    assert toggle.main() == 0
assert child_calls[0][1:] == ["--json", "rec", "toggle"]
assert child_calls[0][0] == str(ROOT / "components/wax/bin/wax")
assert json.loads(subprocess.check_output([str(ROOT / "bin/heyma"), "hotkey", "--json"], text=True))["binding"] == binding

source = home / "producer"
source.mkdir()
watch_folders.save([str(source)])
media = source / "fixture.wav"
with media.open("wb") as raw, wave.open(raw, "wb") as wav:
    wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
    wav.writeframes(b"\1\0" * 8000)
    raw.flush()
    assert watch_folders.copy_received() == []
subprocess.run([str(ROOT / "bin/wax"), "watch-folders", "--accept", str(media)], check=True, capture_output=True)
with patch.object(worker.dropoff, "copy_received", return_value=[]), patch.object(worker, "next_item", return_value=None) as selection:
    worker.run_once()
assert selection.called and (paths.INBOX / media.name).read_bytes() == media.read_bytes()
assert watch_folders.copy_received() == []
assert watch_folders.folders() == [str(source)]

results: dict[str, Any] = {"watch_acceptance_worker_parity": True, "hotkey_persistence_dispatch_dedup": True}
windows = []
Original = h.HeyMaWindow

class Window(Original):
    def __init__(self, app, page="settings"):
        super().__init__(app, page)
        windows.append(self)
        self.stage = 0
        self.deadline = time.monotonic() + 25
        self.changed = 0
        self.proc = None
        self.clip = None
        h.GLib.timeout_add(50, self.drive)

    def finish(self):
        self._closing()
        self.window.get_application().quit()
        return False

    def drive(self):
        try:
            return self.step()
        except BaseException as exc:
            results["error"] = f"{type(exc).__name__}: {exc}"
            import traceback
            traceback.print_exc()
            return self.finish()

    def step(self):
        assert time.monotonic() < self.deadline, f"timeout stage {self.stage}"
        if self.stage == 0:
            if self.vinyl._loading or self.vinyl.state.get_title() != "Ready":
                return True
            assert len(self.window.get_application().get_windows()) == 1
            self.vinyl.endpoint.set_text("unsaved.example:7788")
            status.update(state="listening", trace_ref="new-trace", last_error="fixture backend failed")
            self.changed = time.monotonic()
            self.stage = 1
        elif self.stage == 1:
            if self.vinyl.trace_ref != "new-trace":
                return True
            assert self.vinyl.state.get_title() == "Listening (degraded)"
            assert "fixture backend failed" in self.vinyl.runtime_error.get_text()
            assert self.vinyl.endpoint.get_text() == "unsaved.example:7788"
            self.vinyl.endpoint.set_text("")
            self.stage = 2
        elif self.stage == 2:
            if time.monotonic() - self.changed < 2.5:
                return True
            assert self.vinyl.endpoint.get_text() == ""  # clearing a draft is also unsaved
            self.vinyl.endpoint.set_text("new.example:7744")
            self.vinyl.save(None)
            self.stage = 3
        elif self.stage == 3:
            if not self.vinyl.error.get_text().startswith("Saved"):
                return True
            assert json.loads(config.read_text()) == {**original, "server": "new.example:7744"}
            self.vinyl.endpoint.set_text("https://bad")
            self.vinyl.save(None)
            assert "hostname:port" in self.vinyl.error.get_text()
            status["trace_ref"] = "click-fresh-trace"
            self.vinyl._copy_trace(None)
            self.stage = 4
        elif self.stage == 4:
            if self.vinyl.error.get_text() != "Trace reference copied":
                return True
            h.Gdk.Display.get_default().get_clipboard().read_text_async(None, self.clip_done)
            self.stage = 5
        elif self.stage == 5:
            if self.clip is None:
                return True
            assert self.clip == "click-fresh-trace"
            results["live_status_error_dirty_draft_fresh_clipboard"] = True
            self.show_page("phonograph")
            self.stage = 6
        elif self.stage == 6:
            if not self.phonograph.url:
                return True
            assert self.phonograph.status.get_title() == "Unreachable"
            self.phonograph.open(None)
            assert opened[-1] == os.environ["HEYMA_PHONOGRAPH_URL"]
            self.show_page("telephony")
            self.show_page("logs")
            self.show_page("settings")
            # Exact pinned GTK3 entrypoint passed by the wrapper, no Vinyl edits.
            self.proc = subprocess.Popen(["/usr/bin/python3", os.environ["HEYMA32_LEGACY"]], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.stage = 7
        elif self.stage == 7:
            assert self.proc is not None
            if self.proc.poll() is None:
                return True
            assert self.proc.returncode == 0, self.proc.communicate()
            if self.stack.get_visible_child_name() != "vinyl":
                return True
            assert len(self.window.get_application().get_windows()) == 1
            tree = subprocess.check_output(["xwininfo", "-root", "-tree"], text=True)
            assert "HeyMa — Vinyl Settings" not in tree
            results["exact_pinned_legacy_activation_same_window"] = True
            results["phonograph_unavailable_existing_routes"] = True
            self.show_page("settings")
            self.proc = subprocess.Popen([str(home / ".local/bin/vinyl-settings")], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.stage = 8
        elif self.stage in (8, 9):
            assert self.proc is not None
            if self.proc.poll() is None:
                return True
            assert self.proc.returncode == 0, self.proc.communicate()
            if self.stack.get_visible_child_name() != "vinyl":
                return True
            assert len(self.window.get_application().get_windows()) == 1
            if self.stage == 8:
                self.show_page("settings")
                self.proc = subprocess.Popen(["gio", "launch", str(home / ".local/share/applications/heyma-settings.desktop")],
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.stage = 9
            else:
                results["migrated_installed_command_and_desktop_same_window"] = True
                self.show_page("settings")
                gui_source = home / "gui-producer"
                gui_source.mkdir()
                self.gui_source = gui_source
                self.settings.watch_entry.get_buffer().set_text(str(gui_source))
                self.settings._save_watch(None)
                self.stage = 10
        elif self.stage == 10:
            if not self.settings.watch_error.get_text().startswith("Saved;"):
                return True
            assert watch_folders.folders() == [str(self.gui_source)]
            before = (paths.VAR / "settings.json").read_bytes()
            self.settings.watch_entry.get_buffer().set_text(str(paths.DROPOFF))
            self.settings._save_watch(None)
            self.settings_before = before
            self.stage = 11
        elif self.stage == 11:
            if not self.settings.watch_error.get_text().startswith("Folders unchanged:"):
                return True
            assert (paths.VAR / "settings.json").read_bytes() == self.settings_before
            self.settings._refresh_extra()
            self.settings.hotkey_entry.set_text("<Control>ThisKeyDoesNotExist")
            self.settings._save_hotkey(None)
            self.stage = 12
        elif self.stage == 12:
            if not self.settings.hotkey_error.get_text().startswith("Shortcut save failed:"):
                return True
            assert "accelerator" in self.settings.hotkey_error.get_text()
            self.settings.hotkey_entry.set_text("<Control><Alt><Shift>F11")
            self.settings._save_hotkey(None)
            self.stage = 13
        elif self.stage == 13:
            if self.settings.hotkey_error.get_text() != "Shortcut saved":
                return True
            self.saved_binding = self.settings.hotkey_entry.get_text()
            assert hotkey.current(ROOT / "components/wax/bin/wax-toggle") == self.saved_binding
            assert hotkey._paths() == [old, other]
            assert hotkey._value(other, "binding") == "<Control>F8"
            self.settings.watch_entry.get_buffer().set_text("")
            self.settings.hotkey_entry.set_text("")
            self.settings._refresh_extra()
            self.stage = 14
        elif self.stage == 14:
            buf = self.settings.watch_entry.get_buffer()
            if self.settings.hotkey_entry.get_text() != self.saved_binding or \
                    buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False) != str(self.gui_source):
                return True
            results["gui_watch_hotkey_save_error_reload"] = True
            return self.finish()
        return True

    def clip_done(self, clip, response):
        self.clip = clip.read_text_finish(response)

h.HeyMaWindow = Window
rc = h.main(["--page", "vinyl"])
print(json.dumps(results, sort_keys=True))
assert rc == 0 and "error" not in results and len(windows) == 1, results
