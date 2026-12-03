"""The HeyMa window: Settings, Telephony and a live Logs tail, opened from the tray.

    python3 -m wax.heyma_window [--page settings|telephony|logs]

GTK 4 + libadwaita, in its OWN process. The tray is GTK 3 (libappindicator has
no GTK 4 build) and the two toolkits cannot share an interpreter, so the tray
spawns this module instead of building a window itself. `Adw.Application`
makes it single-instance over D-Bus: clicking "Settings" again presents the
open window rather than stacking a second one.

The window owns no pipeline state. Every read and every change goes through the
same `wax` CLI the tray and n8n use (`bin/wax` beside this component, never a
PATH lookup), so Wax keeps owning every mutation:

    Clear finished      wax queue --clear-completed
    Retry failed        wax retry --all
    pass switches       wax ep enable|disable <slug>   (var/settings.json overlay)
    background worker   wax pipeline enable|disable
    Logs                journalctl --user -f -u waxd.service ...

Layout: a collapsible left drawer (Adw.OverlaySplitView; F9 or the header
button toggles it, and it folds into an overlay on a narrow window) beside a
full-width content area. Every page scrolls vertically and never horizontally.

Pure helpers (row shaping, log-line levels) sit at module level with no `gi`
import so the test suite can exercise them under mise's Python, which has no gi.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from . import component, paths
from . import telephony_presentation as phone

APP_ID = "sh.delo.HeyMa"
WAX_CLI = component.ROOT / "bin" / "wax"
TELEPHONY_REFRESH_MS = 2000
MAX_LOG_LINES = 5000
LOG_BACKLOG = 400

# (label, systemd user units). The first is the default: waxd is the single
# owner of the pipeline, so "current Wax activity" is its journal.
LOG_SOURCES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("waxd", ("waxd.service",)),
    ("All Wax services", ("waxd.service", "wax-capture-guard.service", "wax-alert.service",
                          "telnyx-s3-intake.service", "telnyx-s3-intake-alert.service",
                          "syncthing-audio-policy.service")),
)

PAGES = (
    ("settings", "Wax", "emblem-system-symbolic"),
    ("vinyl", "Vinyl", "audio-input-microphone-symbolic"),
    ("phonograph", "Phonograph", "applications-internet-symbolic"),
    ("telephony", "Telephony", "call-start-symbolic"),
    ("logs", "Logs", "utilities-terminal-symbolic"),
)

_ERROR = re.compile(r"\b(ERROR|CRITICAL|Traceback|Exception)\b")
_WARN = re.compile(r"\bWARNING\b|\bWARN\b")


# The logo's two inks: terracotta "Hey" (#c37f60) and parchment "Ma!" (#e8d7b0).
# The accent is the terracotta darkened until white text on it clears WCAG AA
# (4.57:1). Only the background is set: libadwaita derives the standalone
# `--accent-color` from it per colour scheme, so text accents stay legible on
# light and dark without a media query (Adw's forced schemes do not reach CSS
# `prefers-color-scheme`, so one would silently pick the wrong branch).
#
# Parchment on a light sidebar all but vanishes, so the wordmark always sits on
# a warm dark card: parchment 10.4:1 and terracotta 4.59:1 on it, in either scheme.
STYLESHEET = """
:root {
  --accent-bg-color: #b0603f;
  --accent-fg-color: #ffffff;
}
.heyma-brand {
  margin: 6px 12px 12px 12px;
  padding: 14px 16px;
  border-radius: 12px;
  background-color: #2f2622;
}
/* The system monospace face at full UI size wraps a log line into five; a tail
   wants density. */
