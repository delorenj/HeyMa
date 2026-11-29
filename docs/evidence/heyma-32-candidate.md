# HEYMA-32 candidate evidence (pre-independent review)

Branch `feature/heyma-32-one-settings-window`, based on `origin/main` 8fdd6586fe0167e9206cbf586d545cb5ab887064. No production service, audio, configuration, shortcut, or credentials were changed. Independent spec and quality reviews and merge remain the parent team's gates.

## Acceptance mapping

1. Tray Settings and Vinyl settings route to the same `sh.delo.HeyMa` GTK4 application; `--page` forwards to its primary process. The legacy sibling UI is not launched by the HeyMa tray.
2. Vinyl page uses Vinyl CLI status and `setup --mode client --server ... --no-enable` (existing preservation behavior), with hostname/port validation and no restart. It reads the client config for the saved endpoint and pairing-file presence (not token contents), toggles the existing login unit enable state, offers log and live trace copy, and shows a restart hint.
3. Phonograph page calls the shell's existing hosted health adapter and opens its configured hosted URL; unreachable is visible, no local service is installed.
4. `wax watch-folders` validates and persists source directories; waxd's existing `worker.run_once` intake copies media bytes into the inbox without moving/deleting source and never writes dropoff. Unit fixture demonstrates source/inbox byte parity and repeated-intake idempotence.
5. `heyma hotkey` edits GNOME custom keybindings using the tracked `wax-toggle` path. Tests exercise replacement, duplicate removal, unrelated binding retention, collision and unsupported-desktop refusal. This does not synthesize actual key events in a running GNOME desktop.
6. Telephony, Wax settings and Logs remain in the GTK stack; product errors are presented inline. No Vinyl Python internals imported and no second worker.
7. Shell route, CLI reference and design status updated together. Independent review has **not** happened yet.

## Commands and observed results

- `env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests -q --tb=line` in `components/heyma-shell`: **82 passed**.
- `env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests/heyma_window_test.py tests/watch_folders_test.py tests/skill_hub_test.py -q --tb=line` in `components/wax`: **28 passed**.
- Final Wax full suite: `env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests -q --tb=line` in `components/wax`: **1610 passed in 334.38 s**. Earlier pre-documentation run had 1609 passed and one expected hub CLI-reference failure; resolved before this final run.
- `skillex skill lint --path ../../skills/heyma` from `components/heyma-shell`: **clean** (31 Markdown files, 282 links).
- Isolated `xvfb-run -a dbus-run-session` with sandbox HOME/XDG and fixture product responses instantiated an actual `Adw.ApplicationWindow`, selected all five stack routes (`settings`, `vinyl`, `phonograph`, `telephony`, `logs`), displayed Vinyl invalid-input feedback and Phonograph `Unreachable`, and kept other pages responsive: **exit 0**. Private DBus portals emitted a mount/secret-service warning; window walkthrough passed.
- A second private Xvfb/DBus session launched actual `bin/heyma --page settings`, then separate `--page vinyl`, `--page phonograph`, `--page settings` invocations; all remote calls exited 0 while primary stayed alive. `xwininfo` returned zero windows titled *exactly* `HeyMa`, so the X11 window count was not conclusive; GApplication singleton routing is confirmed by forwarded invocations.

## Follow-up for review

Independent spec/quality reviewers should particularly inspect GNOME keybinding mutation rollback/error semantics, the watch-folder import's existing item identity behavior, and whether an installed Vinyl `vinyl-settings` desktop launcher (owned by the Vinyl submodule, not changed here) still opens its separate legacy window. No claim of legacy desktop launcher retirement or actual physical keypress validation is made.
