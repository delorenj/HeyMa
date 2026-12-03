# CLI authority, prerequisites and acceptance

## Ownership and approach

- Ticket: [HEYMA-44](https://plane.delo.sh/33god/browse/HEYMA-44/), blocking [33GOD-108](https://plane.delo.sh/33god/browse/33GOD-108/). Parent closure remains Grolf's responsibility.
- Owner: HeyMa PM accepts and triages; Krebs alone dispatches a future implementation worker. No implementation was dispatched by this intake.
- Canonical source: `skills/heyma/` in `delorenj/HeyMa`. The catalog's `all-skills/sources.toml:83-90` declares `heyma`, `checkout = "HeyMa"`, `mode = "link"`; the generated `.agents/skills/heyma` link is not an authoring path.
- Scope: the complete **Wax** CLI, including registered flags and early-dispatched aliases/facades. Wax applicability comes from native authority, not its registry service classification. One Wax root spec and one marked block; no artificial umbrella command or additional hub.
- Reuse the delivered Skillex renderer rather than a consumer generator. This is Adapter-style integration of a native CLI spec with an existing hub renderer, driven by pillars **Dogfood the Platform**, **Build LEGO, Not Statues**, and **Belsky doctrine** (one level up: all Wax commands/flags).

## Verified intake facts

Observed 2026-11-29 UTC against the shared owner checkout; not acceptance of a future source candidate.

### Wax

- `components/wax/bin/wax:3097-3101` handles `--usage-spec` by printing `components/wax/wax.usage.kdl`. It does not derive KDL from argparse.
- Real parser authority starts at `components/wax/bin/wax:3112`; early facade dispatch at `3102-3108` forwards `telephony`/`calls` alert forms to `bin/telephony`. Inspect that source; do not execute policy or playback actions to infer syntax.
- The current 107-line KDL parses successfully with `mise exec -- usage lint -W components/wax/wax.usage.kdl`: exit 0, no errors or warnings, informational missing-help findings only. Syntax validity is **not** surface parity.
- Current KDL only declares root `--json`. For example, parser `rec start` has `--label`/`--bitrate` (`3119`), `ep run` has `--attempt`/`--live` (`3210-3218`), and `ep replan` has `--apply` (`3219-3223`). Audit every registered flag, not just these examples.
- `ep enable/disable` (`3224-3227`), `calls telephony/alert-mode/show/relabel` (`3434-3443`), and `contacts who` (`3451-3452`) are absent from KDL. Dictionary verbs are wrongly nested under `contacts` in KDL (`84-93`); actual dictionary registration is `3454-3489`. Include early-dispatched forms and intentional aliases on evidence, not guesses.
- Reconcile `components/wax/wax.usage.kdl` with native authority, then derive a regular-file `skills/heyma/usage.kdl` from the native `--usage-spec` output. Guard both native-parser parity and byte identity of native output/colocated spec. A symlink is not permitted, nor is an independently maintained duplicate.

### Standalone transcribe — explicit prerequisite/skip

- Registry source `33god-platform/components/transcribe.yaml:2-11` declares `id: transcribe`, `kind: cli`, owner repo `../../../HeyMa`. Do not edit that record in this slice; report the assessment to Grolf for 33GOD-142 inventory.
- Native CLI authority is the root `bin/transcribe` Bash wrapper, with additional arguments forwarded to `scripts/transcribe.py`; it is not the `wax transcribe` subcommand.
- `bin/transcribe:273-285` requires an audio pathname first and handles `--archive-s3` and `--ephemeral`; `scripts/transcribe.py:629-660` defines the Python argument surface. Bare `transcribe` or a guessed wrapper `--help` is not an approved probe. No audio execution is needed.
- No standalone transcribe usage spec is present in the tracked owner source. No second generated block, marker pair, synthetic command tree, handwritten fallback, or discovery exclusion may substitute for it.
- **Responsible owner:** HeyMa/Wax source owner, coordinated by HeyMa PM. **Prerequisite:** a separate owner-scoped native usage-spec contract covering wrapper plus Python arguments, with safe read-only self-description/parity proof. After that spec lands, choose an explicit supported multi-CLI hub representation with Skillex's owner before adopting it. Do not claim this Wax-only block covers transcribe.
- **Next action for Grolf:** retain this transcribe row as an unresolved spec prerequisite in the parent/inventory; route its follow-up to HeyMa PM. It does not block correcting the already-spec'd Wax surface within HEYMA-44. Nothing is required from Jarad.

## Baseline real-hub and tooling readback

- Installed `skillex skill commands --help` exposes the older skill command group, without `commands`; do not infer generator availability from version or PATH.
- Supported source fallback: `node /home/delorenj/code/skillex/dist/cli.js skill commands heyma --dry-run --json`.
- That real owner-name dry run exited 0 with `changed:false`, `skipped:true`, and `I_HUB_COMMANDS_SPEC_MISSING` for `skills/heyma/usage.kdl`. No hub spec/markers were inserted, and no source hub was changed.
- `node /home/delorenj/code/skillex/dist/cli.js skill lint heyma --json` exited 0 with no findings. This lint silently skips absent command specs; it does **not** demonstrate generated-command coverage.
- Contract: [SKRILL-61 generated-command blocks](https://github.com/delorenj/skillex/blob/aac306201d707dc28cbee5d7769c3c97c3a08786/docs/implementation/link-sources.md#generated-command-blocks-skrill-61).
- `usage` is available via `mise exec -- usage`; no package or runtime installation is part of intake.

## Future implementation acceptance matrix

1. **Authority:** reconcile every actual Wax command/flag and alias/facade with native KDL. Test parser-to-native-spec parity separately from emitted native-spec-to-hub byte equality. Keep manual contextual CLI reference prose outside the marked block.
2. **Real owner source:** put valid KDL beside the real `skills/heyma/SKILL.md`; add exactly one ordered `<!-- skillex:commands:start -->` / `<!-- skillex:commands:end -->` pair. Preserve pre-existing hub bytes except this scoped insertion. Hash/compare outside segments after markers exist and snapshot them for generation tests.
3. **Generation:** run source CLI dry-run, actual generation, real-hub readback, and identical second generation. Compare hashes/bytes and prove no outside-byte changes. Do not claim current missing-spec skip as idempotent generation evidence.
4. **Drift:** in isolated fixture copies, change a command and then a flag; each stale block must yield `W_HUB_COMMANDS_DRIFT` and lint exit 6. Regenerate and show the drift disappears. Preserve independent findings and prove an independent error keeps exit 3 even alongside drift.
5. **Refusal:** use isolated fixture copies for absent, invalid and unreadable KDL; absent/duplicate/reversed markers; and symlinked hub/spec/skill paths. Assert the documented skip/refusal and unchanged bytes. Never test refusal by altering live discovery symlinks or owner files.
6. **Narrow regressions:** run the owner hub and native surface parity tests plus the isolated generator contract tests. Inspect `components/wax/tests/skill_hub_test.py` before extending it; any candidate test path remains worker-owned after dispatch. Use scratch under `$TMPDIR` and isolated environment roots. No record/playback/model/voice mutation or live DB/pipeline invocation.
7. **Independent reviews:** separate exact-candidate spec and quality reviewers inspect actual source and executable evidence, not the implementer's summary. Capture candidate identity in technical evidence, fix review defects, and rerun gates for the final candidate. Approved ordinary source landing needs no repeated owner question; PM does not approve merges.
8. **Handback:** source links, candidate-specific review evidence, real hub/spec readback, narrow check results, honest other lint findings, and explicit transcribe prerequisite. Do not close the parent or claim full Python passes; SKRILL-62 is separate.

## Intake checks and handoff boundary

The four ticket AC groups are non-empty, enumerated and executable. All referenced requirements are covered; no separate FR IDs are referenced. The local AC rubric therefore passes all four binary checks.

The read-only BMAD driver assessment found existing PRD/architecture/epics, an older sprint file, and incomplete loop preparation. Intake used the bounded headless `bmad-spec` workflow, not `prepare`/`launch`: no hooks, activations, schedules, settings or sprint-wide changes were made. Krebs remains the only implementation dispatcher.

Project and identity Hindsight recall both failed authentication. No facts were invented from memory; this durable child spec and the board readback are the handoff until memory credentials are repaired by their owner.

No application/spec/hub implementation edits or tests were performed during intake. Unrelated dirty code, dictionary, submodule, probes and events spool were left untouched. These three BMAD planning files are the only source-document paths owned by intake; if uncommitted at handback, retain them as a durable checkpoint for the future worker rather than staging anyone else's work.