.heyma-log { font-size: 80%; }
"""


# ------------------------------------------------------------ pure helpers ----

def log_level(line: str) -> str:
    """'error', 'warn' or 'info' for one journal line (drives its colour)."""
    if _ERROR.search(line):
        return "error"
    if _WARN.search(line):
        return "warn"
    return "info"


_JOURNAL_LINE = re.compile(
    r"^(?P<stamp>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\S*\s+\S+\s+"
    r"(?P<unit>[^\s\[:]+)(?:\[\d+\])?:\s?(?P<message>.*)$")


def split_journal_line(line: str) -> tuple[str, str, str]:
    """(stamp, unit, message) from one `journalctl -o short-iso` line.

    The host and pid are dropped — one machine, and the pid is noise in a tail;
    the stamp loses its year and offset ("11-02 14:39:50"). A line that is not
    journal-shaped (journalctl's own "-- No entries --", a continuation) comes
    back whole as the message.
    """
    match = _JOURNAL_LINE.match(line)
    if not match:
        return "", "", line
    stamp = match["stamp"][5:].replace("T", " ")
    return stamp, match["unit"], match["message"]


def journal_argv(units: tuple[str, ...], backlog: int = LOG_BACKLOG) -> list[str]:
    argv = ["journalctl", "--user", "--follow", "--no-pager", "--output=short-iso",
            f"--lines={int(backlog)}"]
    for unit in units:
        argv += ["--unit", unit]
    return argv


def finished_count(queue_rows: list[dict[str, Any]]) -> int:
    """Rows `wax queue --clear-completed` would hide: the completed ones."""
    return sum(1 for row in queue_rows or [] if row.get("state") == "complete")


def failed_count(queue_rows: list[dict[str, Any]]) -> int:
    return sum(1 for row in queue_rows or [] if row.get("state") in ("failed", "suspect"))


def pipeline_membership(catalog: dict[str, Any]) -> dict[str, list[str]]:
    """{slug: [enabled compiled pipelines whose frozen graph holds it]}."""
    out: dict[str, list[str]] = {}
    pipelines = ((catalog or {}).get("pipelines") or {}).get("pipelines") or []
    for pipeline in pipelines:
        if not pipeline.get("enabled"):
            continue
        for node in pipeline.get("nodes") or []:
            slug = node.get("slug")
            if slug:
                out.setdefault(slug, []).append(str(pipeline.get("name")))
    return {slug: sorted(names) for slug, names in out.items()}


def pass_rows(ep_rows: list[dict[str, Any]], catalog: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Shape `wax ep list` rows for the Enrichment passes section.

    `active` are passes that can run today: enabled in passes.d or frozen into
    an enabled compiled pipeline. Their switch is the operator overlay. The rest
    are `inactive` — listed so the section is the whole registry, but with no
    switch, because flipping the overlay on a pass no plan contains does nothing.
    """
    membership = pipeline_membership(catalog)
    active, inactive = [], []
    for row in ep_rows or []:
        slug = row.get("slug")
        if not slug:
            continue
        description = str(row.get("description") or "").strip().splitlines()
        runs_in = membership.get(slug, [])
        bits = []
        if description:
            bits.append(description[0])
        meta = [f"v{row.get('version', 1)}"]
        if runs_in:
            meta.append("runs in " + ", ".join(runs_in))
        elif row.get("enabled") and row.get("auto"):
            meta.append("registry plan")
        elif row.get("enabled"):
            meta.append("manual")
        if row.get("failed"):
            meta.append(f"{row['failed']} failing")
        if row.get("quarantined"):
            meta.append(f"quarantined: {row['quarantined']}")
        shaped = {
            "slug": slug,
            "title": slug,
            "subtitle": "\n".join([*bits, " · ".join(meta)]),
            "operator_enabled": bool(row.get("operator_enabled", True)),
            "pipelines": runs_in,
            "failed": int(row.get("failed") or 0),
        }
        if row.get("enabled") or runs_in:
            active.append(shaped)
        else:
            shaped["subtitle"] = "\n".join(
                [*bits, f"enabled: false in {Path(str(row.get('path') or slug)).name}"])
            inactive.append(shaped)
    return {"active": active, "inactive": inactive}


def wax(*args: str, timeout: float = 120) -> tuple[bool, Any, str]:
    """Run `bin/wax --json ARGS`. Returns (ok, parsed stdout or None, error text)."""
    try:
        proc = subprocess.run([str(WAX_CLI), "--json", *args], capture_output=True, text=True,
                              timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, None, f"{type(exc).__name__}: {exc}"
    data = None
    if proc.stdout.strip():
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            data = proc.stdout
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        return False, data, err[-1] if err else f"wax {' '.join(args)} exited {proc.returncode}"
    return True, data, ""


# --------------------------------------------------------------------- GTK ----

def _load_gtk():
    global GLib, GObject, Gio, Gtk, Gdk, Adw, Pango
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango  # noqa: F401


GLib = GObject = Gio = Gtk = Gdk = Adw = Pango = None


def _background(work: Callable[[], Any], done: Callable[[Any], None]) -> None:
    """Run `work` off the main loop; hand its result to `done` on it."""
    def runner():
        try:
            result = work()
        except Exception as exc:
            result = (False, None, f"{type(exc).__name__}: {exc}")
        GLib.idle_add(lambda: (done(result), False)[1])
    threading.Thread(target=runner, daemon=True).start()


def _markup(text: str) -> str:
    """Adw rows parse titles/subtitles as Pango markup; pass text through safely."""
    return GLib.markup_escape_text(str(text))


def _scroller(child) -> "Gtk.ScrolledWindow":
    """Vertical-only scrolling: the content is full width and never pans sideways."""
    scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                  vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                  hexpand=True, vexpand=True)
    scroller.set_child(child)
    return scroller


class SettingsPage:
    def __init__(self, toast: Callable[[str], None]):
        self.toast = toast
        self._pass_rows: list[Any] = []
        self._syncing = False

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24,
                       margin_top=24, margin_bottom=24, margin_start=24, margin_end=24,
                       hexpand=True)
        self.widget = _scroller(body)

        # -- Tray -----------------------------------------------------------
        tray = Adw.PreferencesGroup(title="Tray",
                                    description="The Wax tray's Queue submenu.")
        self.clear_row = Adw.ActionRow(title="Clear finished items",
                                       subtitle="Hide completed rows from the tray queue. "
                                                "Notes, audio and ledger history are kept.")
        self.clear_button = Gtk.Button(label="Clear", valign=Gtk.Align.CENTER)
        self.clear_button.add_css_class("suggested-action")
        self.clear_button.connect("clicked", self._clear_finished)
        self.clear_row.add_suffix(self.clear_button)
        tray.add(self.clear_row)

        self.retry_row = Adw.ActionRow(title="Retry failed items",
                                       subtitle="Requeue every failed or suspect inbox item.")
        self.retry_button = Gtk.Button(label="Retry", valign=Gtk.Align.CENTER)
        self.retry_button.connect("clicked", self._retry_failed)
        self.retry_row.add_suffix(self.retry_button)
        tray.add(self.retry_row)
        body.append(tray)

        # -- Enrichment passes ------------------------------------------------
        self.passes_group = Adw.PreferencesGroup(
            title="Enrichment passes",
            description="A pass switched off is recorded as skipped (operator_disabled) on every "
                        "new transcript and document, in every pipeline, until switched back on. "
                        "Notes already enriched are not touched.")
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER,
                             tooltip_text="Reload passes")
        refresh.add_css_class("flat")
        refresh.connect("clicked", lambda *_: self.refresh())
        self.passes_group.set_header_suffix(refresh)
        body.append(self.passes_group)

        # -- Pipeline -----------------------------------------------------------
        pipeline = Adw.PreferencesGroup(title="Pipeline")
        self.worker_row = Adw.SwitchRow(
            title="Background worker",
            subtitle="Drain the inbox and sweep failed passes on their own "
                     "(wax pipeline enable|disable). Off: nothing processes until `wax drain`.")
        self.worker_row.connect("notify::active", self._worker_toggled)
        pipeline.add(self.worker_row)
        for title, where in (("Wax root", paths.AUDIO), ("Inbox", paths.INBOX),
                             ("Transcripts vault", paths.VAULT)):
            row = Adw.ActionRow(title=title, subtitle=str(where))
            row.add_css_class("property")
            button = Gtk.Button(icon_name="folder-open-symbolic", valign=Gtk.Align.CENTER,
                                tooltip_text=f"Open {where}")
            button.add_css_class("flat")
            button.connect("clicked", lambda _b, p=where: Gio.AppInfo.launch_default_for_uri(
                Gio.File.new_for_path(str(p)).get_uri(), None))
            row.add_suffix(button)
            pipeline.add(row)
        body.append(pipeline)

        watch = Adw.PreferencesGroup(title="Watch folders",
                                     description="Closed recordings are copied automatically by Wax; sources stay in place. One folder per line.")
        self.watch_entry = Gtk.TextView(monospace=True, wrap_mode=Gtk.WrapMode.NONE,
                                        height_request=90)
        watch.add(self.watch_entry)
        watch_button = Gtk.Button(label="Save folders", halign=Gtk.Align.END)
        watch_button.connect("clicked", self._save_watch)
        watch.add(watch_button)
        self.watch_error = Gtk.Label(xalign=0, wrap=True)
        watch.add(self.watch_error)
        body.append(watch)

        hotkey = Adw.PreferencesGroup(title="Recorder shortcut",
                                      description="GNOME custom shortcut invoking the existing wax-toggle. Example: &lt;Control&gt;backslash (GTK accelerator syntax)")
        self.hotkey_entry = Gtk.Entry()
        hotkey.add(self.hotkey_entry)
        hotkey_button = Gtk.Button(label="Save shortcut", halign=Gtk.Align.END)
        hotkey_button.connect("clicked", self._save_hotkey)
        hotkey.add(hotkey_button)
        self.hotkey_error = Gtk.Label(xalign=0, wrap=True)
        hotkey.add(self.hotkey_error)
        body.append(hotkey)
        self._refresh_extra()

    def _refresh_extra(self):
        def done(result):
            if not isinstance(result, tuple) or len(result) != 2:
                self.watch_error.set_text(f"Cannot load settings: {result}")
                return
            watch, hotkey = result
            if watch[0] and isinstance(watch[1], list):
                self.watch_entry.get_buffer().set_text("\n".join(watch[1]))
            else:
                self.watch_error.set_text(f"Cannot load folders: {watch[2]}")
            if hotkey[0] and isinstance(hotkey[1], dict):
                self.hotkey_entry.set_text(hotkey[1].get("binding", ""))
            else:
                self.hotkey_error.set_text(f"Shortcut unavailable: {hotkey[2]}")
        _background(lambda: (wax("watch-folders"), shell_cli("hotkey", "--json")), done)

    def _save_watch(self, _button):
        buf = self.watch_entry.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        folders = [line.strip() for line in text.splitlines() if line.strip()]
        def done(result):
            ok, data, error = result
            self.watch_error.set_text("Saved; Wax automatically copies closed recordings; source audio stays in place." if ok else
                                      f"Folders unchanged: {error}")
            if ok:
                self.watch_entry.get_buffer().set_text("\n".join(data))
        _background(lambda: wax("watch-folders", "--set", *folders), done)

    def _save_hotkey(self, _button):
        binding = self.hotkey_entry.get_text().strip()
        def done(result):
            ok, data, error = result
            self.hotkey_error.set_text("Shortcut saved" if ok else f"Shortcut save failed: {error}")
            if ok:
                self.hotkey_entry.set_text(data.get("binding", binding))
        _background(lambda: shell_cli("hotkey", "--set", binding, "--json"), done)

    # -- data -------------------------------------------------------------------
    def refresh(self) -> None:
        def work():
            return {
                "ep": wax("ep", "list"),
                "catalog": wax("catalog"),
                "queue": wax("queue"),
                "worker": wax("pipeline", "status"),
            }
        _background(work, self._apply)

    def _apply(self, got: dict[str, tuple[bool, Any, str]]) -> None:
        ok, queue_rows, _ = got["queue"]
        rows = queue_rows if ok and isinstance(queue_rows, list) else []
        finished, failed = finished_count(rows), failed_count(rows)
        self.clear_row.set_subtitle(
            f"{finished} finished item(s) in the tray. Hides them from the queue; "
            "notes, audio and ledger history are kept." if ok else
            _markup(f"queue unavailable: {got['queue'][2]}"))
        self.clear_button.set_sensitive(ok and finished > 0)
        self.retry_row.set_subtitle(f"{failed} failed or suspect inbox item(s)." if ok
                                    else "queue unavailable")
        self.retry_button.set_sensitive(ok and failed > 0)

        ok_w, worker, _ = got["worker"]
        self._syncing = True
        self.worker_row.set_active(bool(ok_w and isinstance(worker, dict) and worker.get("enabled")))
        self.worker_row.set_sensitive(ok_w)
        self._syncing = False

        for row in self._pass_rows:
            self.passes_group.remove(row)
        self._pass_rows = []
        ok_e, ep_rows, err = got["ep"]
        catalog = got["catalog"][1] if got["catalog"][0] and isinstance(got["catalog"][1], dict) else {}
        if not ok_e or not isinstance(ep_rows, list):
            row = Adw.ActionRow(title="Passes unavailable", subtitle=_markup(err or "wax ep list failed"))
            self._add_pass_row(row)
            return
        shaped = pass_rows(ep_rows, catalog)
        for entry in shaped["active"]:
            row = Adw.SwitchRow(title=entry["title"], subtitle=_markup(entry["subtitle"]))
            row.set_active(entry["operator_enabled"])
            row.connect("notify::active", self._pass_toggled, entry["slug"])
            self._add_pass_row(row)
        if shaped["inactive"]:
            expander = Adw.ExpanderRow(
                title=f"Not in any plan ({len(shaped['inactive'])})",
                subtitle="Disabled in passes.d and absent from every compiled pipeline.")
            for entry in shaped["inactive"]:
                child = Adw.ActionRow(title=entry["title"], subtitle=_markup(entry["subtitle"]))
                child.add_css_class("dim-label")
                expander.add_row(child)
            self._add_pass_row(expander)

    def _add_pass_row(self, row) -> None:
        self.passes_group.add(row)
        self._pass_rows.append(row)

    # -- actions ---------------------------------------------------------------
    def _clear_finished(self, button) -> None:
        button.set_sensitive(False)

        def done(result):
            ok, _data, err = result
            self.toast("Finished items cleared from the tray" if ok else f"Clear failed: {err}")
            self.refresh()
        _background(lambda: wax("queue", "--clear-completed"), done)

    def _retry_failed(self, button) -> None:
        button.set_sensitive(False)

        def done(result):
            ok, data, err = result
            n = len(data) if ok and isinstance(data, list) else 0
            self.toast(f"Requeued {n} item(s)" if ok else f"Retry failed: {err}")
            self.refresh()
        _background(lambda: wax("retry", "--all"), done)

    def _pass_toggled(self, row, _pspec, slug: str) -> None:
        enabled = row.get_active()
        row.set_sensitive(False)

        def done(result):
            ok, _data, err = result
            row.set_sensitive(True)
            if ok:
                self.toast(f"{slug} switched {'on' if enabled else 'off'}")
                return
            self.toast(f"{slug}: {err}")
            # Put the switch back where Wax says it is, without re-firing.
            row.handler_block_by_func(self._pass_toggled)
            row.set_active(not enabled)
            row.handler_unblock_by_func(self._pass_toggled)
        _background(lambda: wax("ep", "enable" if enabled else "disable", slug), done)

    def _worker_toggled(self, row, _pspec) -> None:
        if self._syncing:
            return
        enabled = row.get_active()
        row.set_sensitive(False)

        def done(result):
            ok, _data, err = result
            row.set_sensitive(True)
            self.toast(("Background worker on" if enabled else "Background worker off")
                       if ok else f"Worker: {err}")
            if not ok:
                self._syncing = True
                row.set_active(not enabled)
                self._syncing = False
        _background(lambda: wax("pipeline", "enable" if enabled else "disable"), done)


