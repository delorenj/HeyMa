# HEYMA-32 repaired candidate — independent re-review required

**Not landed or deployed.** The original `dd99d292f74c175a4d9f8910ea7e7a1aedb97d69` candidate failed independent spec and quality reviews. This branch repairs F1–F9, adds executable regressions and records the remaining upstream landing blocker below. Parent-coordinated independent reviewers must judge the replacement commit; the implementer does not claim those reviews passed.

- Branch: `feature/heyma-32-one-settings-window`
- Worktree: `/home/delorenj/HeyMa/.worktrees/feature-heyma-32-one-settings-window`
- Base / freshly fetched `origin/main`: `8fdd6586fe0167e9206cbf586d545cb5ab887064` (not `e49e9df`). No newer upstream repair was available at final fetch.
- Live ticket read: HEYMA-32 / `3fb8ad8b-5e8f-441b-854e-952950b8f7e0`, project `7485039f-85b0-47db-ad99-d11497f043d7`, workspace `33god`: **In Progress**, `agent:working`, `lifecycle:triaged`, `feature:heyma-shell`; no hold. Ticket fields/comments were not mutated.
- Scope: every Linux HeyMa host (`belsky-doctrine`), using existing Wax/Vinyl CLI boundaries, existing desktop installation, and GNOME keybindings. No product/settings framework and no Vinyl submodule writes.

## Repairs and permanent proof

| Finding | Repair | Permanent regression |
|---|---|---|
| F1: exact legacy GTK3 launcher still built another window | Existing HeyMa desktop installer atomically replaces user launchers/desktop entries with `bin/heyma --page vinyl`, retaining original bytes once as `.pre-heyma32`. Running HeyMa also owns `sh.delo.heyma.settings` as an activation alias to its Vinyl page. | `tests/heyma32_regression_test.py` runs the **exact pinned Vinyl installer/script** extracted read-only from gitlink `397ca8a7471428334b278ea88bdefa54109f8674`, then the HeyMa installer, launches both the migrated command/desktop and the unchanged pinned script beside HeyMa; one GTK4 window, no GTK3 sibling. Dry-run, backup and idempotence tested. |
| F2: stale state/trace; runtime error hidden by server | Visible Vinyl page polls status off the GTK thread, with one in-flight refresh. Dirty endpoint text (including empty draft) survives. Runtime error has its own label/degraded status, separate from mutation feedback. Trace copy asks the client again. | `tests/heyma32_gui_fixture.py`: idle → listening/new trace without navigation, dirty/cleared draft preservation, backend error visible with server, click-time clipboard contents. |
| F3: open producer copied twice | **Explicit completion contract**, not file-size stability: after closing a recording, run `wax watch-folders --accept /absolute/source/clip.wav`. CLI atomically publishes a full-SHA256 and inode-bound `.wax-ready.json`. Only waxd's existing intake owner imports accepted matching bytes. GUI and hub expose this prerequisite. | Growing/open WAV ignored at both snapshots; accept after close gives one ledger item/source-inbox byte parity; changed acceptance refuses until explicit reaccept. |
| F4: broken folder stalls existing inbox | Catch/log validation/listing/acceptance errors per folder/file; continue other sources and existing inbox selection. | Injected `PermissionError` still reaches `worker.next_item`, diagnostic says existing inbox continues. |
| F5: occupied fallback name trusted | Full-content verification for plain, digest-suffixed and numbered candidates; existing `rename.move_noclobber` for final publication. | Two wrong occupied names remain byte-exact; correct source lands in `-1`; retry deduplicates; symlink candidate not registered. |
| F6: parent symlink/runtime replacement | Reopen every ancestor with `O_NOFOLLOW`, pin directory identity saved with settings, revalidate runtime exclusions and actual fd location on use. | Intermediate parent replaced with runtime symlink refuses; non-symlink directory replacement needs reviewed re-save; source-file symlink refuses. |
| F7: invalid accelerator accepted | System GTK4 `accelerator_parse` **and** `accelerator_valid` before any settings write. Unknown keys, literal backslash and duplicate requested modifiers refuse. | Invalid key/literal backslash/duplicate modifier: no writes. |
| F8: semantic/builtin shortcut conflicts | Compare GTK key/modifier values (Primary/Control and reordered modifiers); inspect applicable installed GNOME keybinding schemas including WM close. | Custom Primary/Control/reordered/duplicate-existing-modifier conflicts and builtin Alt-F4 refuse without writes. |
| F9: partial writes called unchanged | Snapshot touched values and full membership, read back success, restore every touched value on failure and verify independently of restore exit codes. Report **PARTIAL SHORTCUT STATE** with GNOME recovery instructions if not verified. GUI says save failed rather than falsely saying unchanged. | Each injected write failure restores original values/membership; ignored-success backend triggers recovery; persistent rollback refusal exposes partial state; real keyfile fault wrapper proves restored primary/duplicate/unrelated values. |

