# HEYMA-32 recovery candidate — BLOCKED, not complete

**No landing or deployment.** Independent reviews failed both `dd99d292f74c175a4d9f8910ea7e7a1aedb97d69` and the replacement `3611f19bf631881a2971d5a16c05c57bc2697a3c`. This recovery repairs the scoped automatic-intake, empty-token and all-history hashing findings. **AC1 still fails; AC5 compositor activation remains unproved; fresh independent spec + quality review of the exact replacement candidate is required.** No permission to waive these ACs is requested.

## Candidate identity and boundaries

- Branch: `feature/heyma-32-one-settings-window`
- Worktree: `/home/delorenj/HeyMa/.worktrees/feature-heyma-32-one-settings-window`
- Recovery implementation: **`90adfd09316c3f5570a77bc695e4eff59ce8372c`**, parent `3611f19bf631881a2971d5a16c05c57bc2697a3c`. All execution results below cover these exact application/test bytes. The subsequent documentation-only checkpoint records this immutable SHA; review the final pushed branch tip as the combined candidate.
- Freshly fetched `origin/main`: `8fdd6586fe0167e9206cbf586d545cb5ab887064`; unrelated inherited markers remain below.
- Live ticket read: HEYMA-32 / `3fb8ad8b-5e8f-441b-854e-952950b8f7e0`, board **`7485039f-85b0-47db-ad99-d11497f043d7`**, workspace `33god`: In Progress, `agent:working`, `lifecycle:triaged`, `feature:heyma-shell`; no hold/review label. Latest owner explicitly authorizes ordinary commits/push/merge after checks/reviews. No ticket writes performed.
- Recovered all eight initial dirty files; original binary diff preserved at `/home/delorenj/.hermes/profiles/heyma-pm/cache/scratch/heyma32-recovery-u506huw_/initial-dirty.patch`.
- Level: every selected local recording folder / Linux HeyMa host (`belsky-doctrine`). No second watcher/worker/clock, Vinyl changes, submodule updates, production install/restart, live audio/config/credential/permission edits or paid calls.

## Recovery findings and fixes

| Review finding | Outcome and permanent proof |
|---|---|
| R1 P1: manual `--accept` prerequisite ignored normal closed/atomic-renamed files | **Repaired candidate.** `watch_folders.copy_received`, already called by `worker.run_once`, now acquires a Linux read lease (`F_SETLEASE/F_RDLCK`). Existing writable descriptors/mappings prevent acquisition; a new writer breaks it and waits for release. Check the lease and pinned source identity before publication/registration. This kernel close fence is not a size-stability heuristic. No monitor, new worker or timer was added. Ordinary closed recordings, atomic renames (including rename-while-open), and files completed during downtime recover automatically. Completion/consumption receipts use existing ledger `meta`; producer folders get no new files. Optional older explicit receipts remain supported and take precedence. Filesystems without read leases fail closed with an actionable journal diagnostic; normal inbox selection continues. |
| R2 P1: unchanged absolute Vinyl launcher cold-starts standalone GTK3 | **External blocker reproduced, not fixed.** Warm alias + user-launcher migration do not cover this path. A privately installed HeyMa-owned D-Bus activation service also fails; original GTK3 `GApplication` requests the bus name directly rather than activating its service. Exact original script from gitlink `397ca8a7471428334b278ea88bdefa54109f8674`, after original installer + HeyMa installer + private service, still creates GTK3; migrated launch then creates a second GTK4 window. No Vinyl source was edited. |
| R3 P2: empty token reported paired | **Fixed.** Require regular file AND size > 0; metadata failures mean not ready. Never open/read credentials. Missing/empty/nonempty/directory/metadata-error tests plus actual page-refresh tests. UI says readiness, not authenticated connectivity. |
| R4 P2: all previously accepted audio rehashed every pass | **Fixed.** Durable verified receipt/source fingerprint + full ledger SHA256 checked before hashing. No-op explicit and automatic intake read zero audio bytes, including connection restart. New/reaccepted/changed receipts and mismatched ledger identity still receive full verification. |
| AC5: GNOME backend + direct command is not exercising the binding | **Unproved, accurately labelled.** Permanent GUI flags now say `hotkey_persistence_stored_command_dedup` and `warm_pinned_legacy_activation_same_window`; no cold-path or keypress overclaim. Isolated compositor attempts below did not deliver the saved key. |