def telephony_config(*args: str) -> tuple[bool, Any, str]:
    """Use the local, self-locating core CLI; never a provider API or PATH lookup."""
    try:
        proc = subprocess.run([str(phone.TELEPHONY_CLI), "--json", "config", *args],
                              capture_output=True, text=True, timeout=5)
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        if proc.returncode:
            return False, data, (proc.stderr or proc.stdout or "config failed").strip()[:250]
        return True, data, ""
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return False, None, f"{type(exc).__name__}: {exc}"


def shell_cli(*args: str) -> tuple[bool, Any, str]:
    command = component.ROOT.parent.parent / "bin" / "heyma"
    try:
        proc = subprocess.run([str(command), *args], capture_output=True, text=True, timeout=12)
        data = json.loads(proc.stdout) if proc.stdout.strip() else None
        if proc.returncode:
            return False, data, (proc.stderr or proc.stdout or "HeyMa command failed").strip()
        return True, data, ""
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, None, f"{type(exc).__name__}: {exc}"


def _shell_adapters():
    root = component.ROOT.parent.parent / "components" / "heyma-shell"
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from heyma_shell import adapters
    return adapters


def vinyl_cli(*args: str) -> tuple[bool, Any, str]:
    adapters = _shell_adapters()
    command = adapters.vinyl_command(adapters.Context())
    if command is None:
        return False, None, "Vinyl CLI not installed"
    try:
        proc = subprocess.run([*command, *args], capture_output=True, text=True, timeout=15)
        if proc.returncode:
            return False, None, f"Vinyl command exited {proc.returncode}; check Vinyl client setup"
        return True, json.loads(proc.stdout) if args == ("status",) else None, ""
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return False, None, f"{type(exc).__name__}: {exc}"


