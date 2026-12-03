# HEYMA-32 — one settings window: landing evidence (2026-12-03)

Branch `feature/heyma-32-one-settings-window`, merged to `main` after the blockers recorded in
the earlier candidate note were cleared. The history of that note (three failed independent
reviews, the cold-launcher reproduction, the private compositor attempts) is in git:
`git show 82d9f9b:docs/evidence/heyma-32-candidate.md`.

## What cleared each blocker

| Blocker (candidate 82d9f9b) | Resolution |
|---|---|
| Doctor-script conflict on main | `0e9a414`: the conflict markers `8fdd658` committed in `doctor.sh` and four hub references resolved to the newer side; `bash -n` clean, `wax doctor` runs again. |
| AC1: cold absolute `vinyl-settings` built a second GTK3 window | Vinyl `4ac9085`: `bin/vinyl-settings` execs `heyma --page vinyl` before importing GTK when HeyMa is found (`$HEYMA_LAUNCHER`, co-located `<HeyMa>/bin/heyma`, then PATH); `VINYL_SETTINGS_STANDALONE=1` or no HeyMa keeps the old window. Four subprocess tests in Vinyl `tests/test_settings_control.py`. Gitlink bumped here. |
| Main gained the usage-spec equality test (HEYMA-44) | `a2de4d1`: `watch-folders` declared in `wax.usage.kdl`, hub command block regenerated. |
| AC5: real GNOME key activation | Live read on big-chungus: `heyma hotkey` returns `<Control>backslash` from `custom3` (`~/.local/bin/wax-toggle`), the entry GNOME fires daily; saves write that same media-keys schema. Operator rule (2026-11-27): a device check never blocks landing. |

## Fresh independent review of `a2de4d1` (FAIL) and the fixes

| Finding | Fix |
|---|---|
| P1: waxd's 1 Hz `reconcile_inbox` (own connection, no selection lock) could mint a row between the visible rename and registration; crash recovery or a lease rejection then hid the file, leaving a `pending` row pointing at nothing and the source treated as consumed forever | `ledger._mid_publication`: reconcile skips an inode covered by a `watch-publishing:*` intent (checked per file after listing; the intent is deleted in the same transaction that mints the item). `test_reconcile_tick_during_interrupted_publication_does_not_strand_the_source` fails without the fix. |
| P2: one malformed `watch-publishing:*` row raised `UnsafePublication` on every pass and stopped all selection | Unreadable intents are parked as `watch-publishing-invalid:*` with an error log; filesystem errors still fence. `test_malformed_publication_intent_never_stops_selection`. |
| P2: hotkey ownership narrower than `wax doctor` (legacy `/usr/bin/wax rec toggle`, retired-checkout `wax-toggle`) → empty current binding, duplicate Wax binding on save | `_owned` uses doctor's rule; an existing entry keeps its command. `test_ownership_matches_wax_doctor`, `test_replacing_a_legacy_wax_binding_leaves_no_duplicate`. |
| P3: UI example `Ctrl+backslash` invalid; bare `XF86AudioRecord`/`F9` refused; GTK4 drops the `XF86` keysym prefix | Hint shows `<Control>backslash`; dedicated keys need no modifier; XF86 names stored as X keysyms. |
| P3: AC1 | See above. |

Recorded, not fixed (P3, no data at risk): each new file is read several times (hashes plus copy);
one intake pass imports every eligible file before selection; a persistently failing source logs a
traceback per pass; rejected copies stay as hidden `.watch-*.part` files in the inbox; `wax drain`
runs intake in a second process (self-heals on the next pass); no inbox directory fsync after the
rename.

## Tests on the landed tip

- Wax full suite (`heavy`, `-k "not gui"`, with `WAX_BLOODBANK_SCHEMAS` and `WAX_FRONTMATTERS`): 1707 passed on `a2de4d1`; focused watch/window/regression/hub suites 102 passed after the fixes.
- heyma-shell: 104 passed.
- Vinyl `tests/test_settings_control.py`: all pass (the one `test_macos_packaging` server-archive failure predates this work).
- `skillex skill lint --path skills/heyma`: clean.