Automatic-intake tests exercise: open growing producer deferred until real close; selected-folder → existing `worker.run_once` selection; source/inbox byte parity; atomic final-name rename; renamed-but-open file deferred; downtime arrival; crash during copy and after rename/before ledger registration; restart dedup without rehash; competing writer lease break before visible publication; unsupported filesystem refusal without blocking inbox. Existing collision, intermediate-directory/source-symlink, copy-mismatch and explicit receipt regressions remain.

## Actual execution on recovery code

System `/usr/bin/python3`; tests use scratch runtime/DB and GUI private HOME/XDG/DBus/Xvfb. No operator GNOME settings were modified.

| Command / location | Actual result |
|---|---|
| Wax: `env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests/watch_folders_test.py tests/heyma_window_test.py tests/heyma32_regression_test.py tests/skill_hub_test.py -q -s --tb=short` | **55 passed in 8.91 s**. |
| Shell: `env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests -q --tb=short` | **100 passed in 0.33 s**. |
| Wax full suite: `heavy env -u PYTHONPATH -u VIRTUAL_ENV /usr/bin/python3 -m pytest tests -q --tb=short` | **1637 passed in 329.65 s (0:05:29), exit 0** on recovery code. |
| `skillex skill lint --path ../../skills/heyma` from Wax | **clean**, 116 hub lines / 31 Markdown files / 283 relative links. |
| `git diff --check` | clean owned delta. Does not clear inherited base markers. |
| Candidate and `origin/main` doctor `bash -n` | both fail at line 875 (`<<<<<<< HEAD`), inherited unchanged. |

Actual GTK4 driver emitted seven true assertions:

```json
{"gui_watch_hotkey_save_error_reload":true,"hotkey_persistence_stored_command_dedup":true,"live_status_error_dirty_draft_fresh_clipboard":true,"migrated_installed_command_and_desktop_same_window":true,"phonograph_unavailable_existing_routes":true,"warm_pinned_legacy_activation_same_window":true,"watch_automatic_worker_parity":true}
```

The GUI driver uses actual GTK4 widgets/clipboard and real isolated Wax/hotkey CLI saves/reloads. Vinyl responses are explicit boundary fixtures. The earlier real-Vinyl private socket preservation probes and historical regression results are retained in `docs/evidence/heyma-32-review-repro-results.json`; they do not establish the new exact candidate's independent review.

### Cold original launch and D-Bus alternative

Reproduction source and logs: `/home/delorenj/.hermes/profiles/heyma-pm/cache/scratch/heyma32-recovery-u506huw_/{probe_private.py,probe_body.py,cold.log}`. Private fixture: `.../heyma32-recovery-u506huw_/h32probe-cwgj9t6p/`.

Actual result:

```json
{"dbus_service_installed_privately":true,"unchanged_cold_legacy_still_gtk3":true,"two_windows_after_migrated_launch":true}
```

The X11 tree contained `HeyMa — Vinyl Settings` (540x650) and `HeyMa` (1100x760). Therefore no speculative D-Bus installation was added to product code.

### Private compositor attempt / remaining AC5 gap

Installed GNOME Shell/mutter 49.0 and `gsd-media-keys` were exercised only under private HOME/XDG/DBus/Xvfb. Initial default shell failed trying to take logind session control (`EBUSY`); explicit `--headless --wayland --virtual-monitor 1280x900` worked after shortening the scratch runtime path below AF_UNIX's 108-byte limit. `xdotool` on the outer Xvfb is not Wayland compositor input and produced no toggle marker.

A subsequent stricter fixture set `DBUS_SYSTEM_BUS_ADDRESS=unix:path=/nonexistent/heyma32-system-bus`, disabled extensions, and attempted Mutter RemoteDesktop virtual keyboard input. GNOME initialization failed at LoginManagerSystemd (no system bus); media-keys also requires that bus. `org.gnome.Mutter.RemoteDesktop.CreateSession` then refused ServiceUnknown. **No key activation is claimed.** A safe full GNOME test session with disposable/mock system services (or an authorized disposable desktop VM) remains necessary. Do not mutate operator GNOME to close this gap. Last logs: `/home/delorenj/.hermes/profiles/heyma-pm/cache/scratch/h32p-tqw_t5i2/{gnome-shell.log,media-keys.log}`; scratch runner `hotkey.log` retains the failed request.