_CLIENT_LABEL = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


def vinyl_endpoint(text: str) -> str:
    host, sep, port = text.strip().rpartition(":")
    if not sep or len(host) > 253 or not all(_CLIENT_LABEL.fullmatch(label) for label in host.split(".")) \
            or not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535 \
            or (host.replace(".", "").isdigit()):
        raise ValueError("Use a DNS hostname:port, for example server.example:7733")
    return f"{host}:{int(port)}"


def vinyl_pairing_ready(home: Path) -> bool:
    """Readiness by metadata only; never open or inspect credential bytes."""
    token = home / ".config/vinyl/token"
    try:
        return token.is_file() and token.stat().st_size > 0
    except OSError:
        return False


class VinylPage:
    def __init__(self):
        self.widget = _scroller(body := Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                                                margin_top=24, margin_bottom=24, margin_start=24, margin_end=24))
        group = Adw.PreferencesGroup(title="Vinyl", description="Live dictation client; saving never restarts it")
        self.state = Adw.ActionRow(title="Checking client…")
        group.add(self.state)
        assert Gtk is not None
        self.runtime_error = Gtk.Label(xalign=0, wrap=True)
        group.add(self.runtime_error)
        self.pairing = Adw.ActionRow(title="Pairing")
        group.add(self.pairing)
        self.endpoint = Gtk.Entry(placeholder_text="server.example:7733")
        group.add(self.endpoint)
        button = Gtk.Button(label="Save server (restart client after dictation)", halign=Gtk.Align.END)
        button.connect("clicked", self.save)
        group.add(button)
        self.login = Adw.SwitchRow(title="Start client at login", subtitle="Future logins only; does not stop dictation")
        self.login.connect("notify::active", self._login)
        group.add(self.login)
        trace = Gtk.Button(label="Copy trace reference", halign=Gtk.Align.START)
        trace.connect("clicked", self._copy_trace)
        group.add(trace)
        log = Gtk.Button(label="Open client log", halign=Gtk.Align.START)
        log.connect("clicked", self._open_log)
        group.add(log)
        self.error = Gtk.Label(xalign=0, wrap=True)
        group.add(self.error)
        body.append(group)
        self._syncing = False
        self.trace_ref = ""
        self._loaded_endpoint = ""
        self._loading = False
        self._refresh_source = None
        self.widget.connect("map", lambda *_: self.start())
        self.widget.connect("unmap", lambda *_: self.stop())
        self.refresh()

    def start(self):
        assert GLib is not None
        if self._refresh_source is None:
            self._refresh_source = GLib.timeout_add(1000, self._tick)
        self.refresh()

    def stop(self):
        assert GLib is not None
        if self._refresh_source is not None:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = None

    def _tick(self):
        self.refresh()
        return True

    def _apply_status(self, status):
        ok, snap, error = status
        snap = snap if isinstance(snap, dict) else {}
        runtime_error = str(snap.get("last_error") or "")
        listening = ok and snap.get("state") in ("listening", "stopping")
        self.state.set_title("Listening (degraded)" if listening and runtime_error else
                             "Listening" if listening else "Client degraded" if ok and runtime_error else
                             "Ready" if ok else "Client unavailable")
        self.state.set_subtitle(_markup(str(snap.get("server") or "Client answered") if ok else error))
        self.runtime_error.set_text(runtime_error if ok else error)
        self.trace_ref = str(snap.get("trace_ref") or "") if ok else ""

    def refresh(self):
        if getattr(self, "_loading", False):
            return
        self._loading = True
        def work():
            status = vinyl_cli("status")
            adapters = _shell_adapters()
            ctx = adapters.Context()
            config_path = ctx.home / ".config/vinyl/client.json"
            config = ctx.read_json(config_path)
            if config is None and config_path.exists():
                raise ValueError(f"Cannot read Vinyl client configuration: {config_path}; fix client.json")
            config = config or {}
            if not isinstance(config, dict) or not isinstance(config.get("server", ""), str):
                raise ValueError(f"Invalid Vinyl client configuration: {config_path}; fix client.json")
            paired = vinyl_pairing_ready(ctx.home)
            login = subprocess.run(["systemctl", "--user", "is-enabled", "vinyld-client.service"],
                                   capture_output=True, text=True, timeout=8)
            return status, config.get("server", ""), paired, login.stdout.strip() == "enabled", login.stderr.strip()
        def done(result):
            self._loading = False
            if len(result) == 3 and result[0] is False:
                self._apply_status(result)
                return
            status, endpoint, paired, login, login_error = result
            self._apply_status(status)
            if login_error:
                self.runtime_error.set_text(self.runtime_error.get_text() + f"\nStartup status unavailable: {login_error}")
            self.pairing.set_subtitle("Pairing file ready (connection not verified)" if paired else
                                      "Pairing file missing, empty or unavailable")
            if self.endpoint.get_text() == self._loaded_endpoint:
                self.endpoint.set_text(str(endpoint))
            self._loaded_endpoint = str(endpoint)
            self._syncing = True
            self.login.set_active(login)
            self.login.set_sensitive(not login_error)
            self._syncing = False
        _background(work, done)

    def save(self, _button):
        try:
            endpoint = vinyl_endpoint(self.endpoint.get_text())
        except ValueError as exc:
            self.error.set_text(str(exc)); return
        def done(result):
            self.error.set_text("Saved for next client restart; current dictation unchanged." if result[0] else
                                f"Server unchanged: {result[2]}")
            if result[0]:
                self._loaded_endpoint = endpoint
        _background(lambda: vinyl_cli("setup", "--mode", "client", "--server", endpoint, "--no-enable"), done)

    def _login(self, row, _pspec):
        if self._syncing:
            return
        enabled = row.get_active()
        def work():
            result = subprocess.run(["systemctl", "--user", "enable" if enabled else "disable",
                                     "vinyld-client.service"], capture_output=True, text=True, timeout=8)
            return result.returncode == 0, None, result.stderr.strip()
        def done(result):
            self.error.set_text("Login preference saved; client unchanged" if result[0] else
                                f"Login preference unchanged: {result[2]}")
            if not result[0]:
                self._syncing = True; row.set_active(not enabled); self._syncing = False
        _background(work, done)

    def _copy_trace(self, _button):
        # A click asks the client again; never copy a cached, possibly stale ID.
        def done(result):
            self._apply_status(result)
            if not self.trace_ref:
                self.error.set_text("No live trace reference available"); return
            assert Gdk is not None
            Gdk.Display.get_default().get_clipboard().set(self.trace_ref)
            self.error.set_text("Trace reference copied")
        _background(lambda: vinyl_cli("status"), done)

    def _open_log(self, _button):
        log = Path.home() / ".local/state/vinyl/client.log"
        if log.is_file():
            try:
                Gio.AppInfo.launch_default_for_uri(log.as_uri(), None)
            except GLib.Error as exc:
                self.error.set_text(f"Cannot open client log: {exc.message}")
        else:
            self.error.set_text("Client log: journalctl --user -u vinyld-client.service")