Watch intake recovery also covers interruption during copy and after rename/before ledger registration. Preserved `.watch-*.part` files remain hidden from media selection; retry produces one verified visible copy. A mismatched staging copy is never registered. Source media, acceptance records and partial bytes are not deleted.

## Actual execution

All commands below used system Python, not the Hermes virtualenv. Mutating product fixtures use private HOME/XDG, private Wax root/DB and (for GUI) `xvfb-run -a dbus-run-session`; GNOME writes use a keyfile backend, never operator dconf.

| Command / location | Observed result |
|---|---|
| `env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests -q --tb=short` in `components/wax` | **1622 passed in 343.58 s** on the final expanded GUI fixture. Previous repair run: 1622 passed in 413.17 s; earlier run: 1620 passed in 460.22 s before two added source/copy regressions. |
| Same command in `components/heyma-shell` | **100 passed in 0.32 s**. |
| Wax `tests/watch_folders_test.py tests/heyma32_regression_test.py tests/heyma_window_test.py tests/skill_hub_test.py` | **40 passed in 6.79 s**. |
| Wax `tests/heyma32_regression_test.py -q -s --tb=short`, after expanding GUI save/reload assertions | **2 passed in 12.11 s**; seven emitted proof flags all true (below). |
| `skillex skill lint --path ../../skills/heyma` in `components/wax` | **clean**, 116 hub lines / 31 Markdown files / 283 relative links. This linter does not detect the inherited conflict markers below. |
| `git diff --check`; `git diff --check origin/main` | **clean for owned task delta**. This does not clear inherited base markers. |
| `git diff --check e49e9df` | **fails**, 21 inherited marker lines, exactly the five unrelated files below. |
| `bash -n skills/heyma/subskills/doctor/scripts/doctor.sh` and `git show origin/main:skills/heyma/subskills/doctor/scripts/doctor.sh \| bash -n` | **both fail at line 875**, inherited conflict marker. |

Latest committed GUI driver output (actual assertions, not a physical GNOME keypress):

```json
{"exact_pinned_legacy_activation_same_window":true,"gui_watch_hotkey_save_error_reload":true,"hotkey_persistence_dispatch_dedup":true,"live_status_error_dirty_draft_fresh_clipboard":true,"migrated_installed_command_and_desktop_same_window":true,"phonograph_unavailable_existing_routes":true,"watch_acceptance_worker_parity":true}
```

The driver uses actual GTK4 widgets/clipboard and real isolated Wax/hotkey CLI saves and reloads. It dispatches the stored shortcut command through the existing tracked `wax-toggle`, intercepting only its child Wax command to prove `rec toggle` without capturing audio. It verifies Phonograph unavailable/open-URL and responsive Wax/Telephony/Logs. Product response fixtures are explicit; real Vinyl CLI preservation is additionally checked by supplied reviewer probes against private sockets.

## Supplied reviewer reproductions

All supplied script bodies were read and run in relocated private fixtures. Actual extracted JSON reports, including raw-probe exit codes, are archived in [heyma-32-review-repro-results.json](heyma-32-review-repro-results.json); full temporary stdout/stderr/scripts are under:

`/home/delorenj/.hermes/profiles/heyma-pm/cache/scratch/heyma32-review-rerun-oyzkpcyo/`

The scratch runner is `heyma32_review_rerun.py` in the same profile scratch root. It leaves the supplied original scripts unchanged.