Isolation caveats recorded rather than hidden: the first headless run inherited the read-only host system bus; its private GVFS daemons attempted device enumeration/reset (logged libMTP reset), so later attempts deliberately removed system-bus access. The `heavy` helper's shell environment loader printed generated `.env.inject.*` paths in the worktree and shared main plus an Alacritty-theme message before pytest. No shared tracked source/config was edited by this worker; do not treat helper startup output as a clean-room claim. No generated runtime artifact is included in this commit.

## Acceptance status / concrete next owners

1. **FAIL / Vinyl-owner dependency:** installed HeyMa routes and warm compatibility alias use one GTK4 instance, but unchanged absolute cold Vinyl script does not. Vinyl owner must make its `bin/vinyl-settings` delegate to HeyMa's installed launcher/CLI before constructing GTK3 (and preserve standalone fallback only when HeyMa is absent), test the tray's sibling absolute path and both launch orders, then release/update the owning Vinyl artifact/gitlink through its own authority. HEYMA-32 cannot rewrite foreign source/package files or win this direct bus-name ownership race through service activation.
2. **Repaired, local proof passes:** live endpoint/client, regular nonempty pairing readiness, preserving/non-disruptive save, restart hint, login enable-state only, log and fresh trace. Pairing/authentication not conflated.
3. **Local proof passes:** hosted Phonograph URL/health/unreachable/Open; no install; other pages remain responsive.
4. **Repaired, local proof passes:** automatic selected-folder close/rename intake, durable recovery/no-op receipts, folder persistence/validation, source preservation and untouched dropoff. Independent exact-candidate review still required.
5. **UNPROVED activation:** supported replacement persists/deduplicates/preserves unrelated settings; GTK validity/semantic builtin conflicts and verified rollback pass. Actual compositor key activation remains an implementation-evidence gate, not a user taste check.
6. **Local proof passes:** existing product CLI/config boundaries and existing worker; old Wax/Telephony/Logs navigation/error responsiveness retained.
7. **NOT PASSED:** local regressions/GUI/hub included; fresh independent spec and quality review not yet performed on the recovery SHA. No merge approval from implementer or PM.

### HeyMa upstream maintainer dependency

Fresh `origin/main` remains `8fdd6586fe0167e9206cbf586d545cb5ab887064`, containing byte-unchanged unrelated conflicts:

- `skills/heyma/references/calls.md`: 57–67
- `skills/heyma/references/passes/model-chain.md`: 109–113
- `skills/heyma/references/telephony.md`: 33–39 and 50–58
- `skills/heyma/references/transcriptions-store.md`: 32–36 and 110–114
- `skills/heyma/subskills/doctor/scripts/doctor.sh`: 875–879 (syntax error)

Do not broad-clean these under HEYMA-32. Maintainer repairs upstream; delivery worker then, only in this clean task worktree, runs `git fetch origin && git merge --no-edit origin/main` (no autostash/rebase), `git diff --check e49e9df`, `bash -n skills/heyma/subskills/doctor/scripts/doctor.sh`, both full suites and fresh independent reviews of the resulting exact SHA. Shared main is dirty/unowned, including overlapping Wax CLI; never stash/reset/switch it. No landing while AC1/AC5/review/upstream gates remain.

Resume tests in this worktree:

```sh
cd components/wax
/usr/bin/python3 -m pytest tests/watch_folders_test.py tests/heyma_window_test.py tests/heyma32_regression_test.py tests/skill_hub_test.py -q -s --tb=short
/usr/bin/python3 -m pytest tests -q --tb=short
cd ../heyma-shell
/usr/bin/python3 -m pytest tests -q --tb=short
```

Run cold original-entrypoint and true compositor-key proofs after the respective owner/environment work, then independent spec and quality reviews on the exact pushed SHA. Ordinary push authority is already settled; the remaining asks are dependencies, not permission to push or waive ACs.