class PhonographPage:
    def __init__(self):
        self.widget = _scroller(body := Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                                                margin_top=24, margin_start=24, margin_end=24))
        group = Adw.PreferencesGroup(title="Phonograph", description="Hosted service; no local installation")
        self.status = Adw.ActionRow(title="Checking hosted service…")
        group.add(self.status)
        button = Gtk.Button(label="Open Phonograph", halign=Gtk.Align.START)
        button.connect("clicked", self.open)
        group.add(button)
        self.error = Gtk.Label(xalign=0, wrap=True)
        group.add(self.error)
        body.append(group)
        self.url = ""
        self.refresh()

    def refresh(self):
        def work():
            adapters = _shell_adapters()
            return adapters.phonograph_adapter(adapters.Context())
        def done(row):
            if not isinstance(row, dict):
                self.status.set_title("Unavailable"); self.error.set_text(str(row)); return
            self.url = row.get("detail", {}).get("url", "")
            self.status.set_title("Healthy" if row["health"] == "ok" else "Unreachable")
            self.status.set_subtitle(row["summary"])
        _background(work, done)

    def open(self, _button):
        if not self.url:
            self.error.set_text("No hosted URL is configured"); return
        try:
            Gio.AppInfo.launch_default_for_uri(self.url, None)
        except GLib.Error as exc:
            self.error.set_text(f"Cannot open Phonograph: {exc.message}")