- Spec `gui_probe.py`: **exit 0**; live listening/new trace, config fields preserved while dictating, invalid endpoint byte-unchanged, login enable only, correct log/Phonograph URI, watch-save persistence/error, one window across forwarded settings/Vinyl/Phonograph calls.
- Spec `legacy_probe.py`: **exit 0**; primary running, legacy process exited, both activation names present, one X11 window titled HeyMa and no Vinyl Settings sibling.
- Quality `route_probe.py`: **exit 0**, five forwarded routes exit 0, one primary/constructed window.
- Quality `gui_probe.py`: **exit 0** after keeping its relocated sandbox HOME short enough for AF_UNIX; real CLI preserves nested config during listening, live degraded state, invalid existing config unchanged. Its old `inline_error` field reads the mutation-feedback label; runtime error now has a separate `runtime_error` label tested by the permanent GUI driver.
- Original boundaries/nominal-watch/watch/path probes exit **1** because they assume automatic intake and index/read absent unaccepted inbox files. Original hotkey probes exit **1** at the newly correct invalid-key refusal instead of catching it. These are **not reported as passing original scripts**.
- Completion-aware copies of boundaries, nominal-watch, watch/path and expected-refusal-aware hotkey probes all exit **0**. Changes explicitly call acceptance after producer close, catch expected invalid-key failures so later cases execute, give the rollback fake its missing original fields/decoded gsettings values and use a non-colliding binding for backend-failure injection. No product assertions were silently waived.
- Observations: growing unaccepted source imports neither snapshot; collision source registered with correct bytes; unreadable folder reaches inbox selection; runtime symlink imports nothing; copy mismatch has zero visible media; interrupted copy restarts with byte parity; injected hotkey failure reports rollback verified and restores values/list.

One initial completion-aware reviewer harness ran past intake selection into the ordinary archive path: with a sandbox HOME, `mc` had no remote alias and produced a **local fixture directory** `delo/recordings` in the task worktree. It was preserved outside the repo at `.../heyma32-review-rerun-s6sc80vq/local-mc-fixture-artifact`; subsequent runs stop at inbox selection. No operator audio/configuration/service was touched or remote archive success claimed. No runtime droppings are included in this candidate.

## AC mapping and remaining gates

1. **Implemented/proved for installed routes:** tray and normal launchers forward to one GTK4 instance; exact legacy script activation beside HeyMa and migrated installed command/desktop are exercised. Installation was tested only in sandbox. A direct absolute invocation of an **unmodified** foreign Vinyl script before HeyMa is running, bypassing the migrated user launcher, remains Vinyl-owned and can still open GTK3; no foreign checkout/package was rewritten.
2. **Implemented/proved:** live endpoint/client/pairing-file presence, non-disruptive preserving save/restart hint, existing startup enable-state control, log and fresh trace. Pairing-file presence is not claimed as successful authentication.
3. **Implemented/proved:** hosted URL, health/unreachable, open hosted URL only; no install.
4. **Implemented/proved with explicit completion prerequisite:** folder save/reload/error, writable validation, acceptance → existing waxd intake, source parity/preservation, dropoff unchanged. Merely dropping an open/closed filename without `--accept` intentionally imports nothing.
5. **Implemented/proved on GNOME backend:** persisted replacement, no duplicate Wax entries, unrelated retention, GTK validation and builtin conflicts, stored-command dispatch to tracked toggle. No physical keypress/full GNOME compositor interaction is claimed by Xvfb.
6. **Implemented/proved:** product CLI/config boundaries, old navigation, responsive error paths, single existing intake owner.
7. **Implementation evidence ready; independent review still required:** automated/GUI/hub proof above. Previous independent reviews **failed** dd99d29; parent must independently re-review the replacement commit. Upstream conflict-marker blocker must also be cleared before landing.

### Upstream blocker — owner: HeyMa main-branch maintainer / parent delivery worker

Fresh `git fetch origin` still resolves main to `8fdd6586fe0167e9206cbf586d545cb5ab887064`. That commit introduced committed merge markers in these files; all are byte-unchanged by this ticket:

- `skills/heyma/references/calls.md`: 57–67
- `skills/heyma/references/passes/model-chain.md`: 109–113
- `skills/heyma/references/telephony.md`: 33–39 and 50–58
- `skills/heyma/references/transcriptions-store.md`: 32–36 and 110–114
- `skills/heyma/subskills/doctor/scripts/doctor.sh`: 875–879 (**syntax error**)

Per instruction, no unrelated cleanup was performed. **Do not land this combined candidate as clean.** Next action: maintainer fixes those files on upstream main; this branch consumes that repair via a normal non-rebase merge (`git fetch origin && git merge --no-edit origin/main`, no autostash), then reruns the combined `git diff --check e49e9df`, doctor `bash -n`, full suites and independent reviews. There was no repaired upstream commit to merge during this handback.

Shared main remains dirty and untouched, including overlapping `components/wax/bin/wax`. Delivery must refuse any integration that cannot preserve every pre-existing dirty byte; do not stash/reset/autostash or overwrite it. HEYMA13/18 worktrees and Vinyl gitlink are untouched. No production install, restart, permission/credential change or deployment was performed. Ordinary branch commit/push is authorized; landing is explicitly withheld for parent-coordinated reviews and the upstream blocker.