class TelephonyPage:
    """Read-only call display, except for explicit opt-in ringtone settings."""

    def __init__(self, toast: Callable[[str], None]):
        self.toast = toast
        self._syncing = False
        self._loading = False
        self._visible = False
        self._refresh_source = None
        self._generation = 0
        self._rows = []
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16,
                       margin_top=24, margin_bottom=24, margin_start=24, margin_end=24,
                       hexpand=True)
        self.widget = _scroller(body)
        self.banner = Adw.PreferencesGroup(title="Telephony", description=
                                           "Disabled by default. Shadow decisions never reject a call.")
        self.status = Adw.ActionRow(title="Loading Telephony…")
        self.banner.add(self.status)
        self.ring = Adw.SwitchRow(title="Play incoming call sound",
                                  subtitle="Off by default. This plays only in shadow mode; "
                                           "it never changes the phone's ring or recording.")
        self.ring.set_sensitive(False)
        self.ring.connect("notify::active", self._ring_changed)
        self.banner.add(self.ring)
        body.append(self.banner)
        self.calls = Adw.PreferencesGroup(title="Calls", description=
                                           "Phone events and audio processing are separate timelines.")
        body.append(self.calls)
        refresh = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER,
                             tooltip_text="Refresh calls")
        refresh.add_css_class("flat")
        refresh.connect("clicked", lambda *_: self.refresh())
        self.calls.set_header_suffix(refresh)

    def start(self) -> None:
        """Refresh while displayed; the single GLib source is removed on navigation."""
        if self._visible:
            return
        self._visible = True
        self._refresh_source = GLib.timeout_add(TELEPHONY_REFRESH_MS, self._refresh_tick)
        self.refresh()

    def stop(self) -> None:
        self._visible = False
        self._generation += 1  # discard any result returning after navigation/close
        if self._refresh_source is not None:
            GLib.source_remove(self._refresh_source)
            self._refresh_source = None

    def _refresh_tick(self) -> bool:
        if not self._visible:
            self._refresh_source = None
            return False
        self.refresh()
        return True

    def refresh(self) -> None:
        if not self._visible or self._loading:
            return
        self._loading = True
        generation = self._generation
        _background(lambda: wax("calls", "telephony", timeout=8),
                    lambda result: self._finish_refresh(result, generation))

    def _finish_refresh(self, result: tuple[bool, Any, str], generation: int) -> None:
        self._loading = False
        if not self._visible or generation != self._generation:
            return
        self._apply(result)

    def _apply(self, result: tuple[bool, Any, str]) -> None:
        ok, snapshot, error = result
        model = phone.presentation(snapshot if ok else None, datetime.now(timezone.utc))
        self.status.set_title(model["banner"])
        detail = error or "Local snapshot; no provider request from this page"
        if model["ring_enabled"]:
            unavailable = phone.playback_unavailable()
            if unavailable:
                detail += f" · Incoming sound unavailable: {unavailable}"
        self.status.set_subtitle(_markup(detail))
        self._syncing = True
        self.ring.set_active(model["ring_enabled"])
        self.ring.set_sensitive(model["available"])
        self._syncing = False
        for row in self._rows:
            self.calls.remove(row)
        self._rows = []
        for entry in model["calls"]:
            row = Adw.ExpanderRow(title=_markup(entry["title"]),
                                  subtitle=_markup(f"{entry['direction']} · {entry['from_number']} → "
                                                   f"{entry['to_number']} · {entry['screening']}"))
            for title, detail in (("Phone", entry["phone"]),
                                  ("Screening reason", entry["reason"] or "No reason"),
                                  ("Processing", entry["processing"])):
                row.add_row(Adw.ActionRow(title=title, subtitle=_markup(detail)))
            for warning in entry["warnings"]:
                row.add_row(Adw.ActionRow(title="Warning", subtitle=_markup(warning)))
            self.calls.add(row)
            self._rows.append(row)
        if not self._rows:
            row = Adw.ActionRow(title="No calls shown" if model["available"] else "Call history unavailable",
                                subtitle="No recent calls in the local snapshot" if model["available"] else
                                         "Cannot tell whether calls are present")
            self.calls.add(row)
            self._rows.append(row)

    def _ring_changed(self, row, _pspec) -> None:
        if self._syncing:
            return
        enabled = row.get_active()
        row.set_sensitive(False)
        def done(result):
            ok, _data, error = result
            self.toast(("Incoming call sound on" if enabled else "Incoming call sound off")
                       if ok else f"Ringtone: {error}")
            self.refresh()  # read back durable config; no daemon restart
        _background(lambda: telephony_config("--ring", "on" if enabled else "off"), done)


class LogsPage:
    """`journalctl --follow` into a text view, batched, colour-coded, capped."""

    def __init__(self):
        self.proc = None
        self.cancel = None
        self.pending: list[str] = []
        self.source_index = 0

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8,
                      margin_top=12, margin_bottom=12, margin_start=24, margin_end=24)
        self.source = Gtk.DropDown.new_from_strings([label for label, _ in LOG_SOURCES])
        self.source.set_tooltip_text("Which journal to tail")
        self.source.connect("notify::selected", self._source_changed)
        bar.append(self.source)
        self.follow = Gtk.ToggleButton(label="Follow", active=True,
                                       tooltip_text="Keep the newest line in view")
        self.follow.connect("toggled", lambda b: b.get_active() and self._scroll_to_end())
        bar.append(self.follow)
        clear = Gtk.Button(label="Clear", tooltip_text="Empty the view (the journal is untouched)")
        clear.connect("clicked", lambda *_: self.buffer.set_text(""))
        bar.append(clear)
        self.status = Gtk.Label(xalign=1, hexpand=True)
        self.status.add_css_class("dim-label")
        self.status.add_css_class("caption")
        bar.append(self.status)
        outer.append(bar)
        outer.append(Gtk.Separator())

        self.view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                 top_margin=12, bottom_margin=12, left_margin=24, right_margin=24)
        self.buffer = self.view.get_buffer()
        self.buffer.create_tag("error", foreground="#e01b24", weight=Pango.Weight.BOLD)
        self.buffer.create_tag("warn", foreground="#e5a50a")
        self.buffer.create_tag("stamp", foreground="#77767b")
        self.buffer.create_tag("unit", foreground="#3584e4")
        self.view.add_css_class("heyma-log")
        self.scroller = _scroller(self.view)
        self.scroller.get_vadjustment().connect("notify::upper", self._upper_changed)
        self.scroller.get_vadjustment().connect("notify::page-size", self._upper_changed)
        outer.append(self.scroller)
        self.widget = outer
        GLib.timeout_add(150, self._flush)

    # -- process -----------------------------------------------------------------
    def start(self) -> None:
        if self.proc is not None:
            return
        label, units = LOG_SOURCES[self.source_index]
        argv = journal_argv(units)
        try:
            self.proc = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE
                                           | Gio.SubprocessFlags.STDERR_MERGE)
        except GLib.Error as exc:
            self.status.set_label(f"journalctl unavailable: {exc.message}")
            self.proc = None
            return
        self.cancel = Gio.Cancellable()
        self.stream = Gio.DataInputStream.new(self.proc.get_stdout_pipe())
        self.status.set_label(f"live · {label}")
        self._read()

    def stop(self) -> None:
        if self.cancel is not None:
            self.cancel.cancel()
        if self.proc is not None:
            self.proc.force_exit()
        self.proc = self.cancel = None

    def _read(self) -> None:
        self.stream.read_line_async(GLib.PRIORITY_DEFAULT, self.cancel, self._on_line, self.proc)

    def _on_line(self, stream, result, proc) -> None:
        try:
            line, _length = stream.read_line_finish_utf8(result)
        except GLib.Error:
            return  # cancelled (source switch / window closed)
        if proc is not self.proc:
            return
        if line is None:
            self.status.set_label("journalctl ended")
            self.proc = None
            return
        self.pending.append(line)
        self._read()

    def _source_changed(self, dropdown, _pspec) -> None:
        self.source_index = int(dropdown.get_selected())
        self.stop()
        self.pending.clear()
        self.buffer.set_text("")
        self.start()

    # -- rendering -----------------------------------------------------------------
    def _flush(self) -> bool:
        if not self.pending:
            return True
        lines, self.pending = self.pending, []
        show_unit = len(LOG_SOURCES[self.source_index][1]) > 1
        for line in lines:
            level = log_level(line)
            stamp, unit, message = split_journal_line(line)
            if stamp:
                self.buffer.insert_with_tags_by_name(self.buffer.get_end_iter(), stamp + "  ", "stamp")
            if unit and show_unit:
                self.buffer.insert_with_tags_by_name(self.buffer.get_end_iter(), unit + "  ", "unit")
            end = self.buffer.get_end_iter()
            if level == "info":
                self.buffer.insert(end, message + "\n")
            else:
                self.buffer.insert_with_tags_by_name(end, message + "\n", level)
        overflow = self.buffer.get_line_count() - MAX_LOG_LINES
        if overflow > 0:
            start = self.buffer.get_start_iter()
            cut = self.buffer.get_iter_at_line(overflow)
            cut = cut[1] if isinstance(cut, tuple) else cut
            self.buffer.delete(start, cut)
        if self.follow.get_active():
            self._scroll_to_end()
        return True

    def _scroll_to_end(self) -> None:
        adj = self.scroller.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())

    def _upper_changed(self, adj, _pspec) -> None:
        # A TextView measures new lines lazily, so `upper` keeps growing for a
        # while after an insert; a one-shot scroll lands somewhere in the
        # middle of a fresh backlog. Following = chase every growth.
        if self.follow.get_active():
            adj.set_value(adj.get_upper() - adj.get_page_size())


def _brand():
    """The HeyMa wordmark at the head of the drawer; plain text if the asset is gone.

    A missing logo is cosmetic, so it never stops the window opening — but it
    says so in the drawer rather than quietly leaving a hole.
    """
    if component.LOGO.is_file():
        logo = Gtk.Picture.new_for_filename(str(component.LOGO))
        logo.set_content_fit(Gtk.ContentFit.CONTAIN)
        logo.set_can_shrink(True)
        logo.set_alternative_text("HeyMa")
        logo.set_size_request(-1, 96)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.add_css_class("heyma-brand")
        card.append(logo)
        return card
    title = Adw.WindowTitle(title="HeyMa", subtitle=f"logo missing: {component.LOGO.name}",
                            margin_bottom=12)
    return title


def install_style() -> None:
    """Load STYLESHEET once per display, above the theme and below user CSS."""
    display = Gdk.Display.get_default()
    if display is None or getattr(display, "_heyma_styled", False):
        return
    css = Gtk.CssProvider()
    css.load_from_string(STYLESHEET)
    Gtk.StyleContext.add_provider_for_display(display, css,
                                              Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    display._heyma_styled = True


class HeyMaWindow:
    def __init__(self, app, page: str = "settings"):
        install_style()
        self.window = Adw.ApplicationWindow(application=app, title="HeyMa",
                                            default_width=1100, default_height=760)
        self.window.set_size_request(360, 360)
        self.toasts = Adw.ToastOverlay()

        self.settings = SettingsPage(self.toast)
        self.vinyl = VinylPage()
        self.phonograph = PhonographPage()
        self.telephony = TelephonyPage(self.toast)
        self.logs = LogsPage()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                               hexpand=True, vexpand=True)
        self.stack.add_named(self.settings.widget, "settings")
        self.stack.add_named(self.vinyl.widget, "vinyl")
        self.stack.add_named(self.phonograph.widget, "phonograph")
        self.stack.add_named(self.telephony.widget, "telephony")
        self.stack.add_named(self.logs.widget, "logs")
        self.toasts.set_child(self.stack)

        # -- drawer -------------------------------------------------------------
        self.nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.nav.add_css_class("navigation-sidebar")
        self._nav_rows = {}
        for key, label, icon in PAGES:
            box = Gtk.Box(spacing=12, margin_top=6, margin_bottom=6, margin_start=6)
            box.append(Gtk.Image(icon_name=icon))
            box.append(Gtk.Label(label=label, xalign=0))
            row = Gtk.ListBoxRow(child=box)
            row.page_key = key
            self.nav.append(row)
            self._nav_rows[key] = row
        self.nav.connect("row-selected", self._nav_selected)

        sidebar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar(show_title=False)
        sidebar.add_top_bar(sidebar_header)
        drawer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        drawer.append(_brand())
        drawer.append(self.nav)
        sidebar.set_content(_scroller(drawer))

        # -- content ------------------------------------------------------------
        content = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.title = Adw.WindowTitle(title="Settings")
        header.set_title_widget(self.title)
        self.drawer_button = Gtk.ToggleButton(icon_name="sidebar-show-symbolic",
                                              tooltip_text="Toggle the drawer (F9)")
        header.pack_start(self.drawer_button)
        content.add_top_bar(header)
        content.set_content(self.toasts)

        self.split = Adw.OverlaySplitView(sidebar=sidebar, content=content,
                                          min_sidebar_width=180, max_sidebar_width=240)
        self.split.bind_property("show-sidebar", self.drawer_button, "active",
                                 GObject.BindingFlags.BIDIRECTIONAL
                                 | GObject.BindingFlags.SYNC_CREATE)
        self.window.set_content(self.split)

        # Narrow window: the drawer folds into an overlay instead of squeezing
        # the content, and starts hidden.
        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 600px"))
        breakpoint.add_setter(self.split, "collapsed", True)
        self.window.add_breakpoint(breakpoint)

        keys = Gtk.ShortcutController()
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("F9"),
            Gtk.CallbackAction.new(lambda *_: (self.split.set_show_sidebar(
                not self.split.get_show_sidebar()), True)[1])))
        keys.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("<Control>w"),
            Gtk.CallbackAction.new(lambda *_: (self.window.close(), True)[1])))
        self.window.add_controller(keys)
        self.window.connect("close-request", self._closing)

        self.show_page(page)
        self.settings.refresh()

    def toast(self, message: str) -> None:
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(message), timeout=4))

    def show_page(self, key: str) -> None:
        row = self._nav_rows.get(key) or self._nav_rows["settings"]
        self.nav.select_row(row)

    def _nav_selected(self, _listbox, row) -> None:
        if row is None:
            return
        key = row.page_key
        self.stack.set_visible_child_name(key)
        self.title.set_title(dict((k, label) for k, label, _ in PAGES)[key])
        if key != "telephony":
            self.telephony.stop()
        if key == "logs":
            self.logs.start()  # lazily: no journalctl until someone looks
        elif key == "settings":
            self.settings.refresh()
        elif key == "vinyl":
            self.vinyl.refresh()
        elif key == "phonograph":
            self.phonograph.refresh()
        elif key == "telephony":
            self.telephony.start()
        if self.split.get_collapsed():
            self.split.set_show_sidebar(False)

    def _closing(self, *_):
        self.vinyl.stop()
        self.telephony.stop()
        self.logs.stop()
        return False


def requested_page(arguments: list[str]) -> Optional[str]:
    """The `--page` an invocation asked for, or None when it named none.

    Parsed here rather than by argparse because it runs in the PRIMARY process
    on a remote caller's argv: a bad argument must be reported to that caller,
    never exit the window everyone is looking at.
    """
    pages = {key for key, _, _ in PAGES}
    for index, arg in enumerate(arguments):
        value = None
        if arg == "--page" and index + 1 < len(arguments):
            value = arguments[index + 1]
        elif arg.startswith("--page="):
            value = arg.split("=", 1)[1]
        if value is not None:
            if value not in pages:
                raise ValueError(f"--page must be one of {sorted(pages)}, not {value!r}")
            return value
    return None


def main(argv: Optional[list[str]] = None) -> int:
    _load_gtk()
    # The installed icon (deploy/install-desktop-entry) carries the app id, so
    # X11 window decorations find it too; Wayland docks read the .desktop file.
    Gtk.Window.set_default_icon_name(APP_ID)
    # HANDLES_COMMAND_LINE: a second `heyma --page logs` forwards its argv to
    # the primary. With plain `activate` only the signal crosses, so the page
    # the second caller asked for was silently dropped.
    app = Adw.Application(application_id=APP_ID,
                          flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
    state: dict[str, Any] = {}

    def command_line(application, cmdline) -> int:
        arguments = list(cmdline.get_arguments())[1:]
        try:
            page = requested_page(arguments)
        except ValueError as exc:
            # printerr is varargs and unbound in PyGObject; the _literal form
            # carries the message back to the caller's stderr.
            cmdline.printerr_literal(f"heyma: {exc}\n")
            return 2
        window = state.get("window")
        if window is None:
            window = state["window"] = HeyMaWindow(application, page or "settings")
        elif page:
            # A bare launch (the app grid, the dock) only raises the window; it
            # never yanks the operator off the page they are reading.
            window.show_page(page)
        window.window.present()
        return 0

    app.connect("command-line", command_line)

    def legacy_startup(application):
        assert Gio is not None
        # The pinned GTK3 launcher uses this ID. Own its activation name in
        # HeyMa so even a direct old bin/vinyl-settings invocation forwards
        # rather than creating a sibling window while HeyMa is running.
        legacy = Gio.Application(application_id="sh.delo.heyma.settings",
                                 flags=Gio.ApplicationFlags.FLAGS_NONE)
        def activate(_legacy):
            window = state.get("window")
            if window is None:
                window = state["window"] = HeyMaWindow(application, "vinyl")
            else:
                window.show_page("vinyl")
            window.window.present()
        legacy.connect("activate", activate)
        legacy.register(None)
        state["legacy_activation"] = legacy
    legacy_startup(app)
    return app.run([sys.argv[0], *(sys.argv[1:] if argv is None else argv)])


if __name__ == "__main__":
    raise SystemExit(main())
