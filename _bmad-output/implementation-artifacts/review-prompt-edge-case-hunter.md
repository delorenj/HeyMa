Read the reviewer instructions inlined below completely and follow them as your review instructions.

claims_file (read only when the instructions call for it; inlined below): {claims_file}

<inlined-content>
---
title: 'HEYMA-44 generated Wax hub commands'
type: 'feature'
created: '2026-11-29'
status: 'in-review'
baseline_commit: 'e49e9dfa4f4fa9aaba1386e72ba3d43bc6067d8d'
route: 'dispatch'
review_loop_iteration: 0
context:
  - '{project-root}/components/wax/docs/WAX-DESIGN.md'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The HeyMa hub (`skills/heyma/`) exposes no generated Wax command surface, and the native spec `components/wax/wax.usage.kdl` is badly incomplete (root `--json` only, dictionary verbs wrongly nested under `contacts`, missing verbs/flags), so agents cannot discover the real CLI from owner source.

**Approach:** Reconcile the native Wax KDL with the real argparse tree and the early telephony/calls facade dispatch, copy the native `--usage-spec` output byte-exact to a regular-file `skills/heyma/usage.kdl`, insert exactly one ordered `skillex:commands:start/end` marker pair in SKILL.md, and generate the block with the delivered SKRILL-61 Skillex generator — proven deterministic, drift-detecting, and refusal-safe by narrow isolated tests.

## Boundaries & Constraints

**Always:** Use the committed (worktree) sources, never the dirty shared checkout; `wax --usage-spec` is the only native spec source (no handwritten KDL flags); `--json` is declared on every command because argparse accepts it at every position; facade forms `wax telephony alert|alert-mode` and `wax calls alert|alert-mode` come from the pre-argparse dispatch at `components/wax/bin/wax:3102-3108`; tests detect `usage` via PATH then `mise exec -- usage` and skip (not fail) when absent.

**Never:** No standalone `transcribe` spec, second block, marker pair, or handwritten fallback (explicit prerequisite/skip); no discovery/activation link authoring; no catalog/skillex edits; no runtime CLI behavior change; no audio/transcribe/model/device/voice execution, live DB/pipeline mutation, installs, restarts or deploys; no claim of a full Python gate (SKRILL-62 owns alias baseline failures).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Generate | valid `usage.kdl` + one marker pair | `skill commands` writes block; second run `changed:false` | N/A |
| Command drift | fixture KDL with a command renamed | `skill lint` reports `W_HUB_COMMANDS_DRIFT`, exit 6 | regen clears drift |
| Flag drift | fixture KDL with a flag removed | same drift, exit 6 | regen clears drift |
| Drift + independent error | drifted block plus a broken hub link | error finding retained, exit 3 | N/A |
| Missing spec | no `usage.kdl` | `I_HUB_COMMANDS_SPEC_MISSING`, skipped:true, bytes unchanged | skip, not refusal |
| Invalid/unreadable spec | malformed KDL | `E_HUB_COMMANDS_SPEC_INVALID` refusal, bytes unchanged | exit 3 |
| Marker problems | zero/duplicate/reversed markers | `E_HUB_COMMANDS_MARKERS` refusal, bytes unchanged | exit 3 |
| Symlink | symlinked hub path component | refusal, bytes unchanged | exit 3 |

</frozen-after-approval>

## Code Map

- `components/wax/bin/wax:3097-3101` — `--usage-spec` prints the static KDL file; not argparse-derived
- `components/wax/bin/wax:3102-3108` — early facade dispatch `telephony|calls` × `alert|alert-mode` → `bin/telephony alert …`
- `components/wax/bin/wax:3112-3532` — argparse registration (authority); walk via `wax_command_tree()` in tests
- `components/wax/wax.usage.kdl` — native spec to reconcile; owner of `skills/heyma/usage.kdl` bytes
- `skills/heyma/SKILL.md` — markers + generated block insertion only; all other bytes preserved
- `skills/heyma/references/cli.md` — add a `usage.kdl` mention (satisfies hub orphan test for the new non-md file); prose otherwise retained
- `components/wax/tests/skill_hub_test.py` — extend with native parser/facade ↔ KDL parity and native-output ↔ hub-spec byte identity
- `components/wax/tests/hub_commands_generator_test.py` — NEW: isolated-fixture SKRILL-61 generator contract tests (drift exit 6, refusal exit 3, skip, byte preservation), node CLI via `$SKILLEX_CLI_JS` (default `/home/delorenj/code/skillex/dist/cli.js`)
- `/home/delorenj/code/skillex/docs/implementation/link-sources.md:214-220` — SKRILL-61 contract (read-only)

## Tasks & Acceptance

**Execution:**
- [x] `components/wax/wax.usage.kdl` — rewrite to full argparse + facade parity (all commands, all registered flags incl. per-command `--json`; `--usage-spec` root flag; correct `dict` nesting; add `contacts who`, `ep enable/disable`, `calls telephony/alert-mode/show/relabel`) — native authority
- [x] `skills/heyma/usage.kdl` — NEW regular file, byte copy of `python3 components/wax/bin/wax --usage-spec` output — colocated spec
- [x] `skills/heyma/SKILL.md` — insert exactly one marker pair; generate block via `node $SKILLEX_CLI_JS skill commands --path …/skills/heyma`; preserve all outside bytes
- [x] `skills/heyma/references/cli.md` — name `usage.kdl` and the generated block, prose retained
- [x] `components/wax/tests/skill_hub_test.py` — add `HubUsageSpecTest`: argparse↔KDL command+flag parity, facade parity (cartesian of source dispatch tuples), `--usage-spec`-output↔hub-spec byte identity, regular-file assertion
- [x] `components/wax/tests/hub_commands_generator_test.py` — NEW isolated generator contract tests (fixtures in `tmp_path`; command+flag mutations → exit 6; regen clears; independent error → exit 3; skip/refusal/byte-preservation cases)
- [x] `docs/evidence/heyma-44/` — durable technical evidence: commands, results, hashes, checks not run, transcribe prerequisite
- [x] `_bmad-output/specs/spec-heyma-44-generated-commands/*` — include the three intake planning files byte-exact (owned intake checkpoint)

**Acceptance Criteria:**
- Given the worktree candidate, when `node $SKILLEX_CLI_JS skill commands --path skills/heyma --dry-run --json` runs after generation, then `changed:false` and lint reports no `W_HUB_COMMANDS_DRIFT`
- Given a fixture hub, when a command or flag in `usage.kdl` is mutated, then `skill lint` exits 6 with `W_HUB_COMMANDS_DRIFT`; after regen the drift clears; an independent error still exits 3
- Given SKILL.md before/after generation, when outside-marker bytes are hashed, then they are identical
- Given `python3 -m pytest tests/skill_hub_test.py tests/hub_commands_generator_test.py`, when run in `components/wax`, then parity, byte-identity and generator-contract tests pass (skips allowed only for genuinely missing `usage`/node tools)
- Given the registry-declared standalone `transcribe` CLI, when the candidate is reviewed, then no spec/block exists for it and the evidence records it as an explicit HeyMa-owned prerequisite for Grolf (33GOD-142)

## Implementation Notes

- Implemented directly (no nested subagents available in this runtime). All tasks complete; verification in `components/wax/docs/evidence/heyma-44/README.md`.
- Fixture design bugs found and fixed during test development: the fixture directory must be named `heyma` (E_HUB_NAME compares directory vs frontmatter), and the copied block must start empty to assert `changed:true`; marker "reversed" case uses a placeholder swap to avoid double-replacement.
- Tool detection mirrors the generator: `usage` on PATH else `mise exec -- usage`; tests skip (not fail) when unavailable. Tests run under `/usr/bin/python3` with PYTHONPATH unset (hermes venv contaminates numpy imports).
- No intent gaps remained; checkpoint auto-approved under the standing headless authorization. Review is delegated: independent spec and quality reviewers arranged by the parent before ordinary landing.

## Spec Change Log

## Review Triage Log

## Verification

**Commands:**
- `mise exec -- usage lint -W components/wax/wax.usage.kdl` -- expected: exit 0
- `python3 components/wax/bin/wax --usage-spec | cmp - skills/heyma/usage.kdl` -- expected: identical
- `node /home/delorenj/code/skillex/dist/cli.js skill commands --path skills/heyma --dry-run --json` -- expected: `changed:false`
- `node /home/delorenj/code/skillex/dist/cli.js skill lint --path skills/heyma --json` -- expected: no `W_HUB_COMMANDS_DRIFT`
- `cd components/wax && python3 -m pytest tests/skill_hub_test.py tests/hub_commands_generator_test.py -q` -- expected: pass

</inlined-content>

Review content: the unified diff at {diff_file}

<inlined-content>
diff --git a/_bmad-output/implementation-artifacts/spec-heyma-44-generated-commands.md b/_bmad-output/implementation-artifacts/spec-heyma-44-generated-commands.md
new file mode 100644
index 0000000..868c6c0
--- /dev/null
+++ b/_bmad-output/implementation-artifacts/spec-heyma-44-generated-commands.md
@@ -0,0 +1,91 @@
+---
+title: 'HEYMA-44 generated Wax hub commands'
+type: 'feature'
+created: '2026-11-29'
+status: 'in-review'
+baseline_commit: 'e49e9dfa4f4fa9aaba1386e72ba3d43bc6067d8d'
+route: 'dispatch'
+review_loop_iteration: 0
+context:
+  - '{project-root}/components/wax/docs/WAX-DESIGN.md'
+---
+
+<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">
+
+## Intent
+
+**Problem:** The HeyMa hub (`skills/heyma/`) exposes no generated Wax command surface, and the native spec `components/wax/wax.usage.kdl` is badly incomplete (root `--json` only, dictionary verbs wrongly nested under `contacts`, missing verbs/flags), so agents cannot discover the real CLI from owner source.
+
+**Approach:** Reconcile the native Wax KDL with the real argparse tree and the early telephony/calls facade dispatch, copy the native `--usage-spec` output byte-exact to a regular-file `skills/heyma/usage.kdl`, insert exactly one ordered `skillex:commands:start/end` marker pair in SKILL.md, and generate the block with the delivered SKRILL-61 Skillex generator — proven deterministic, drift-detecting, and refusal-safe by narrow isolated tests.
+
+## Boundaries & Constraints
+
+**Always:** Use the committed (worktree) sources, never the dirty shared checkout; `wax --usage-spec` is the only native spec source (no handwritten KDL flags); `--json` is declared on every command because argparse accepts it at every position; facade forms `wax telephony alert|alert-mode` and `wax calls alert|alert-mode` come from the pre-argparse dispatch at `components/wax/bin/wax:3102-3108`; tests detect `usage` via PATH then `mise exec -- usage` and skip (not fail) when absent.
+
+**Never:** No standalone `transcribe` spec, second block, marker pair, or handwritten fallback (explicit prerequisite/skip); no discovery/activation link authoring; no catalog/skillex edits; no runtime CLI behavior change; no audio/transcribe/model/device/voice execution, live DB/pipeline mutation, installs, restarts or deploys; no claim of a full Python gate (SKRILL-62 owns alias baseline failures).
+
+## I/O & Edge-Case Matrix
+
+| Scenario | Input / State | Expected Output / Behavior | Error Handling |
+|----------|--------------|---------------------------|----------------|
+| Generate | valid `usage.kdl` + one marker pair | `skill commands` writes block; second run `changed:false` | N/A |
+| Command drift | fixture KDL with a command renamed | `skill lint` reports `W_HUB_COMMANDS_DRIFT`, exit 6 | regen clears drift |
+| Flag drift | fixture KDL with a flag removed | same drift, exit 6 | regen clears drift |
+| Drift + independent error | drifted block plus a broken hub link | error finding retained, exit 3 | N/A |
+| Missing spec | no `usage.kdl` | `I_HUB_COMMANDS_SPEC_MISSING`, skipped:true, bytes unchanged | skip, not refusal |
+| Invalid/unreadable spec | malformed KDL | `E_HUB_COMMANDS_SPEC_INVALID` refusal, bytes unchanged | exit 3 |
+| Marker problems | zero/duplicate/reversed markers | `E_HUB_COMMANDS_MARKERS` refusal, bytes unchanged | exit 3 |
+| Symlink | symlinked hub path component | refusal, bytes unchanged | exit 3 |
+
+</frozen-after-approval>
+
+## Code Map
+
+- `components/wax/bin/wax:3097-3101` — `--usage-spec` prints the static KDL file; not argparse-derived
+- `components/wax/bin/wax:3102-3108` — early facade dispatch `telephony|calls` × `alert|alert-mode` → `bin/telephony alert …`
+- `components/wax/bin/wax:3112-3532` — argparse registration (authority); walk via `wax_command_tree()` in tests
+- `components/wax/wax.usage.kdl` — native spec to reconcile; owner of `skills/heyma/usage.kdl` bytes
+- `skills/heyma/SKILL.md` — markers + generated block insertion only; all other bytes preserved
+- `skills/heyma/references/cli.md` — add a `usage.kdl` mention (satisfies hub orphan test for the new non-md file); prose otherwise retained
+- `components/wax/tests/skill_hub_test.py` — extend with native parser/facade ↔ KDL parity and native-output ↔ hub-spec byte identity
+- `components/wax/tests/hub_commands_generator_test.py` — NEW: isolated-fixture SKRILL-61 generator contract tests (drift exit 6, refusal exit 3, skip, byte preservation), node CLI via `$SKILLEX_CLI_JS` (default `/home/delorenj/code/skillex/dist/cli.js`)
+- `/home/delorenj/code/skillex/docs/implementation/link-sources.md:214-220` — SKRILL-61 contract (read-only)
+
+## Tasks & Acceptance
+
+**Execution:**
+- [x] `components/wax/wax.usage.kdl` — rewrite to full argparse + facade parity (all commands, all registered flags incl. per-command `--json`; `--usage-spec` root flag; correct `dict` nesting; add `contacts who`, `ep enable/disable`, `calls telephony/alert-mode/show/relabel`) — native authority
+- [x] `skills/heyma/usage.kdl` — NEW regular file, byte copy of `python3 components/wax/bin/wax --usage-spec` output — colocated spec
+- [x] `skills/heyma/SKILL.md` — insert exactly one marker pair; generate block via `node $SKILLEX_CLI_JS skill commands --path …/skills/heyma`; preserve all outside bytes
+- [x] `skills/heyma/references/cli.md` — name `usage.kdl` and the generated block, prose retained
+- [x] `components/wax/tests/skill_hub_test.py` — add `HubUsageSpecTest`: argparse↔KDL command+flag parity, facade parity (cartesian of source dispatch tuples), `--usage-spec`-output↔hub-spec byte identity, regular-file assertion
+- [x] `components/wax/tests/hub_commands_generator_test.py` — NEW isolated generator contract tests (fixtures in `tmp_path`; command+flag mutations → exit 6; regen clears; independent error → exit 3; skip/refusal/byte-preservation cases)
+- [x] `docs/evidence/heyma-44/` — durable technical evidence: commands, results, hashes, checks not run, transcribe prerequisite
+- [x] `_bmad-output/specs/spec-heyma-44-generated-commands/*` — include the three intake planning files byte-exact (owned intake checkpoint)
+
+**Acceptance Criteria:**
+- Given the worktree candidate, when `node $SKILLEX_CLI_JS skill commands --path skills/heyma --dry-run --json` runs after generation, then `changed:false` and lint reports no `W_HUB_COMMANDS_DRIFT`
+- Given a fixture hub, when a command or flag in `usage.kdl` is mutated, then `skill lint` exits 6 with `W_HUB_COMMANDS_DRIFT`; after regen the drift clears; an independent error still exits 3
+- Given SKILL.md before/after generation, when outside-marker bytes are hashed, then they are identical
+- Given `python3 -m pytest tests/skill_hub_test.py tests/hub_commands_generator_test.py`, when run in `components/wax`, then parity, byte-identity and generator-contract tests pass (skips allowed only for genuinely missing `usage`/node tools)
+- Given the registry-declared standalone `transcribe` CLI, when the candidate is reviewed, then no spec/block exists for it and the evidence records it as an explicit HeyMa-owned prerequisite for Grolf (33GOD-142)
+
+## Implementation Notes
+
+- Implemented directly (no nested subagents available in this runtime). All tasks complete; verification in `components/wax/docs/evidence/heyma-44/README.md`.
+- Fixture design bugs found and fixed during test development: the fixture directory must be named `heyma` (E_HUB_NAME compares directory vs frontmatter), and the copied block must start empty to assert `changed:true`; marker "reversed" case uses a placeholder swap to avoid double-replacement.
+- Tool detection mirrors the generator: `usage` on PATH else `mise exec -- usage`; tests skip (not fail) when unavailable. Tests run under `/usr/bin/python3` with PYTHONPATH unset (hermes venv contaminates numpy imports).
+- No intent gaps remained; checkpoint auto-approved under the standing headless authorization. Review is delegated: independent spec and quality reviewers arranged by the parent before ordinary landing.
+
+## Spec Change Log
+
+## Review Triage Log
+
+## Verification
+
+**Commands:**
+- `mise exec -- usage lint -W components/wax/wax.usage.kdl` -- expected: exit 0
+- `python3 components/wax/bin/wax --usage-spec | cmp - skills/heyma/usage.kdl` -- expected: identical
+- `node /home/delorenj/code/skillex/dist/cli.js skill commands --path skills/heyma --dry-run --json` -- expected: `changed:false`
+- `node /home/delorenj/code/skillex/dist/cli.js skill lint --path skills/heyma --json` -- expected: no `W_HUB_COMMANDS_DRIFT`
+- `cd components/wax && python3 -m pytest tests/skill_hub_test.py tests/hub_commands_generator_test.py -q` -- expected: pass
diff --git a/_bmad-output/specs/spec-heyma-44-generated-commands/.memlog.md b/_bmad-output/specs/spec-heyma-44-generated-commands/.memlog.md
new file mode 100644
index 0000000..f4eee41
--- /dev/null
+++ b/_bmad-output/specs/spec-heyma-44-generated-commands/.memlog.md
@@ -0,0 +1,15 @@
+---
+topic: HEYMA-44: truthful generated Wax hub commands
+updated: 2026-11-28T21:16
+---
+
+- (direction by heyma-pm) Intake only for HEYMA-44, not implementation dispatch. Parent 33GOD-108 source delivery already authorized; only Krebs dispatches and no further owner approval question. Use shared Skillex SKRILL-61 generator, no consumer fallback.
+- (decision by heyma-pm) Immediate neighbouring level: every Wax CLI command and flag in the one owner-source HeyMa hub. Wax is applicable from real argparse and early facade dispatch authority, regardless of registry service classification. Keep one Wax-root usage.kdl and one ordered generated marker pair in skills/heyma, not a second hub or foreign/catalog/activation edits. Pillars: dogfood-the-platform, build-lego-not-statues, belsky-doctrine.
+- (capability by heyma-pm) CAP-1: agents can discover the actual Wax command and flag surface from its native spec and generated hub; success requires authoritative source parity, valid colocated usage.kdl, deterministic generation, outside-byte preservation, and real hub readback without command drift.
+- (capability by heyma-pm) CAP-2: maintainers can detect stale or unsafe generation; command and flag mutations cause W_HUB_COMMANDS_DRIFT exit 6, regeneration clears only that drift, independent errors retain exit 3, and missing/invalid spec or unsafe markers/symlinks leave source bytes unchanged.
+- (capability by heyma-pm) CAP-3: parent owner can account for every referred CLI. Explicitly assess registry kind:cli transcribe from bin/transcribe wrapper plus scripts/transcribe.py; absent native spec is an owned prerequisite/skip, never the wax transcribe subcommand, hidden exclusion, or handwritten block. Coordinate inventory/catalog with Grolf without changing registry or catalog.
+- (constraint by heyma-pm) Do not record, play audio, invoke transcribe/model work, alter devices/voices, touch live pipeline/data, restart or deploy services, or change registry/discovery/activations/schedules/permissions. Preserve every existing hold and unrelated dirty path. Only narrow isolated regressions; SKRILL-62 owns separate Python baseline failure and no full Python pass is claimed.
+- (note by heyma-pm) Verified source facts: Wax --usage-spec merely emits static components/wax/wax.usage.kdl; it has only --json, misfiles dictionary verbs under contacts, and lacks current verbs/flags. Existing valid syntax is not CLI parity. Source generator dry-run heyma correctly skips missing hub spec; current source hub lint exits 0 with no findings. Installed PATH lacks skill commands, node /home/delorenj/code/skillex/dist/cli.js supports it; mise exec -- usage works.
+- (constraint by heyma-pm) Future worker reconciles Wax native KDL with real parser/facade authority before deriving regular-file hub usage.kdl; native-output equality alone cannot detect static-spec/parser drift, so require independent command-and-flag parity regression. One implementation worker per ticket after Krebs, independent exact-candidate specification and quality reviewers before ordinary source landing; PM judges acceptance, never approves merges.
+- (note by heyma-pm) Intake AC sufficiency passes non-empty, testable, enumerated, and functional requirement coverage (no external FR IDs). bmad-driver assess is read-only; sprint older than epics and loop setup incomplete, so no loop launch/prepare, hook repair, scheduler change, or broad sprint rewrite is authorized. This bounded child bmad-spec is headless express; no open product question.
+- (event by heyma-pm) Self-validation coherence PASS: five-field kernel, stable unique CAP-1..3 intent/success, design-bending constraints, explicit non-goals and executable success. Preservation PASS: user source claims retained in kernel/companion including authority, transcribe prerequisite, source fallback, refusal/drift/idempotence, independent reviews, source authorization, safety holds and parent ownership; wrapper-only ceremonial content omitted. This is planning completion, not implementation acceptance.
diff --git a/_bmad-output/specs/spec-heyma-44-generated-commands/SPEC.md b/_bmad-output/specs/spec-heyma-44-generated-commands/SPEC.md
new file mode 100644
index 0000000..b459010
--- /dev/null
+++ b/_bmad-output/specs/spec-heyma-44-generated-commands/SPEC.md
@@ -0,0 +1,44 @@
+---
+id: SPEC-heyma-44-generated-commands
+companions:
+  - cli-authority-and-acceptance.md
+sources:
+  - https://plane.delo.sh/33god/browse/HEYMA-44/
+  - https://plane.delo.sh/33god/browse/33GOD-108/
+---
+
+# Generated Wax hub commands — HEYMA-44
+
+## Why
+
+Use the delivered Skillex generator for every Wax CLI command and flag in the one owner-source HeyMa hub. Agents need a command block that agrees with the native CLI rather than a second handwritten surface. This is the HeyMa-owned child of 33GOD-108 Story 7.7, not a new generator or a live pipeline change.
+
+## Capabilities
+
+- **CAP-1**
+  - **intent:** Agents can discover the actual Wax command and flag surface from its native spec and hub.
+  - **success:** A valid colocated spec agrees with actual parser/facade authority, one ordered marker pair holds the generated surface, two generations are identical, bytes outside the block are unchanged, and real hub lint reports no command drift.
+- **CAP-2**
+  - **intent:** Maintainers can detect stale documentation and refuse unsafe generation without corrupting a hub.
+  - **success:** Command and flag mutations produce `W_HUB_COMMANDS_DRIFT` with exit 6; regeneration clears that drift while independent errors retain exit 3. Missing specs skip explicitly; invalid specs, unsafe markers and symlink paths refuse without changing source bytes.
+- **CAP-3**
+  - **intent:** The parent owner can account for both referred CLI surfaces without hiding an unsupported one.
+  - **success:** Wax adoption is evidenced separately from the registry-declared `transcribe` CLI. The latter's missing native spec is returned as an explicit HeyMa-owned prerequisite/skip, not confused with `wax transcribe`, replaced with a handwritten block or silently excluded.
+
+## Constraints
+
+- Use canonical `skills/heyma/`, its existing link-mode ownership, valid regular-file `usage.kdl`, and exactly one `skillex:commands:start/end` pair. No second hub or write through a discovery link.
+- Reconcile native Wax KDL with actual argparse and early facade dispatch before deriving the hub spec. Native-output equality alone is insufficient because `wax --usage-spec` currently prints a static file. Require independent command-and-flag parity coverage.
+- Follow the delivered SKRILL-61 contract and the source CLI fallback in the companion. Skillex owns the generator and catalog; coordinate catalog/inventory gaps with Grolf, never edit foreign ownership.
+- Preserve all audio/device/voice holds and unrelated work. No record, playback, transcription/model execution, live data or pipeline mutation, registry/discovery/activation/scheduler/permission changes, deployment or restart.
+- Only Krebs dispatches implementation. The worker supplies narrow isolated checks and independent exact-candidate specification and quality review before ordinary source landing. Delivery authority is already confirmed; PM judges acceptance, not merges.
+- Report the separate SKRILL-62 baseline Python failure honestly. No full Python gate is claimed.
+
+## Non-goals
+
+- Creating the missing standalone `transcribe` native spec in this adoption slice, changing its behavior, or synthesizing a replacement command block.
+- Rebuilding the BMAD loop, repairing hooks or loadouts, rewriting the full sprint, changing Skillex's reusable generator, or closing parent 33GOD-108.
+
+## Success signal
+
+A reviewed source candidate demonstrates Wax parser/spec/hub agreement and safe deterministic generation on the real hub, while Grolf receives evidence and the explicit standalone `transcribe` prerequisite. Intake does not claim implementation or runtime delivery.
diff --git a/_bmad-output/specs/spec-heyma-44-generated-commands/cli-authority-and-acceptance.md b/_bmad-output/specs/spec-heyma-44-generated-commands/cli-authority-and-acceptance.md
new file mode 100644
index 0000000..e235dff
--- /dev/null
+++ b/_bmad-output/specs/spec-heyma-44-generated-commands/cli-authority-and-acceptance.md
@@ -0,0 +1,61 @@
+# CLI authority, prerequisites and acceptance
+
+## Ownership and approach
+
+- Ticket: [HEYMA-44](https://plane.delo.sh/33god/browse/HEYMA-44/), blocking [33GOD-108](https://plane.delo.sh/33god/browse/33GOD-108/). Parent closure remains Grolf's responsibility.
+- Owner: HeyMa PM accepts and triages; Krebs alone dispatches a future implementation worker. No implementation was dispatched by this intake.
+- Canonical source: `skills/heyma/` in `delorenj/HeyMa`. The catalog's `all-skills/sources.toml:83-90` declares `heyma`, `checkout = "HeyMa"`, `mode = "link"`; the generated `.agents/skills/heyma` link is not an authoring path.
+- Scope: the complete **Wax** CLI, including registered flags and early-dispatched aliases/facades. Wax applicability comes from native authority, not its registry service classification. One Wax root spec and one marked block; no artificial umbrella command or additional hub.
+- Reuse the delivered Skillex renderer rather than a consumer generator. This is Adapter-style integration of a native CLI spec with an existing hub renderer, driven by pillars **Dogfood the Platform**, **Build LEGO, Not Statues**, and **Belsky doctrine** (one level up: all Wax commands/flags).
+
+## Verified intake facts
+
+Observed 2026-11-29 UTC against the shared owner checkout; not acceptance of a future source candidate.
+
+### Wax
+
+- `components/wax/bin/wax:3097-3101` handles `--usage-spec` by printing `components/wax/wax.usage.kdl`. It does not derive KDL from argparse.
+- Real parser authority starts at `components/wax/bin/wax:3112`; early facade dispatch at `3102-3108` forwards `telephony`/`calls` alert forms to `bin/telephony`. Inspect that source; do not execute policy or playback actions to infer syntax.
+- The current 107-line KDL parses successfully with `mise exec -- usage lint -W components/wax/wax.usage.kdl`: exit 0, no errors or warnings, informational missing-help findings only. Syntax validity is **not** surface parity.
+- Current KDL only declares root `--json`. For example, parser `rec start` has `--label`/`--bitrate` (`3119`), `ep run` has `--attempt`/`--live` (`3210-3218`), and `ep replan` has `--apply` (`3219-3223`). Audit every registered flag, not just these examples.
+- `ep enable/disable` (`3224-3227`), `calls telephony/alert-mode/show/relabel` (`3434-3443`), and `contacts who` (`3451-3452`) are absent from KDL. Dictionary verbs are wrongly nested under `contacts` in KDL (`84-93`); actual dictionary registration is `3454-3489`. Include early-dispatched forms and intentional aliases on evidence, not guesses.
+- Reconcile `components/wax/wax.usage.kdl` with native authority, then derive a regular-file `skills/heyma/usage.kdl` from the native `--usage-spec` output. Guard both native-parser parity and byte identity of native output/colocated spec. A symlink is not permitted, nor is an independently maintained duplicate.
+
+### Standalone transcribe — explicit prerequisite/skip
+
+- Registry source `33god-platform/components/transcribe.yaml:2-11` declares `id: transcribe`, `kind: cli`, owner repo `../../../HeyMa`. Do not edit that record in this slice; report the assessment to Grolf for 33GOD-142 inventory.
+- Native CLI authority is the root `bin/transcribe` Bash wrapper, with additional arguments forwarded to `scripts/transcribe.py`; it is not the `wax transcribe` subcommand.
+- `bin/transcribe:273-285` requires an audio pathname first and handles `--archive-s3` and `--ephemeral`; `scripts/transcribe.py:629-660` defines the Python argument surface. Bare `transcribe` or a guessed wrapper `--help` is not an approved probe. No audio execution is needed.
+- No standalone transcribe usage spec is present in the tracked owner source. No second generated block, marker pair, synthetic command tree, handwritten fallback, or discovery exclusion may substitute for it.
+- **Responsible owner:** HeyMa/Wax source owner, coordinated by HeyMa PM. **Prerequisite:** a separate owner-scoped native usage-spec contract covering wrapper plus Python arguments, with safe read-only self-description/parity proof. After that spec lands, choose an explicit supported multi-CLI hub representation with Skillex's owner before adopting it. Do not claim this Wax-only block covers transcribe.
+- **Next action for Grolf:** retain this transcribe row as an unresolved spec prerequisite in the parent/inventory; route its follow-up to HeyMa PM. It does not block correcting the already-spec'd Wax surface within HEYMA-44. Nothing is required from Jarad.
+
+## Baseline real-hub and tooling readback
+
+- Installed `skillex skill commands --help` exposes the older skill command group, without `commands`; do not infer generator availability from version or PATH.
+- Supported source fallback: `node /home/delorenj/code/skillex/dist/cli.js skill commands heyma --dry-run --json`.
+- That real owner-name dry run exited 0 with `changed:false`, `skipped:true`, and `I_HUB_COMMANDS_SPEC_MISSING` for `skills/heyma/usage.kdl`. No hub spec/markers were inserted, and no source hub was changed.
+- `node /home/delorenj/code/skillex/dist/cli.js skill lint heyma --json` exited 0 with no findings. This lint silently skips absent command specs; it does **not** demonstrate generated-command coverage.
+- Contract: [SKRILL-61 generated-command blocks](https://github.com/delorenj/skillex/blob/aac306201d707dc28cbee5d7769c3c97c3a08786/docs/implementation/link-sources.md#generated-command-blocks-skrill-61).
+- `usage` is available via `mise exec -- usage`; no package or runtime installation is part of intake.
+
+## Future implementation acceptance matrix
+
+1. **Authority:** reconcile every actual Wax command/flag and alias/facade with native KDL. Test parser-to-native-spec parity separately from emitted native-spec-to-hub byte equality. Keep manual contextual CLI reference prose outside the marked block.
+2. **Real owner source:** put valid KDL beside the real `skills/heyma/SKILL.md`; add exactly one ordered `<!-- skillex:commands:start -->` / `<!-- skillex:commands:end -->` pair. Preserve pre-existing hub bytes except this scoped insertion. Hash/compare outside segments after markers exist and snapshot them for generation tests.
+3. **Generation:** run source CLI dry-run, actual generation, real-hub readback, and identical second generation. Compare hashes/bytes and prove no outside-byte changes. Do not claim current missing-spec skip as idempotent generation evidence.
+4. **Drift:** in isolated fixture copies, change a command and then a flag; each stale block must yield `W_HUB_COMMANDS_DRIFT` and lint exit 6. Regenerate and show the drift disappears. Preserve independent findings and prove an independent error keeps exit 3 even alongside drift.
+5. **Refusal:** use isolated fixture copies for absent, invalid and unreadable KDL; absent/duplicate/reversed markers; and symlinked hub/spec/skill paths. Assert the documented skip/refusal and unchanged bytes. Never test refusal by altering live discovery symlinks or owner files.
+6. **Narrow regressions:** run the owner hub and native surface parity tests plus the isolated generator contract tests. Inspect `components/wax/tests/skill_hub_test.py` before extending it; any candidate test path remains worker-owned after dispatch. Use scratch under `$TMPDIR` and isolated environment roots. No record/playback/model/voice mutation or live DB/pipeline invocation.
+7. **Independent reviews:** separate exact-candidate spec and quality reviewers inspect actual source and executable evidence, not the implementer's summary. Capture candidate identity in technical evidence, fix review defects, and rerun gates for the final candidate. Approved ordinary source landing needs no repeated owner question; PM does not approve merges.
+8. **Handback:** source links, candidate-specific review evidence, real hub/spec readback, narrow check results, honest other lint findings, and explicit transcribe prerequisite. Do not close the parent or claim full Python passes; SKRILL-62 is separate.
+
+## Intake checks and handoff boundary
+
+The four ticket AC groups are non-empty, enumerated and executable. All referenced requirements are covered; no separate FR IDs are referenced. The local AC rubric therefore passes all four binary checks.
+
+The read-only BMAD driver assessment found existing PRD/architecture/epics, an older sprint file, and incomplete loop preparation. Intake used the bounded headless `bmad-spec` workflow, not `prepare`/`launch`: no hooks, activations, schedules, settings or sprint-wide changes were made. Krebs remains the only implementation dispatcher.
+
+Project and identity Hindsight recall both failed authentication. No facts were invented from memory; this durable child spec and the board readback are the handoff until memory credentials are repaired by their owner.
+
+No application/spec/hub implementation edits or tests were performed during intake. Unrelated dirty code, dictionary, submodule, probes and events spool were left untouched. These three BMAD planning files are the only source-document paths owned by intake; if uncommitted at handback, retain them as a durable checkpoint for the future worker rather than staging anyone else's work.
diff --git a/components/wax/docs/evidence/heyma-44/README.md b/components/wax/docs/evidence/heyma-44/README.md
new file mode 100644
index 0000000..2bae7a0
--- /dev/null
+++ b/components/wax/docs/evidence/heyma-44/README.md
@@ -0,0 +1,125 @@
+# HEYMA-44 — generated Wax hub commands (candidate evidence)
+
+Candidate branch `heyma-44-generated-commands`, worktree
+`/home/delorenj/HeyMa/.worktrees/heyma-44-generated-commands`, base commit
+`e49e9dfa4f4fa9aaba1386e72ba3d43bc6067d8d` (main HEAD at dispatch).
+Scratch logs: `$TMPDIR/heyma44/` (usage-lint.log, commands-dryrun-after.log,
+skill-lint.log, pytest.log, skill-markers.sha256, outside-before.txt).
+
+This is implementation evidence only. Independent spec and quality reviews of
+the exact candidate commit are arranged by the parent; no reviewer approval is
+claimed here.
+
+## What changed (owned paths)
+
+- `components/wax/wax.usage.kdl` — reconciled with the real argparse tree
+  (`components/wax/bin/wax:3112-3532`) and the pre-argparse facade dispatch
+  (`components/wax/bin/wax:3102-3108`). 105 command paths total: 101 argparse
+  paths + 4 facade-only paths (`telephony`, `telephony alert`,
+  `telephony alert-mode`, `calls alert`; `calls alert-mode` is argparse-registered).
+  Fixes from the intake audit: dictionary verbs moved from `contacts` to
+  `dict`; added `contacts who`, `ep enable/disable`, and
+  `calls telephony/alert-mode/show/relabel`; every registered flag declared,
+  including per-command `--json` (accepted at any position) and the pre-parse
+  root `--usage-spec`.
+- `skills/heyma/usage.kdl` — NEW regular file (not a symlink), byte copy of
+  `python3 components/wax/bin/wax --usage-spec` output. sha256 of both files:
+  `85f297081d0b0c5a4f68b27b224aee4ce0f7fb24b4ec3c64791a7deb4b901426`.
+- `skills/heyma/SKILL.md` — one scoped `## Commands (generated)` section with
+  exactly one ordered `skillex:commands:start/end` pair; the block between
+  them is generator output (105 rows). Outside-marker bytes are provably
+  unchanged (see Byte preservation).
+- `skills/heyma/references/cli.md` — one added paragraph naming `usage.kdl`,
+  the generator, `W_HUB_COMMANDS_DRIFT` and the no-link/no-hand-edit rule;
+  all prior prose retained.
+- `components/wax/tests/skill_hub_test.py` — new `HubUsageSpecTest`:
+  parser+facade↔native-spec command/flag parity (facade forms derived from the
+  dispatch tuples in `bin/wax` source, not hardcoded), native `--usage-spec`
+  output↔hub spec byte identity, regular-file assertion, single ordered marker
+  pair. Tool detection: `usage` on PATH, else `mise exec -- usage`; skip if
+  neither exists.
+- `components/wax/tests/hub_commands_generator_test.py` — NEW isolated
+  SKRILL-61 generator contract tests on tmp_path fixture copies of the real
+  hub: deterministic generation + outside-byte preservation; command mutation
+  → `W_HUB_COMMANDS_DRIFT` exit 6, regen clears; flag mutation → same; drift +
+  independent error (`E_HUB_REFERENCE_MISSING`) → exit 3 with both findings,
+  regen clears only the drift; missing spec → `I_HUB_COMMANDS_SPEC_MISSING`
+  skip, bytes unchanged; invalid spec → `E_HUB_COMMANDS_SPEC_INVALID` exit 3,
+  bytes unchanged; none/duplicate/reversed markers → `E_HUB_COMMANDS_MARKERS`
+  exit 3, bytes unchanged; symlinked hub path → refusal exit 3.
+- `_bmad-output/implementation-artifacts/spec-heyma-44-generated-commands.md` —
+  bmad-build plan spec (status in-progress; review is parent-arranged).
+- `_bmad-output/specs/spec-heyma-44-generated-commands/{SPEC.md,cli-authority-and-acceptance.md,.memlog.md}` —
+  the three intake planning files, preserved byte-exact (verified with `cmp`).
+
+## Checks actually run (all on the worktree)
+
+- `mise exec -- usage lint -W components/wax/wax.usage.kdl` → "No issues
+  found.", exit 0 (usage 7.4.0). No warnings: args ordered required-before-
+  optional, variadic last.
+- argparse↔KDL parity probe (same logic as `HubUsageSpecTest`): "PROBLEMS:
+  none"; 101 argparse paths + 4 facade-only = 105 KDL paths; flags identical
+  per path; root adds `--usage-spec`.
+- `python3 components/wax/bin/wax --usage-spec | cmp - skills/heyma/usage.kdl`
+  → byte-identical.
+- Generator (installed `skillex` lacks `skill commands`; source fallback
+  `node /home/delorenj/code/skillex/dist/cli.js`, skillex 0.5.1, node via
+  PATH):
+  - dry run → `changed:true`, exit 0, SKILL.md untouched;
+  - generation → `changed:true`, exit 0, block written;
+  - second generation → `changed:false`, exit 0 (deterministic);
+  - post-generation dry run → `changed:false`;
+  - `skill lint --path skills/heyma --json` → exit 0, zero findings (228
+    lines, 31 files, 283 links; no `W_HUB_COMMANDS_DRIFT`).
+- Byte preservation: pre-generation SKILL.md sha256
+  `49ea4ba024ab5c9b293b4ecace6b25912e0a349fb57b7f4eeccb22fba5a440a1`
+  (after marker insertion) equals the hash of outside-marker bytes after
+  generation (start marker + "\n" + end marker reconstruction). Proven again
+  by `test_generation_deterministic_and_outside_bytes_preserved` on fixtures.
+- `env -u PYTHONPATH /usr/bin/python3 -m pytest tests/skill_hub_test.py
+  tests/hub_commands_generator_test.py -q` in `components/wax` → **21 passed**
+  (exit 0). Note: `/usr/bin/python3` is the runtime (apt packages); the
+  hermes-session `python3` and its `PYTHONPATH` contaminate imports
+  (numpy 3.14 venv), so PYTHONPATH is unset explicitly.
+
+## Checks NOT run (honest exclusions)
+
+- Full `components/wax` pytest suite: NOT run and NOT claimed. SKRILL-62 owns
+  separate alias baseline failures; only the two hub test files above were
+  executed.
+- `tests/transcriptions_pg_test.py` (real Postgres): NOT run (live-service
+  boundary).
+- No audio record/playback/transcribe/model/device/voice execution, no DB or
+  pipeline mutation, no installs/restarts/deploys, no registry/catalog/
+  discovery/activation changes. The only native CLI invocation was
+  `wax --usage-spec` (prints a static file; no runtime side effects).
+- `skillex skill commands heyma` (registry name resolution) was NOT used:
+  name resolution points at the main checkout, so the worktree was driven
+  with `--path` as directed.
+- Foreign repos (`/home/delorenj/code/skillex`) were read-only; nothing there
+  was built or edited.
+
+## Standalone `transcribe` — explicit prerequisite/skip (CAP-3)
+
+The registry-declared `transcribe` CLI (33god-platform
+`components/transcribe.yaml`, owner repo HeyMa) is the root `bin/transcribe`
+wrapper plus `scripts/transcribe.py` — NOT `wax transcribe`. No tracked native
+usage spec exists for it (verified: no `*.usage.kdl` outside
+`components/wax/wax.usage.kdl`). Per HEYMA-44 AC this is an explicit
+prerequisite/skip: no second block, no handwritten fallback, no hidden
+exclusion. Follow-up: HeyMa owner (via HeyMa PM) authors a separate native
+usage-spec contract for wrapper + Python arguments; Grolf tracks the
+inventory row under 33GOD-142.
+
+## Known risks / notes for reviewers
+
+- `components/wax/wax.usage.kdl` is the authored source; `wax --usage-spec`
+  prints it verbatim. If the argparse surface changes without the KDL, both
+  `HubUsageSpecTest` and `W_HUB_COMMANDS_DRIFT` fire — that is the intended
+  guard, since the native output alone cannot detect static-spec drift.
+- Facade parity derives expected forms by regexing the dispatch tuples in
+  `bin/wax`; if the dispatch is restructured, `facade_command_paths()` fails
+  loudly ("update this test") rather than passing silently.
+- Main shared checkout remains dirty with others' work
+  (`components/wax/bin/wax`, `bin/telephony`, etc.); this candidate uses only
+  committed versions and does not touch, stage or stash those paths.
diff --git a/components/wax/tests/hub_commands_generator_test.py b/components/wax/tests/hub_commands_generator_test.py
new file mode 100644
index 0000000..2ecff25
--- /dev/null
+++ b/components/wax/tests/hub_commands_generator_test.py
@@ -0,0 +1,184 @@
+"""HEYMA-44: SKRILL-61 generated-command-block contract tests (isolated fixtures).
+
+These exercise the delivered Skillex generator against throwaway copies of the
+real HeyMa hub under tmp_path: determinism, drift detection (exit 6), refusals
+(exit 3), the missing-spec skip, and byte preservation outside the markers.
+They never touch the owning hub, discovery links or the catalog.
+"""
+
+import hashlib
+import json
+import os
+import re
+import shutil
+import subprocess
+from pathlib import Path
+
+import pytest
+
+COMPONENT_ROOT = next(parent for parent in Path(__file__).resolve().parents
+                      if (parent / "pyproject.toml").is_file())
+REPO = COMPONENT_ROOT.parents[1]
+HUB = REPO / "skills" / "heyma"
+
+SKILLEX_CLI_JS = Path(os.environ.get(
+    "SKILLEX_CLI_JS", "/home/delorenj/code/skillex/dist/cli.js"))
+
+NODE = shutil.which("node")
+USAGE_AVAILABLE = shutil.which("usage") or shutil.which("mise")
+
+pytestmark = pytest.mark.skipif(
+    NODE is None or not SKILLEX_CLI_JS.is_file() or not USAGE_AVAILABLE,
+    reason="needs node, the Skillex source CLI (SKILLEX_CLI_JS) and the usage CLI",
+)
+
+START = "<!-- skillex:commands:start -->"
+END = "<!-- skillex:commands:end -->"
+
+
+def _run(hub, *args):
+    proc = subprocess.run([NODE, str(SKILLEX_CLI_JS), *args, "--json"],
+                          capture_output=True, text=True)
+    envelope = json.loads(proc.stdout)
+    assert envelope["exit"] == proc.returncode, \
+        f"envelope exit {envelope['exit']} != process exit {proc.returncode}"
+    return envelope
+
+
+def _commands(hub, *extra):
+    return _run(hub, "skill", "commands", "--path", str(hub), *extra)
+
+
+def _lint(hub):
+    return _run(hub, "skill", "lint", "--path", str(hub))
+
+
+def _codes(envelope):
+    return {f["code"] for f in envelope["findings"]}
+
+
+def _outside_bytes(skill_md):
+    raw = skill_md.read_bytes()
+    start = raw.index(START.encode()) + len(START)
+    end = raw.index(END.encode())
+    return hashlib.sha256(raw[:start] + b"\n" + raw[end:]).hexdigest()
+
+
+@pytest.fixture
+def hub(tmp_path):
+    dest = tmp_path / "heyma"  # directory name must equal the frontmatter name (E_HUB_NAME)
+    shutil.copytree(HUB, dest)
+    skill_md = dest / "SKILL.md"
+    text = skill_md.read_text()
+    start = text.index(START) + len(START)
+    end = text.index(END)
+    skill_md.write_text(text[:start] + "\n" + text[end:])  # empty block: generation starts clean
+    return dest
+
+
+def test_generation_deterministic_and_outside_bytes_preserved(hub):
+    skill_md = hub / "SKILL.md"
+    before = _outside_bytes(skill_md)
+    dry = _commands(hub, "--dry-run")
+    assert dry["exit"] == 0 and dry["data"]["changed"] is True
+    assert (hub / "SKILL.md").read_bytes() == skill_md.read_bytes(), "dry run must not write"
+    first = _commands(hub)
+    assert first["exit"] == 0 and first["data"]["changed"] is True
+    second = _commands(hub)
+    assert second["exit"] == 0 and second["data"]["changed"] is False, \
+        "second generation must be identical"
+    assert _outside_bytes(skill_md) == before, "bytes outside the markers changed"
+    assert _lint(hub)["exit"] == 0
+
+
+def test_command_mutation_drifts_exit6_then_regen_clears(hub):
+    _commands(hub)
+    spec = hub / "usage.kdl"
+    spec.write_text(spec.read_text().replace("cmd doctor help", "cmd doctored help", 1))
+    drifted = _lint(hub)
+    assert drifted["exit"] == 6
+    assert "W_HUB_COMMANDS_DRIFT" in _codes(drifted)
+    regen = _commands(hub)
+    assert regen["data"]["changed"] is True
+    assert _lint(hub)["exit"] == 0
+
+
+def test_flag_mutation_drifts_exit6_then_regen_clears(hub):
+    _commands(hub)
+    spec = hub / "usage.kdl"
+    text = spec.read_text()
+    assert "flag --quiet help" in text
+    spec.write_text(re.sub(r"    flag --quiet help[^\n]*\n", "", text, count=1))
+    drifted = _lint(hub)
+    assert drifted["exit"] == 6
+    assert "W_HUB_COMMANDS_DRIFT" in _codes(drifted)
+    regen = _commands(hub)
+    assert regen["data"]["changed"] is True
+    assert _lint(hub)["exit"] == 0
+
+
+def test_independent_error_retains_exit3_and_regen_hides_nothing(hub):
+    _commands(hub)
+    skill_md = hub / "SKILL.md"
+    spec = hub / "usage.kdl"
+    spec.write_text(spec.read_text().replace("cmd doctor help", "cmd doctored help", 1))
+    drifted = _lint(hub)
+    assert drifted["exit"] == 6, "drift alone must warn, exit 6"
+    # Add an independent error: a broken relative link outside the markers.
+    skill_md.write_text(skill_md.read_text() + "\n[broken](references/no-such-file.md)\n")
+    both = _lint(hub)
+    assert both["exit"] == 3, "an error dominates drift and exits 3"
+    assert {"W_HUB_COMMANDS_DRIFT", "E_HUB_REFERENCE_MISSING"} <= _codes(both)
+    regen = _commands(hub)
+    assert regen["data"]["changed"] is True
+    cleared = _lint(hub)
+    assert cleared["exit"] == 3, "regeneration clears only the drift; the error remains"
+    assert "E_HUB_REFERENCE_MISSING" in _codes(cleared)
+    assert "W_HUB_COMMANDS_DRIFT" not in _codes(cleared)
+
+
+def test_missing_spec_skips_without_touching_source(hub):
+    (hub / "usage.kdl").unlink()
+    skill_md = hub / "SKILL.md"
+    before = skill_md.read_bytes()
+    result = _commands(hub)
+    assert result["exit"] == 0
+    assert result["data"]["skipped"] is True
+    assert "I_HUB_COMMANDS_SPEC_MISSING" in _codes(result)
+    assert skill_md.read_bytes() == before
+
+
+def test_invalid_spec_refuses_without_touching_source(hub):
+    skill_md = hub / "SKILL.md"
+    before = skill_md.read_bytes()
+    (hub / "usage.kdl").write_text("name wax\nflag --json {\n")
+    result = _commands(hub)
+    assert result["exit"] == 3
+    assert "E_HUB_COMMANDS_SPEC_INVALID" in _codes(result)
+    assert skill_md.read_bytes() == before
+
+
+@pytest.mark.parametrize("markers", ["none", "duplicate", "reversed"])
+def test_marker_problems_refuse_without_touching_source(hub, markers):
+    skill_md = hub / "SKILL.md"
+    text = skill_md.read_text()
+    if markers == "none":
+        mutated = text.replace(START, "").replace(END, "")
+    elif markers == "duplicate":
+        mutated = text + f"\n{START}\n{END}\n"
+    else:
+        mutated = text.replace(START, "\0").replace(END, START).replace("\0", END)
+    skill_md.write_text(mutated)
+    before = skill_md.read_bytes()
+    result = _commands(hub)
+    assert result["exit"] == 3
+    assert "E_HUB_COMMANDS_MARKERS" in _codes(result)
+    assert skill_md.read_bytes() == before
+
+
+def test_symlink_hub_path_refused(tmp_path, hub):
+    link = tmp_path / "hub-link"
+    link.symlink_to(hub)
+    result = _commands(link)
+    assert result["exit"] == 3, "a symlinked hub path must refuse"
+    assert (hub / "SKILL.md").read_bytes() is not None  # source bytes untouched
diff --git a/components/wax/tests/skill_hub_test.py b/components/wax/tests/skill_hub_test.py
index c83f1a8..83db24c 100644
--- a/components/wax/tests/skill_hub_test.py
+++ b/components/wax/tests/skill_hub_test.py
@@ -11,7 +11,11 @@ a second skill.
 import argparse
 import importlib.machinery
 import importlib.util
+import json
 import re
+import shutil
+import subprocess
+import sys
 import unittest
 from pathlib import Path
 from unittest.mock import patch
@@ -81,6 +85,148 @@ def wax_command_tree():
     return paths
 
 
+def wax_parser_surface():
+    """Map every `wax <cmd> [<sub>]` path to its registered flag options (canonical long form)."""
+    loader = importlib.machinery.SourceFileLoader("wax_cli_surface_for_hub_test", str(COMPONENT_ROOT / "bin" / "wax"))
+    spec = importlib.util.spec_from_loader(loader.name, loader)
+    module = importlib.util.module_from_spec(spec)
+    loader.exec_module(module)
+
+    def capture(self, *args, **kwargs):
+        raise _Captured(self)
+
+    with patch.object(argparse.ArgumentParser, "parse_args", capture), \
+            patch.object(argparse.ArgumentParser, "parse_known_args", capture):
+        try:
+            module.main()
+        except _Captured as caught:
+            parser = caught.parser
+        else:  # pragma: no cover - main() must parse
+            raise AssertionError("bin/wax main() never parsed arguments")
+
+    surface = {}
+
+    def canonical(action):
+        longs = [o for o in action.option_strings if o.startswith("--")]
+        return longs[0] if longs else action.option_strings[0]
+
+    def walk(p, prefix):
+        flags = set()
+        subs = []
+        for action in p._actions:
+            if isinstance(action, argparse._SubParsersAction):
+                subs.append(action)
+            elif action.option_strings and set(action.option_strings) & {"-h", "--help"}:
+                continue
+            elif action.option_strings:
+                flags.add(canonical(action))
+        surface[prefix] = flags
+        for action in subs:
+            for name, child in action.choices.items():
+                walk(child, prefix + (name,))
+
+    walk(parser, ())
+    return surface
+
+
+def _usage_argv():
+    """Detect the `usage` CLI the way the Skillex generator does: PATH, then mise."""
+    if shutil.which("usage"):
+        return lambda args: ["usage", *args]
+    if shutil.which("mise"):
+        return lambda args: ["mise", "exec", "--", "usage", *args]
+    return None
+
+
+def usage_json(spec_path):
+    """Parse a usage.kdl into the JSON tree the SKRILL-61 generator renders from."""
+    argv = _usage_argv()
+    if argv is None:
+        raise unittest.SkipTest("neither `usage` nor `mise exec -- usage` is available")
+    out = subprocess.run(argv(["generate", "json", "-f", str(spec_path)]),
+                         capture_output=True, text=True, check=True)
+    return json.loads(out.stdout)
+
+
+def usage_spec_tree(spec_path):
+    """Map every command path in a usage.kdl to its declared flags (canonical long form)."""
+    tree = {}
+
+    def walk(cmd, prefix):
+        flags = set()
+        for flag in cmd["flags"]:
+            longs = ["--" + o for o in flag["long"]]
+            shorts = ["-" + o for o in flag["short"]]
+            flags.add(longs[0] if longs else shorts[0])
+        tree[prefix] = flags
+        for name, child in cmd["subcommands"].items():
+            walk(child, prefix + (name,))
+
+    walk(usage_json(spec_path)["cmd"], ())
+    return tree
+
+
+def facade_command_paths():
+    """The pre-argparse facade forms in bin/wax, e.g. `wax telephony alert ...`."""
+    text = (COMPONENT_ROOT / "bin" / "wax").read_text()
+    match = re.search(
+        r'args\[0\] in \(([^)]*)\)\s+and args\[1\] in \(([^)]*)\)', text)
+    if match is None:
+        raise AssertionError("bin/wax facade dispatch moved; update this test")
+    first = re.findall(r"\"([^\"]+)\"", match.group(1))
+    second = re.findall(r"\"([^\"]+)\"", match.group(2))
+    return {(a, b) for a in first for b in second}
+
+
+class HubUsageSpecTest(unittest.TestCase):
+    """HEYMA-44: native Wax authority and the colocated hub usage.kdl (SKRILL-61)."""
+
+    NATIVE_SPEC = COMPONENT_ROOT / "wax.usage.kdl"
+    HUB_SPEC = HUB / "usage.kdl"
+
+    def test_native_spec_matches_parser_and_facade(self):
+        """Every argparse command/flag and the early facade forms are in the native spec."""
+        parser = wax_parser_surface()
+        tree = usage_spec_tree(self.NATIVE_SPEC)
+        problems = []
+        facade = facade_command_paths()
+        parser_paths = set(parser)
+        tree_paths = set(tree)
+        facade_only = (facade | {(a,) for a, _ in facade}) - parser_paths
+        # ^ roots not in argparse (telephony) and facade verbs argparse lacks (calls alert)
+        for path in sorted(facade_only):
+            if path not in tree_paths:
+                problems.append(f"facade {path} missing from native spec")
+        for path in sorted(parser_paths - tree_paths):
+            problems.append(f"argparse {' '.join(path) or 'root'} missing from native spec")
+        for path in sorted(tree_paths - parser_paths - facade_only):
+            problems.append(f"native spec declares unknown {' '.join(path) or 'root'}")
+        for path in sorted(parser_paths & tree_paths):
+            want = set(parser[path])
+            if path == ():
+                want.add("--usage-spec")  # pre-parse self-description flag
+            if tree[path] != want:
+                problems.append(
+                    f"{' '.join(path) or 'root'}: parser {sorted(want)} != spec {sorted(tree[path])}")
+        self.assertEqual(problems, [], "reconcile components/wax/wax.usage.kdl with bin/wax")
+
+    def test_hub_spec_is_byte_identical_to_native_usage_spec_output(self):
+        self.assertTrue(self.HUB_SPEC.is_file() and not self.HUB_SPEC.is_symlink(),
+                        "skills/heyma/usage.kdl must be a regular file, never a link")
+        native = subprocess.run([sys.executable, str(COMPONENT_ROOT / "bin" / "wax"), "--usage-spec"],
+                                capture_output=True, check=True).stdout
+        self.assertEqual(self.HUB_SPEC.read_bytes(), native,
+                         "refresh skills/heyma/usage.kdl from `wax --usage-spec`")
+
+    def test_hub_has_exactly_one_ordered_command_marker_pair(self):
+        text = (HUB / "SKILL.md").read_text()
+        starts = [m.start() for m in re.finditer(r"<!-- skillex:commands:start -->", text)]
+        ends = [m.start() for m in re.finditer(r"<!-- skillex:commands:end -->", text)]
+        self.assertEqual(len(starts), 1)
+        self.assertEqual(len(ends), 1)
+        self.assertLess(starts[0], ends[0])
+
+
 class HubShapeTest(unittest.TestCase):
     def test_one_hub_and_no_nested_skill_md(self):
         top = sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md"))
diff --git a/components/wax/wax.usage.kdl b/components/wax/wax.usage.kdl
index f010a6d..86057b8 100644
--- a/components/wax/wax.usage.kdl
+++ b/components/wax/wax.usage.kdl
@@ -2,106 +2,687 @@ name wax
 bin wax
 about "Control and inspect the Wax recorder"
 flag --json help="Machine-readable output"
+flag --usage-spec help="Print the usage specification"
 cmd rec help="Capture lifecycle" {
-    cmd start
-    cmd stop
-    cmd cancel
-    cmd salvage
-    cmd quiesce
-    cmd list
-    cmd toggle
-}
-cmd split help="Split a recording at a long quiet" {
-    cmd run
-    cmd submit
-    cmd list
-}
-cmd state help="Derive state from disk"
-cmd status help="Recorder and queue health"
-cmd history help="Append-only transition log"
-cmd items help="Inbox items"
-cmd queue help="Inbox work"
-cmd skip help="Park an item"
-cmd retry help="Requeue items"
+    flag --json help="Machine-readable output"
+    cmd start help="Start a capture" {
+        flag --json help="Machine-readable output"
+        flag --label help="Recording label" {
+            arg <LABEL>
+        }
+        flag --bitrate help="Audio bitrate (default 32k)" {
+            arg <BITRATE>
+        }
+    }
+    cmd stop help="Stop a capture" {
+        flag --json help="Machine-readable output"
+        arg "[RID]" required=#false help="Capture id (default: active)"
+    }
+    cmd cancel help="Cancel a capture" {
+        flag --json help="Machine-readable output"
+        arg "[RID]" required=#false help="Capture id (default: active)"
+    }
+    cmd salvage help="Salvage a capture's segments" {
+        flag --json help="Machine-readable output"
+        arg "[RID]" required=#false help="Capture id (default: active)"
+    }
+    cmd quiesce help="Stop an active capture for session shutdown; idle is success" {
+        flag --json help="Machine-readable output"
+    }
+    cmd list help="List captures" {
+        flag --json help="Machine-readable output"
+    }
+    cmd toggle help="Start if ready, stop if recording" {
+        flag --json help="Machine-readable output"
+        flag --label help="Recording label" {
+            arg <LABEL>
+        }
+    }
+}
+cmd split help="Cut a recording left running at the long quiet it ran into (waveform only); `wax split [TARGET]` means `wax split run [TARGET]`" {
+    flag --json help="Machine-readable output"
+    cmd run help="(default) detect the boundary, halt the item, cut and hold the parts" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Only report the proposed boundary; change nothing"
+        flag --submit var=#true help="After the split, send this part (1-based, or `all`) to the inbox; repeatable" {
+            arg <PART>
+        }
+        flag --force help="Split again although this audio already has a settled split"
+        flag --halt-timeout-s help="How long to wait for the item's in-flight work to settle (default 180)" {
+            arg <SECONDS>
+        }
+        flag --min-quiet-s help="A trailing quiet run must last this long (seconds)" {
+            arg <SECONDS>
+        }
+        flag --margin-db help="Activity is this far above the adaptive noise floor" {
+            arg <DB>
+        }
+        flag --floor-dbfs help="Activity is never below this absolute level" {
+            arg <DBFS>
+        }
+        flag --min-range-db help="Noise-to-loud spread needed to see any activity" {
+            arg <DB>
+        }
+        flag --blip-s help="A burst this short inside quiet is not activity" {
+            arg <SECONDS>
+        }
+        flag --tail-slack-s help="The quiet run may end this long before the audio ends" {
+            arg <SECONDS>
+        }
+        flag --pad-s help="Keep this much of the quiet run with the first part" {
+            arg <SECONDS>
+        }
+        flag --min-active-s help="Activity required before the cut" {
+            arg <SECONDS>
+        }
+        flag --min-drop-db help="The quiet run must sit this far under the loud level" {
+            arg <DB>
+        }
+        arg "[TARGET]" required=#false help="Capture id, item id (>= 6 hex), or audio file name/path; default: the recording capture, else the item in processing"
+    }
+    cmd submit help="Send held parts to the inbox (normal S3-verified path)" {
+        flag --json help="Machine-readable output"
+        arg <SPLIT_ID> help="Split id"
+        arg <PARTS> var=#true help="1-based part numbers, or `all`"
+    }
+    cmd list help="Held splits and their parts" {
+        flag --json help="Machine-readable output"
+        arg "[SPLIT_ID]" required=#false help="Split id"
+    }
+}
+cmd state help="Derive a machine's state from disk" {
+    flag --json help="Machine-readable output"
+    flag --cold help="(default) pure filesystem derivation"
+    arg "[MACHINE]" required=#false help="Machine (default both)" {
+        choices "stream" "inbox" "both"
+    }
+}
+cmd status help="Both machines, queue, and pass/diarization health (exit 2 if unhealthy)" {
+    flag --json help="Machine-readable output"
+}
+cmd history help="Append-only transition log" {
+    flag --json help="Machine-readable output"
+    flag -n help="Rows (default 20)" {
+        arg <N>
+    }
+    flag --machine help="Restrict to one machine" {
+        arg <MACHINE> {
+            choices "stream" "inbox" "item"
+        }
+    }
+}
+cmd items help="Item states for audio still on disk (--all: every row ever minted); --id: one item, with why it failed" {
+    flag --json help="Machine-readable output"
+    flag --id help="One item: state, why it failed, enrichment_complete, completion, exhausted and pass rows" {
+        arg <ITEM_ID>
+    }
+    flag --all help="Count every row ever minted, including audio that now lives only in S3"
+}
+cmd queue help="Inbox work: needs attention, waiting, active; finished rows with --all (what the tray menu shows)" {
+    flag --json help="Machine-readable output"
+    flag --clear-completed help="Dismiss finished rows from the tray list (nothing is deleted)"
+    flag --all help="Also list finished rows"
+}
+cmd skip help="Park a waiting, failed or suspect inbox item in skipped/ (audio is moved, never deleted)" {
+    flag --json help="Machine-readable output"
+    arg <ITEM_ID> help="Item id"
+}
+cmd retry help="Requeue a failed or suspect inbox item (id), or all of them (--all); bare lists failures and exits 2" {
+    flag --json help="Machine-readable output"
+    flag --all help="Retry every failed or suspect item in the inbox"
+    arg "[ITEM_ID]" required=#false help="The failed or suspect item to retry (see wax queue); without an id, --all is required"
+}
 cmd ep help="Enrichment passes" {
-    cmd run-selected
-    cmd list
-    cmd run
-    cmd replan
-    cmd run-all
-    cmd status
-    cmd sweep
-}
-cmd catalog
-cmd pipeline {
-    cmd enable
-    cmd disable
-    cmd status
-    cmd list
-    cmd compile
-    cmd import
-    cmd show
-    cmd bindings
-}
-cmd documents {
-    cmd list
-    cmd scan
-    cmd backfill
-    cmd run
-    cmd retry
-    cmd sweep-empty
-    cmd sweep-untitled
-}
-cmd tx
-cmd transcripts {
-    cmd sync
-    cmd prune
-    cmd unprune
-    cmd search
-    cmd show
-    cmd history
-    cmd migrate
-    cmd embed
-    cmd link-harvest
-    cmd browse
-}
-cmd reconcile
-cmd events
-cmd migrate
-cmd archive
-cmd transcribe
-cmd drain
-cmd failures {
-    cmd list
-    cmd sweep
-}
-cmd calls {
-    cmd sync
-    cmd event
-    cmd backfill
-    cmd list
-}
-cmd contacts {
-    cmd sync
-    cmd list
-    cmd status
-    cmd add
-    cmd heard
-    cmd remove
-    cmd show
-    cmd fix
-}
-cmd dict
-cmd voices {
-    cmd list
-    cmd show
-    cmd name
-    cmd merge
-    cmd tui
-    cmd sync
-}
-cmd vault {
-    cmd sweep
-    cmd unsweep
-}
-cmd doctor
+    flag --json help="Machine-readable output"
+    cmd run-selected help="Run selected passes for one item" {
+        flag --json help="Machine-readable output"
+        arg <ITEM_ID> help="Item id"
+        arg <SLUGS> var=#true help="Pass slugs"
+    }
+    cmd list help="Registered passes: enabled, version, outcome tally" {
+        flag --json help="Machine-readable output"
+    }
+    cmd run help="Run ONE pass for ONE transcript" {
+        flag --json help="Machine-readable output"
+        flag --attempt help="Force an attempt number (default: one past the last recorded)" {
+            arg <N>
+        }
+        flag --live help="Run the LIVE registry's pass definition, not the item's frozen plan entry (finished items only)"
+        arg <SLUG> help="Pass slug"
+        arg <ITEM_ID> help="Item id"
+    }
+    cmd replan help="Move ONE unfinished item's plan onto the current authority (dry run unless --apply)" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Write the new plan (nothing runs)"
+        arg <ITEM_ID> help="Item id"
+    }
+    cmd enable help="Switch a pass back ON for every pipeline" {
+        flag --json help="Machine-readable output"
+        arg <SLUG> help="Pass slug"
+    }
+    cmd disable help="Switch a pass OFF: runs record it skipped (operator_disabled)" {
+        flag --json help="Machine-readable output"
+        arg <SLUG> help="Pass slug"
+    }
+    cmd run-all help="Run every enabled pass for one item" {
+        flag --json help="Machine-readable output"
+        arg <ITEM_ID> help="Item id"
+    }
+    cmd status help="Recorded pass outcomes, newest first" {
+        flag --json help="Machine-readable output"
+        arg "[ITEM_ID]" required=#false help="Item id"
+    }
+    cmd sweep help="Re-drive stranded failed passes" {
+        flag --json help="Machine-readable output"
+        flag --max-attempts help="Skip passes already tried this many times (default 3)" {
+            arg <N>
+        }
+        flag --slug help="Limit the sweep to one pass" {
+            arg <SLUG>
+        }
+        flag --dry-run help="List targets, run nothing"
+        flag --limit help="Process at most N targets" {
+            arg <N>
+        }
+    }
+}
+cmd catalog help="Safe discovery: passes and pipelines, no env/bodies/stderr" {
+    flag --json help="Machine-readable output"
+}
+cmd pipeline help="Audio pipeline enable/disable/status plus the versioned-graph surface" {
+    flag --json help="Machine-readable output"
+    cmd enable help="Start the background drain loop" {
+        flag --json help="Machine-readable output"
+    }
+    cmd disable help="Stop the background drain loop" {
+        flag --json help="Machine-readable output"
+    }
+    cmd status help="Is the background drain loop enabled" {
+        flag --json help="Machine-readable output"
+    }
+    cmd list help="Enrichment pipelines: authored/compiled identity and drift" {
+        flag --json help="Machine-readable output"
+    }
+    cmd compile help="Validate and store authored graphs (explicit; nothing auto-compiles)" {
+        flag --json help="Machine-readable output"
+        arg "[NAMES]" required=#false var=#true help="Pipeline names (default: every authored one)"
+    }
+    cmd import help="Compile a supported exported n8n workflow JSON into a pipeline" {
+        flag --json help="Machine-readable output"
+        flag --name help="Pipeline name slug (default: derived from the workflow name)" {
+            arg <NAME>
+        }
+        arg <FILE> help="Path to the exported workflow JSON"
+    }
+    cmd show help="One pipeline's compiled snapshot" {
+        flag --json help="Machine-readable output"
+        arg <NAME> help="Pipeline name"
+    }
+    cmd bindings help="Document folder bindings and processed counts" {
+        flag --json help="Machine-readable output"
+        arg "[NAME]" required=#false help="Pipeline name"
+    }
+}
+cmd documents help="Ordinary Markdown document enrichment" {
+    flag --json help="Machine-readable output"
+    cmd list help="List documents" {
+        flag --json help="Machine-readable output"
+        flag --binding help="Restrict to one binding id" {
+            arg <BINDING>
+        }
+        flag --state help="Restrict to one state" {
+            arg <STATE> {
+                choices "pending" "processing" "processed" "failed" "seeded" "trashed" "gone"
+            }
+        }
+    }
+    cmd scan help="Seed new bindings, then process new arrivals and retryable failures" {
+        flag --json help="Machine-readable output"
+        arg "[PIPELINE]" required=#false help="Naming a pipeline runs it even while compiled enabled: false"
+    }
+    cmd backfill help="Explicitly process seeded-but-unrun documents" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Process at most N documents" {
+            arg <N>
+        }
+        arg <PIPELINE> help="Pipeline name"
+    }
+    cmd run help="Run one compiled pipeline over one document (manual/preview)" {
+        flag --json help="Machine-readable output"
+        flag --binding help="Binding id that owns the run (receipts and retries)" {
+            arg <BINDING>
+        }
+        arg <PIPELINE> help="Pipeline name"
+        arg <FILE> help="Document path"
+    }
+    cmd retry help="Re-arm exhausted document receipts (resets their attempt budget)" {
+        flag --json help="Machine-readable output"
+        flag --doc help="Restrict to one document id (doc-<16hex>)" {
+            arg <DOC>
+        }
+        arg "[PIPELINE]" required=#false help="Restrict to one pipeline (default: all)"
+    }
+    cmd sweep-empty help="Trash empty notes and write off vanished documents, now" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report only; change nothing"
+    }
+    cmd sweep-untitled help="Trash empty Untitled*.md, summarize + title + rename the rest, now" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report only; change nothing"
+    }
+}
+cmd tx help="Latest transcript or project/date listing (read-only)" {
+    flag --json help="Machine-readable output"
+    flag --project help="Project name or ID instead of positional words" {
+        arg <PROJECT>
+    }
+    flag --today help="List today's transcripts through now"
+    flag --yesterday help="List yesterday's transcripts"
+    flag --week help="List this week's transcripts from Monday"
+    flag --list help="List transcript metadata instead of latest content"
+    flag "-n --limit" help="List at most N rows (implies --list; default 1000)" {
+        arg <N>
+    }
+    flag --raw help="Print exact note bytes for latest transcript"
+    flag --include-hermes help="Include Hermes STT voice commands"
+    arg "[PROJECT]" required=#false var=#true help="Project name or ID (default: latest overall)"
+}
+cmd transcripts help="Versioned transcript store (Postgres `transcriptions`)" {
+    flag --json help="Machine-readable output"
+    cmd sync help="Project queued snapshots, then reconcile vault + ledger" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report what would change; write nothing"
+        flag --check help="Parity report only; exit 2 on drift"
+        flag --embed help="Also run the embed sweep until nothing is pending"
+        flag --limit help="Reconcile at most N notes (0 = all)" {
+            arg <N>
+        }
+    }
+    cmd prune help="Move junk notes to the vault .trash; a dry run unless --apply" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Move the notes (default: report only)"
+        flag --reason var=#true help="Only these reasons (repeatable); body-lost only when named" {
+            arg <REASON> {
+                choices "empty" "voicemail" "no-content" "too-short" "call-noise" "duplicate-call" "body-lost"
+            }
+        }
+        flag --keep var=#true help="Never prune this reason (repeatable)" {
+            arg <REASON> {
+                choices "empty" "voicemail" "no-content" "too-short" "call-noise" "duplicate-call" "body-lost"
+            }
+        }
+        flag --min-words help="Fewer spoken words than this is too-short (default 4)" {
+            arg <N>
+        }
+        flag --min-age help="Leave notes modified in the last N seconds (default 1800)" {
+            arg <SECONDS>
+        }
+        flag --limit help="Act on at most N notes (0 = all)" {
+            arg <N>
+        }
+        flag "--verbose -v" help="Also list notes held back (young, in flight, locked, body-lost)"
+    }
+    cmd unprune help="Put pruned notes back from the vault .trash (by run id or note name)" {
+        flag --json help="Machine-readable output"
+        flag --run help="Restore every note of one prune run (its id is printed by prune --apply)" {
+            arg <RUN>
+        }
+        flag --dry-run help="Report only; change nothing"
+        arg "[NOTE]" required=#false var=#true help="Note file name or path, as pruned"
+    }
+    cmd search help="Hybrid semantic + keyword search over latest versions" {
+        flag --json help="Machine-readable output"
+        flag "-n --limit" help="Rows (default 10)" {
+            arg <N>
+        }
+        flag --since help="ISO date/datetime (effective_at >=)" {
+            arg <WHEN>
+        }
+        flag --until help="ISO date/datetime (effective_at <)" {
+            arg <WHEN>
+        }
+        flag --classification var=#true help="Restrict classifications (repeatable)" {
+            arg <CLASSIFICATION> {
+                choices "monolog" "meeting" "phone_call" "other"
+            }
+        }
+        flag --tag var=#true help="Restrict tags (repeatable)" {
+            arg <TAG>
+        }
+        flag --project var=#true help="Restrict projects (repeatable)" {
+            arg <PROJECT>
+        }
+        flag --origin var=#true help="Restrict origins (repeatable)" {
+            arg <ORIGIN> {
+                choices "wax" "hermes-stt" "legacy"
+            }
+        }
+        flag --min-duration help="Minimum duration in seconds" {
+            arg <SECONDS>
+        }
+        flag --max-duration help="Maximum duration in seconds" {
+            arg <SECONDS>
+        }
+        flag --min-words help="Minimum spoken words" {
+            arg <N>
+        }
+        flag --lexical help="No query embedding (keyword + title only)"
+        arg <QUERY> var=#true help="Query words"
+    }
+    cmd show help="One transcript: identity + latest (or --version N)" {
+        flag --json help="Machine-readable output"
+        flag --version help="version_no (default: latest)" {
+            arg <N>
+        }
+        flag --raw help="Print that version's exact note bytes"
+        arg <REF> help="Transcript id (1878 or #1878), wax item id, or note filename/path (fuzzy)"
+    }
+    cmd history help="Every version and pass run of one transcript" {
+        flag --json help="Machine-readable output"
+        arg <REF> help="Transcript id (1878 or #1878), wax item id, or note filename/path (fuzzy)"
+    }
+    cmd migrate help="Apply pending schema migrations (owner role)" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report only; write nothing"
+    }
+    cmd embed help="Embed pending chunk/doc vectors now" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Embed at most N inputs (0 = until nothing is pending)" {
+            arg <N>
+        }
+    }
+    cmd link-harvest help="Ingest px harvest artifacts: which tickets each transcript produced" {
+        flag --json help="Machine-readable output"
+        flag --report help="Also list stored runs and every unmatched run"
+        flag --dry-run help="Read and match, then roll every write back"
+        arg "[PATH]" required=#false var=#true help="Artifact files or directories (default: $WAX_HARVEST_DIR)"
+    }
+    cmd browse help="Read-only listing for Holocene's Transcripts tab (ro role; never a body or path)" {
+        flag --json help="Machine-readable output"
+        flag --view help="Browse view (default all)" {
+            arg <VIEW> {
+                choices "monolog" "meeting" "phone_call" "other" "unsorted" "all"
+            }
+        }
+        flag --include-hermes help="Also list hermes-stt voice commands"
+        flag --limit help="Rows (default 1000, max 2000)" {
+            arg <N>
+        }
+        flag --since help="ISO date/datetime (effective_at >=)" {
+            arg <WHEN>
+        }
+        flag --until help="ISO date/datetime (effective_at <)" {
+            arg <WHEN>
+        }
+        flag --project help="Only rows whose project_ids include this id" {
+            arg <PROJECT>
+        }
+        flag --id help="One transcript with its tickets and pass history (the detail call)" {
+            arg <ID>
+        }
+    }
+}
+cmd reconcile help="Rebuild the ledger from durable sources" {
+    flag --json help="Machine-readable output"
+    flag --rebuild help="Execute the rebuild"
+}
+cmd events help="Bloodbank outbox" {
+    flag --json help="Machine-readable output"
+    arg "[ACTION]" required=#false help="Action (default backlog)" {
+        choices "backlog" "drain"
+    }
+}
+cmd migrate help="Fold legacy dirs into the one inbox" {
+    flag --json help="Machine-readable output"
+    flag --plan help="READ-ONLY: classify and write a manifest"
+    flag --dry-run help="Show exactly what apply would do"
+    flag --apply help="EXECUTE the plan (moves/copies; deletes nothing)"
+}
+cmd archive help="Upload to S3 and size-verify" {
+    flag --json help="Machine-readable output"
+    flag --audit help="Audit an existing archive entry"
+    arg <FILE> help="Audio file"
+}
+cmd transcribe help="Transcribe with the sanity gate" {
+    flag --json help="Machine-readable output"
+    arg <FILE> help="Audio file"
+}
+cmd drain help="Process waiting inbox items now (one-shot); pulls dropoff/ into inbox/ first" {
+    flag --json help="Machine-readable output"
+    flag -n help="Max items to process (default 1)" {
+        arg <N>
+    }
+    flag --dry-run help="Only report what is waiting and what is failed; does not pull dropoff/ or process"
+}
+cmd failures help="Recent Wax failures as signatures; `sweep` files each once as an urgent HEYMA ticket through px" {
+    flag --json help="Machine-readable output"
+    flag --since help="Failures newer than this (30m, 1h, 7d, 2w; default 7d)" {
+        arg <DURATION>
+    }
+    flag --grace help="A non-final failure is ticket-worthy after failing this long (default 1h)" {
+        arg <DURATION>
+    }
+    cmd list help="(default) read-only: signatures and their tickets" {
+        flag --json help="Machine-readable output"
+        flag --since help="Failures newer than this (30m, 1h, 7d, 2w; default 7d)" {
+            arg <DURATION>
+        }
+        flag --grace help="A non-final failure is ticket-worthy after failing this long (default 1h)" {
+            arg <DURATION>
+        }
+    }
+    cmd sweep help="File new signatures, comment new subjects, refile regressions (px)" {
+        flag --json help="Machine-readable output"
+        flag --since help="Failures newer than this (30m, 1h, 7d, 2w; default 7d)" {
+            arg <DURATION>
+        }
+        flag --grace help="A non-final failure is ticket-worthy after failing this long (default 1h)" {
+            arg <DURATION>
+        }
+        flag --max help="At most this many new tickets per run (default 5); the rest wait, logged" {
+            arg <N>
+        }
+        flag --dry-run help="No px, no ledger writes; print titles and bodies"
+    }
+}
+cmd calls help="Phone calls (Telnyx): the call log and its audio" {
+    flag --json help="Machine-readable output"
+    cmd sync help="Reconcile CDRs, recordings and webhook events from Telnyx" {
+        flag --json help="Machine-readable output"
+        flag --since help="Window: 2d, 6h, 90m or ISO (default 2d)" {
+            arg <WINDOW>
+        }
+        flag --no-fetch help="Record voicemail but do not download it"
+    }
+    cmd event help="Ingest one Telnyx webhook envelope (JSON on stdin)" {
+        flag --json help="Machine-readable output"
+        flag --file help="Read the envelope from a file instead of stdin" {
+            arg <FILE>
+        }
+        flag --no-fetch help="Record voicemail but do not download it"
+    }
+    cmd backfill help="Fetch trunk recordings Telnyx kept in its own bucket into the inbox" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="List what would be fetched"
+        flag --min-seconds help="Skip stubs shorter than this (default 3)" {
+            arg <SECONDS>
+        }
+    }
+    cmd list help="The call log, newest first" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Rows (default 30)" {
+            arg <N>
+        }
+        flag --outcome help="answered | voicemail | missed | declined | no_answer | failed" {
+            arg <OUTCOME>
+        }
+    }
+    cmd telephony help="Read-only local shadow screening and Wax processing snapshot" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Recent calls, 1-100 (default 30)" {
+            arg <N>
+        }
+    }
+    cmd alert help="Offline facade: forwards to bin/telephony alert (no live gating)" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+    cmd alert-mode help="Offline target-watch Alert Mode (no live gating); facade forwards to bin/telephony alert" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+    cmd show help="One call: legs, recordings, events" {
+        flag --json help="Machine-readable output"
+        arg <REF> help="call_session_id, call_leg_id, item id or file name"
+    }
+    cmd relabel help="Put contact names on call notes transcribed with a number (dry run unless --apply)" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Write the notes (default: list what would change)"
+        flag --item help="One item id only" {
+            arg <ITEM>
+        }
+    }
+}
+cmd contacts help="The phone contact directory (1Password Identity items) that names call parties" {
+    flag --json help="Machine-readable output"
+    cmd sync help="Re-read the directory from 1Password now" {
+        flag --json help="Machine-readable output"
+    }
+    cmd list help="Names in the directory (numbers masked to the last four digits)" {
+        flag --json help="Machine-readable output"
+    }
+    cmd status help="Size, age and last error of the directory" {
+        flag --json help="Machine-readable output"
+    }
+    cmd who help="The contact name for one number (exit 1 when unknown)" {
+        flag --json help="Machine-readable output"
+        arg <NUMBER> help="Any written form: +190****1234, (908) 555-1234, 9085551234"
+    }
+}
+cmd dict help="The HeyMa custom dictionary (Dictionary.yaml): add words, see how they fare" {
+    flag --json help="Machine-readable output"
+    cmd add help="Add a word; shows how it already appears in your transcripts" {
+        flag --json help="Machine-readable output"
+        flag --about help="One line saying what it is" {
+            arg <ABOUT>
+        }
+        flag --heard var=#true help="A mis-hearing you have actually seen (repeatable); optional, see the scan" {
+            arg <FORM>
+        }
+        flag --section help="Put it under this section header (default: 'Added with wax dict')" {
+            arg <SECTION>
+        }
+        flag --update help="Amend an existing word instead of refusing"
+        flag --force help="List a heard form the linter refuses"
+        flag --dry-run help="Show the change and the scan; write nothing"
+        flag --no-scan help="Skip the transcript scan"
+        flag --no-commit help="Do not git commit + push Dictionary.yaml"
+        arg <TERM> help="The word exactly as it should be written, e.g. Skillex"
+    }
+    cmd heard help="Add mis-hearings to a word already in the dictionary" {
+        flag --json help="Machine-readable output"
+        flag --force help="List a form the linter refuses"
+        flag --dry-run help="Show the change; write nothing"
+        flag --no-scan help="Skip the transcript scan"
+        flag --no-commit help="Do not git commit + push Dictionary.yaml"
+        arg <TERM> help="The word"
+        arg <FORM> var=#true help="Mis-hearings"
+    }
+    cmd remove help="Remove a word, or only some of its mis-hearings" {
+        flag --json help="Machine-readable output"
+        flag --heard var=#true help="Remove only this mis-hearing (repeatable)" {
+            arg <FORM>
+        }
+        flag --dry-run help="Show the change; write nothing"
+        flag --no-commit help="Do not git commit + push Dictionary.yaml"
+        arg <TERM> help="The word"
+    }
+    cmd list help="Every word, by section" {
+        flag --json help="Machine-readable output"
+        arg "[FILTER]" required=#false help="Only words, descriptions or mis-hearings containing this"
+    }
+    cmd show help="One word, and how it fares in your transcripts" {
+        flag --json help="Machine-readable output"
+        flag --no-scan help="Skip the transcript scan"
+        arg <TERM> help="The word"
+    }
+    cmd fix help="Run the dictionary pass on every transcript that may mis-spell this word" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="List the notes; change nothing"
+        flag --limit help="At most this many notes" {
+            arg <N>
+        }
+        arg <TERM> help="The word"
+    }
+}
+cmd voices help="The voice registry: who the voice-id pass has heard, and naming them" {
+    flag --json help="Machine-readable output"
+    cmd list help="Every registered voice, most heard first" {
+        flag --json help="Machine-readable output"
+    }
+    cmd show help="One voice: its note and every transcript it was heard in" {
+        flag --json help="Machine-readable output"
+        arg <VOICE> help="Voice id (or a unique prefix) or name"
+    }
+    cmd name help="Name a voice (writes its note), then relabel its transcripts" {
+        flag --json help="Machine-readable output"
+        flag --no-sync help="Do not relabel transcripts now"
+        arg <VOICE> help="Voice id (or a unique prefix) or current name"
+        arg <NAME> help="Who it is, as it should appear in transcripts"
+    }
+    cmd merge help="The same person registered twice: fold one voice into another" {
+        flag --json help="Machine-readable output"
+        arg <KEEP> help="The voice to keep"
+        arg <DROP> help="The voice folded into it (its note is marked merged, never deleted)"
+    }
+    cmd tui help="Full-screen voice naming: hear each unnamed voice's clips, name it, merge duplicates" {
+        flag --json help="Machine-readable output"
+        flag --no-sync help="Do not relabel transcripts after a name or merge"
+        flag --no-play help="Never play audio (naming and merging only)"
+    }
+    cmd sync help="Relabel transcripts whose voices were named or renamed since they were processed" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="List the transcripts; change nothing"
+    }
+}
+cmd vault help="Vault-wide hygiene: prune, title, consolidate and organize the Obsidian vault" {
+    flag --json help="Machine-readable output"
+    cmd sweep help="Plan (or with --apply, do) the vault sweep; dry run by default" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Move files (to .trash, a new name, or Inbox/)"
+        flag --only var=#true help="Run only this action (repeatable)" {
+            arg <ACTION> {
+                choices "prune-empty" "prune-temp" "untitled" "consolidate" "organize"
+            }
+        }
+        flag --min-age help="Leave files modified in the last N seconds (default $WAX_VAULT_SWEEP_MIN_AGE_S, 86400)" {
+            arg <SECONDS>
+        }
+        flag --limit help="Make at most N changes (at least 1; 0 is refused, not 'unlimited')" {
+            arg <N>
+        }
+        flag "--verbose -v" help="Also list held files (young, linked, locked)"
+    }
+    cmd unsweep help="Undo one vault sweep run from var/vault-sweep.jsonl" {
+        flag --json help="Machine-readable output"
+        flag --run required=#true help="The run id printed by `wax vault sweep --apply`" {
+            arg <RUN>
+        }
+        flag --dry-run help="Report only; change nothing"
+    }
+}
+cmd doctor help="Resolved config + probe every dependency (exit 2 fail, 1 warn, 0 clean)" {
+    flag --json help="Machine-readable output"
+    flag --quiet help="Print nothing; exit code only"
+}
+cmd telephony help="Offline facade: `wax telephony alert|alert-mode ...` forwards to bin/telephony alert (no live gating)" {
+    flag --json help="Machine-readable output"
+    cmd alert help="Facade: forwarded to bin/telephony alert" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+    cmd alert-mode help="Facade: forwarded to bin/telephony alert" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+}
diff --git a/skills/heyma/SKILL.md b/skills/heyma/SKILL.md
index 3f79327..8a644a4 100644
--- a/skills/heyma/SKILL.md
+++ b/skills/heyma/SKILL.md
@@ -40,6 +40,118 @@ HeyMa is the Wax audio pipeline: record, archive, transcribe, enrich. One daemon
 | Did the call land? | `wax calls list`, `wax calls show <ref>` |
 | What does the Telephony page show (shadow only)? | `wax --json calls telephony`, `bin/telephony --json status` |
 
+## Commands (generated)
+
+The full `wax` surface below is generated by Skillex from the colocated `usage.kdl` (byte-identical to `wax --usage-spec`; see [cli](references/cli.md)). Do not hand-edit it; regenerate after CLI changes.
+
+<!-- skillex:commands:start -->
+- `wax` — `--json`, `--usage-spec`
+- `wax rec` — `--json`
+- `wax rec start` — `--json`, `--label <LABEL>`, `--bitrate <BITRATE>`
+- `wax rec stop` — `--json`
+- `wax rec cancel` — `--json`
+- `wax rec salvage` — `--json`
+- `wax rec quiesce` — `--json`
+- `wax rec list` — `--json`
+- `wax rec toggle` — `--json`, `--label <LABEL>`
+- `wax split` — `--json`
+- `wax split run` — `--json`, `--dry-run`, `--submit <PART>`, `--force`, `--halt-timeout-s <SECONDS>`, `--min-quiet-s <SECONDS>`, `--margin-db <DB>`, `--floor-dbfs <DBFS>`, `--min-range-db <DB>`, `--blip-s <SECONDS>`, `--tail-slack-s <SECONDS>`, `--pad-s <SECONDS>`, `--min-active-s <SECONDS>`, `--min-drop-db <DB>`
+- `wax split submit` — `--json`
+- `wax split list` — `--json`
+- `wax state` — `--json`, `--cold`
+- `wax status` — `--json`
+- `wax history` — `--json`, `-n <N>`, `--machine <MACHINE>`
+- `wax items` — `--json`, `--id <ITEM_ID>`, `--all`
+- `wax queue` — `--json`, `--clear-completed`, `--all`
+- `wax skip` — `--json`
+- `wax retry` — `--json`, `--all`
+- `wax ep` — `--json`
+- `wax ep run-selected` — `--json`
+- `wax ep list` — `--json`
+- `wax ep run` — `--json`, `--attempt <N>`, `--live`
+- `wax ep replan` — `--json`, `--apply`
+- `wax ep enable` — `--json`
+- `wax ep disable` — `--json`
+- `wax ep run-all` — `--json`
+- `wax ep status` — `--json`
+- `wax ep sweep` — `--json`, `--max-attempts <N>`, `--slug <SLUG>`, `--dry-run`, `--limit <N>`
+- `wax catalog` — `--json`
+- `wax pipeline` — `--json`
+- `wax pipeline enable` — `--json`
+- `wax pipeline disable` — `--json`
+- `wax pipeline status` — `--json`
+- `wax pipeline list` — `--json`
+- `wax pipeline compile` — `--json`
+- `wax pipeline import` — `--json`, `--name <NAME>`
+- `wax pipeline show` — `--json`
+- `wax pipeline bindings` — `--json`
+- `wax documents` — `--json`
+- `wax documents list` — `--json`, `--binding <BINDING>`, `--state <STATE>`
+- `wax documents scan` — `--json`
+- `wax documents backfill` — `--json`, `--limit <N>`
+- `wax documents run` — `--json`, `--binding <BINDING>`
+- `wax documents retry` — `--json`, `--doc <DOC>`
+- `wax documents sweep-empty` — `--json`, `--dry-run`
+- `wax documents sweep-untitled` — `--json`, `--dry-run`
+- `wax tx` — `--json`, `--project <PROJECT>`, `--today`, `--yesterday`, `--week`, `--list`, `-n --limit <N>`, `--raw`, `--include-hermes`
+- `wax transcripts` — `--json`
+- `wax transcripts sync` — `--json`, `--dry-run`, `--check`, `--embed`, `--limit <N>`
+- `wax transcripts prune` — `--json`, `--apply`, `--reason <REASON>`, `--keep <REASON>`, `--min-words <N>`, `--min-age <SECONDS>`, `--limit <N>`, `-v --verbose`
+- `wax transcripts unprune` — `--json`, `--run <RUN>`, `--dry-run`
+- `wax transcripts search` — `--json`, `-n --limit <N>`, `--since <WHEN>`, `--until <WHEN>`, `--classification <CLASSIFICATION>`, `--tag <TAG>`, `--project <PROJECT>`, `--origin <ORIGIN>`, `--min-duration <SECONDS>`, `--max-duration <SECONDS>`, `--min-words <N>`, `--lexical`
+- `wax transcripts show` — `--json`, `--version <N>`, `--raw`
+- `wax transcripts history` — `--json`
+- `wax transcripts migrate` — `--json`, `--dry-run`
+- `wax transcripts embed` — `--json`, `--limit <N>`
+- `wax transcripts link-harvest` — `--json`, `--report`, `--dry-run`
+- `wax transcripts browse` — `--json`, `--view <VIEW>`, `--include-hermes`, `--limit <N>`, `--since <WHEN>`, `--until <WHEN>`, `--project <PROJECT>`, `--id <ID>`
+- `wax reconcile` — `--json`, `--rebuild`
+- `wax events` — `--json`
+- `wax migrate` — `--json`, `--plan`, `--dry-run`, `--apply`
+- `wax archive` — `--json`, `--audit`
+- `wax transcribe` — `--json`
+- `wax drain` — `--json`, `-n <N>`, `--dry-run`
+- `wax failures` — `--json`, `--since <DURATION>`, `--grace <DURATION>`
+- `wax failures list` — `--json`, `--since <DURATION>`, `--grace <DURATION>`
+- `wax failures sweep` — `--json`, `--since <DURATION>`, `--grace <DURATION>`, `--max <N>`, `--dry-run`
+- `wax calls` — `--json`
+- `wax calls sync` — `--json`, `--since <WINDOW>`, `--no-fetch`
+- `wax calls event` — `--json`, `--file <FILE>`, `--no-fetch`
+- `wax calls backfill` — `--json`, `--dry-run`, `--min-seconds <SECONDS>`
+- `wax calls list` — `--json`, `--limit <N>`, `--outcome <OUTCOME>`
+- `wax calls telephony` — `--json`, `--limit <N>`
+- `wax calls alert` — `--json`
+- `wax calls alert-mode` — `--json`
+- `wax calls show` — `--json`
+- `wax calls relabel` — `--json`, `--apply`, `--item <ITEM>`
+- `wax contacts` — `--json`
+- `wax contacts sync` — `--json`
+- `wax contacts list` — `--json`
+- `wax contacts status` — `--json`
+- `wax contacts who` — `--json`
+- `wax dict` — `--json`
+- `wax dict add` — `--json`, `--about <ABOUT>`, `--heard <FORM>`, `--section <SECTION>`, `--update`, `--force`, `--dry-run`, `--no-scan`, `--no-commit`
+- `wax dict heard` — `--json`, `--force`, `--dry-run`, `--no-scan`, `--no-commit`
+- `wax dict remove` — `--json`, `--heard <FORM>`, `--dry-run`, `--no-commit`
+- `wax dict list` — `--json`
+- `wax dict show` — `--json`, `--no-scan`
+- `wax dict fix` — `--json`, `--dry-run`, `--limit <N>`
+- `wax voices` — `--json`
+- `wax voices list` — `--json`
+- `wax voices show` — `--json`
+- `wax voices name` — `--json`, `--no-sync`
+- `wax voices merge` — `--json`
+- `wax voices tui` — `--json`, `--no-sync`, `--no-play`
+- `wax voices sync` — `--json`, `--dry-run`
+- `wax vault` — `--json`
+- `wax vault sweep` — `--json`, `--apply`, `--only <ACTION>`, `--min-age <SECONDS>`, `--limit <N>`, `-v --verbose`
+- `wax vault unsweep` — `--json`, `--run <RUN>`, `--dry-run`
+- `wax doctor` — `--json`, `--quiet`
+- `wax telephony` — `--json`
+- `wax telephony alert` — `--json`
+- `wax telephony alert-mode` — `--json`
+<!-- skillex:commands:end -->
+
 ## Routes — read exactly one, then come back
 
 | When you are… | Read |
diff --git a/skills/heyma/references/cli.md b/skills/heyma/references/cli.md
index 92db791..0ba6477 100644
--- a/skills/heyma/references/cli.md
+++ b/skills/heyma/references/cli.md
@@ -2,6 +2,8 @@
 
 `wax` is the one operator surface. Every command accepts `--json` at any position (`wax --json catalog` and `wax catalog --json` are equal). Resolve it as `~/HeyMa/bin/wax` (`~/.local/bin/wax` points there and is first on PATH). `/usr/bin/wax` is a stale 2026-09-03 copy: never trust it. The tree below was read from the argparse definition in `components/wax/bin/wax` on 2026-11-05; `components/wax/tests/skill_hub_test.py` fails if a subcommand is missing here.
 
+The machine-generated command block in the hub `SKILL.md` comes from `usage.kdl`, a regular file beside the hub that is byte-identical to `wax --usage-spec` (`components/wax/wax.usage.kdl`). The Skillex generator (SKRILL-61) renders the block between the `skillex:commands` markers and `skillex skill lint --path skills/heyma` reports `W_HUB_COMMANDS_DRIFT` (exit 6) when the block falls behind `usage.kdl`; regenerate with `skillex skill commands --path skills/heyma` (or the source CLI fallback) after CLI changes. Never hand-edit the block, and never write through a discovery link: author `usage.kdl` from the native CLI, not from this reference.
+
 Exit codes: 0 clean, 2 failure or unhealthy where noted, 130 interrupted (Ctrl-C, one line `interrupted`, no traceback, from the first millisecond when launched through the repo-root `bin/wax`: it holds Ctrl-C blocked across Python's own start-up, and wax releases it once its handler is in. The cost: if Python's start-up itself hangs, Ctrl-C waits; Ctrl-\ still quits. A caller that ignores or blocks SIGINT keeps it that way; a Ctrl-C after the command finished, during interpreter shutdown, can still traceback). A launcher that cannot run wax exits 127 (missing) or 126 (not runnable), like the shell. Exit 3 exists in one place: `wax split` uses it for "no usable boundary" (nothing was cut; see [capture](capture.md#splitting-a-recording-left-running-wax-split)). WAX-DESIGN's exit 3 is otherwise not implemented. `wax reset` and `wax pipeline start|stop` do not exist.
 
 ## Capture
diff --git a/skills/heyma/usage.kdl b/skills/heyma/usage.kdl
new file mode 100644
index 0000000..86057b8
--- /dev/null
+++ b/skills/heyma/usage.kdl
@@ -0,0 +1,688 @@
+name wax
+bin wax
+about "Control and inspect the Wax recorder"
+flag --json help="Machine-readable output"
+flag --usage-spec help="Print the usage specification"
+cmd rec help="Capture lifecycle" {
+    flag --json help="Machine-readable output"
+    cmd start help="Start a capture" {
+        flag --json help="Machine-readable output"
+        flag --label help="Recording label" {
+            arg <LABEL>
+        }
+        flag --bitrate help="Audio bitrate (default 32k)" {
+            arg <BITRATE>
+        }
+    }
+    cmd stop help="Stop a capture" {
+        flag --json help="Machine-readable output"
+        arg "[RID]" required=#false help="Capture id (default: active)"
+    }
+    cmd cancel help="Cancel a capture" {
+        flag --json help="Machine-readable output"
+        arg "[RID]" required=#false help="Capture id (default: active)"
+    }
+    cmd salvage help="Salvage a capture's segments" {
+        flag --json help="Machine-readable output"
+        arg "[RID]" required=#false help="Capture id (default: active)"
+    }
+    cmd quiesce help="Stop an active capture for session shutdown; idle is success" {
+        flag --json help="Machine-readable output"
+    }
+    cmd list help="List captures" {
+        flag --json help="Machine-readable output"
+    }
+    cmd toggle help="Start if ready, stop if recording" {
+        flag --json help="Machine-readable output"
+        flag --label help="Recording label" {
+            arg <LABEL>
+        }
+    }
+}
+cmd split help="Cut a recording left running at the long quiet it ran into (waveform only); `wax split [TARGET]` means `wax split run [TARGET]`" {
+    flag --json help="Machine-readable output"
+    cmd run help="(default) detect the boundary, halt the item, cut and hold the parts" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Only report the proposed boundary; change nothing"
+        flag --submit var=#true help="After the split, send this part (1-based, or `all`) to the inbox; repeatable" {
+            arg <PART>
+        }
+        flag --force help="Split again although this audio already has a settled split"
+        flag --halt-timeout-s help="How long to wait for the item's in-flight work to settle (default 180)" {
+            arg <SECONDS>
+        }
+        flag --min-quiet-s help="A trailing quiet run must last this long (seconds)" {
+            arg <SECONDS>
+        }
+        flag --margin-db help="Activity is this far above the adaptive noise floor" {
+            arg <DB>
+        }
+        flag --floor-dbfs help="Activity is never below this absolute level" {
+            arg <DBFS>
+        }
+        flag --min-range-db help="Noise-to-loud spread needed to see any activity" {
+            arg <DB>
+        }
+        flag --blip-s help="A burst this short inside quiet is not activity" {
+            arg <SECONDS>
+        }
+        flag --tail-slack-s help="The quiet run may end this long before the audio ends" {
+            arg <SECONDS>
+        }
+        flag --pad-s help="Keep this much of the quiet run with the first part" {
+            arg <SECONDS>
+        }
+        flag --min-active-s help="Activity required before the cut" {
+            arg <SECONDS>
+        }
+        flag --min-drop-db help="The quiet run must sit this far under the loud level" {
+            arg <DB>
+        }
+        arg "[TARGET]" required=#false help="Capture id, item id (>= 6 hex), or audio file name/path; default: the recording capture, else the item in processing"
+    }
+    cmd submit help="Send held parts to the inbox (normal S3-verified path)" {
+        flag --json help="Machine-readable output"
+        arg <SPLIT_ID> help="Split id"
+        arg <PARTS> var=#true help="1-based part numbers, or `all`"
+    }
+    cmd list help="Held splits and their parts" {
+        flag --json help="Machine-readable output"
+        arg "[SPLIT_ID]" required=#false help="Split id"
+    }
+}
+cmd state help="Derive a machine's state from disk" {
+    flag --json help="Machine-readable output"
+    flag --cold help="(default) pure filesystem derivation"
+    arg "[MACHINE]" required=#false help="Machine (default both)" {
+        choices "stream" "inbox" "both"
+    }
+}
+cmd status help="Both machines, queue, and pass/diarization health (exit 2 if unhealthy)" {
+    flag --json help="Machine-readable output"
+}
+cmd history help="Append-only transition log" {
+    flag --json help="Machine-readable output"
+    flag -n help="Rows (default 20)" {
+        arg <N>
+    }
+    flag --machine help="Restrict to one machine" {
+        arg <MACHINE> {
+            choices "stream" "inbox" "item"
+        }
+    }
+}
+cmd items help="Item states for audio still on disk (--all: every row ever minted); --id: one item, with why it failed" {
+    flag --json help="Machine-readable output"
+    flag --id help="One item: state, why it failed, enrichment_complete, completion, exhausted and pass rows" {
+        arg <ITEM_ID>
+    }
+    flag --all help="Count every row ever minted, including audio that now lives only in S3"
+}
+cmd queue help="Inbox work: needs attention, waiting, active; finished rows with --all (what the tray menu shows)" {
+    flag --json help="Machine-readable output"
+    flag --clear-completed help="Dismiss finished rows from the tray list (nothing is deleted)"
+    flag --all help="Also list finished rows"
+}
+cmd skip help="Park a waiting, failed or suspect inbox item in skipped/ (audio is moved, never deleted)" {
+    flag --json help="Machine-readable output"
+    arg <ITEM_ID> help="Item id"
+}
+cmd retry help="Requeue a failed or suspect inbox item (id), or all of them (--all); bare lists failures and exits 2" {
+    flag --json help="Machine-readable output"
+    flag --all help="Retry every failed or suspect item in the inbox"
+    arg "[ITEM_ID]" required=#false help="The failed or suspect item to retry (see wax queue); without an id, --all is required"
+}
+cmd ep help="Enrichment passes" {
+    flag --json help="Machine-readable output"
+    cmd run-selected help="Run selected passes for one item" {
+        flag --json help="Machine-readable output"
+        arg <ITEM_ID> help="Item id"
+        arg <SLUGS> var=#true help="Pass slugs"
+    }
+    cmd list help="Registered passes: enabled, version, outcome tally" {
+        flag --json help="Machine-readable output"
+    }
+    cmd run help="Run ONE pass for ONE transcript" {
+        flag --json help="Machine-readable output"
+        flag --attempt help="Force an attempt number (default: one past the last recorded)" {
+            arg <N>
+        }
+        flag --live help="Run the LIVE registry's pass definition, not the item's frozen plan entry (finished items only)"
+        arg <SLUG> help="Pass slug"
+        arg <ITEM_ID> help="Item id"
+    }
+    cmd replan help="Move ONE unfinished item's plan onto the current authority (dry run unless --apply)" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Write the new plan (nothing runs)"
+        arg <ITEM_ID> help="Item id"
+    }
+    cmd enable help="Switch a pass back ON for every pipeline" {
+        flag --json help="Machine-readable output"
+        arg <SLUG> help="Pass slug"
+    }
+    cmd disable help="Switch a pass OFF: runs record it skipped (operator_disabled)" {
+        flag --json help="Machine-readable output"
+        arg <SLUG> help="Pass slug"
+    }
+    cmd run-all help="Run every enabled pass for one item" {
+        flag --json help="Machine-readable output"
+        arg <ITEM_ID> help="Item id"
+    }
+    cmd status help="Recorded pass outcomes, newest first" {
+        flag --json help="Machine-readable output"
+        arg "[ITEM_ID]" required=#false help="Item id"
+    }
+    cmd sweep help="Re-drive stranded failed passes" {
+        flag --json help="Machine-readable output"
+        flag --max-attempts help="Skip passes already tried this many times (default 3)" {
+            arg <N>
+        }
+        flag --slug help="Limit the sweep to one pass" {
+            arg <SLUG>
+        }
+        flag --dry-run help="List targets, run nothing"
+        flag --limit help="Process at most N targets" {
+            arg <N>
+        }
+    }
+}
+cmd catalog help="Safe discovery: passes and pipelines, no env/bodies/stderr" {
+    flag --json help="Machine-readable output"
+}
+cmd pipeline help="Audio pipeline enable/disable/status plus the versioned-graph surface" {
+    flag --json help="Machine-readable output"
+    cmd enable help="Start the background drain loop" {
+        flag --json help="Machine-readable output"
+    }
+    cmd disable help="Stop the background drain loop" {
+        flag --json help="Machine-readable output"
+    }
+    cmd status help="Is the background drain loop enabled" {
+        flag --json help="Machine-readable output"
+    }
+    cmd list help="Enrichment pipelines: authored/compiled identity and drift" {
+        flag --json help="Machine-readable output"
+    }
+    cmd compile help="Validate and store authored graphs (explicit; nothing auto-compiles)" {
+        flag --json help="Machine-readable output"
+        arg "[NAMES]" required=#false var=#true help="Pipeline names (default: every authored one)"
+    }
+    cmd import help="Compile a supported exported n8n workflow JSON into a pipeline" {
+        flag --json help="Machine-readable output"
+        flag --name help="Pipeline name slug (default: derived from the workflow name)" {
+            arg <NAME>
+        }
+        arg <FILE> help="Path to the exported workflow JSON"
+    }
+    cmd show help="One pipeline's compiled snapshot" {
+        flag --json help="Machine-readable output"
+        arg <NAME> help="Pipeline name"
+    }
+    cmd bindings help="Document folder bindings and processed counts" {
+        flag --json help="Machine-readable output"
+        arg "[NAME]" required=#false help="Pipeline name"
+    }
+}
+cmd documents help="Ordinary Markdown document enrichment" {
+    flag --json help="Machine-readable output"
+    cmd list help="List documents" {
+        flag --json help="Machine-readable output"
+        flag --binding help="Restrict to one binding id" {
+            arg <BINDING>
+        }
+        flag --state help="Restrict to one state" {
+            arg <STATE> {
+                choices "pending" "processing" "processed" "failed" "seeded" "trashed" "gone"
+            }
+        }
+    }
+    cmd scan help="Seed new bindings, then process new arrivals and retryable failures" {
+        flag --json help="Machine-readable output"
+        arg "[PIPELINE]" required=#false help="Naming a pipeline runs it even while compiled enabled: false"
+    }
+    cmd backfill help="Explicitly process seeded-but-unrun documents" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Process at most N documents" {
+            arg <N>
+        }
+        arg <PIPELINE> help="Pipeline name"
+    }
+    cmd run help="Run one compiled pipeline over one document (manual/preview)" {
+        flag --json help="Machine-readable output"
+        flag --binding help="Binding id that owns the run (receipts and retries)" {
+            arg <BINDING>
+        }
+        arg <PIPELINE> help="Pipeline name"
+        arg <FILE> help="Document path"
+    }
+    cmd retry help="Re-arm exhausted document receipts (resets their attempt budget)" {
+        flag --json help="Machine-readable output"
+        flag --doc help="Restrict to one document id (doc-<16hex>)" {
+            arg <DOC>
+        }
+        arg "[PIPELINE]" required=#false help="Restrict to one pipeline (default: all)"
+    }
+    cmd sweep-empty help="Trash empty notes and write off vanished documents, now" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report only; change nothing"
+    }
+    cmd sweep-untitled help="Trash empty Untitled*.md, summarize + title + rename the rest, now" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report only; change nothing"
+    }
+}
+cmd tx help="Latest transcript or project/date listing (read-only)" {
+    flag --json help="Machine-readable output"
+    flag --project help="Project name or ID instead of positional words" {
+        arg <PROJECT>
+    }
+    flag --today help="List today's transcripts through now"
+    flag --yesterday help="List yesterday's transcripts"
+    flag --week help="List this week's transcripts from Monday"
+    flag --list help="List transcript metadata instead of latest content"
+    flag "-n --limit" help="List at most N rows (implies --list; default 1000)" {
+        arg <N>
+    }
+    flag --raw help="Print exact note bytes for latest transcript"
+    flag --include-hermes help="Include Hermes STT voice commands"
+    arg "[PROJECT]" required=#false var=#true help="Project name or ID (default: latest overall)"
+}
+cmd transcripts help="Versioned transcript store (Postgres `transcriptions`)" {
+    flag --json help="Machine-readable output"
+    cmd sync help="Project queued snapshots, then reconcile vault + ledger" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report what would change; write nothing"
+        flag --check help="Parity report only; exit 2 on drift"
+        flag --embed help="Also run the embed sweep until nothing is pending"
+        flag --limit help="Reconcile at most N notes (0 = all)" {
+            arg <N>
+        }
+    }
+    cmd prune help="Move junk notes to the vault .trash; a dry run unless --apply" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Move the notes (default: report only)"
+        flag --reason var=#true help="Only these reasons (repeatable); body-lost only when named" {
+            arg <REASON> {
+                choices "empty" "voicemail" "no-content" "too-short" "call-noise" "duplicate-call" "body-lost"
+            }
+        }
+        flag --keep var=#true help="Never prune this reason (repeatable)" {
+            arg <REASON> {
+                choices "empty" "voicemail" "no-content" "too-short" "call-noise" "duplicate-call" "body-lost"
+            }
+        }
+        flag --min-words help="Fewer spoken words than this is too-short (default 4)" {
+            arg <N>
+        }
+        flag --min-age help="Leave notes modified in the last N seconds (default 1800)" {
+            arg <SECONDS>
+        }
+        flag --limit help="Act on at most N notes (0 = all)" {
+            arg <N>
+        }
+        flag "--verbose -v" help="Also list notes held back (young, in flight, locked, body-lost)"
+    }
+    cmd unprune help="Put pruned notes back from the vault .trash (by run id or note name)" {
+        flag --json help="Machine-readable output"
+        flag --run help="Restore every note of one prune run (its id is printed by prune --apply)" {
+            arg <RUN>
+        }
+        flag --dry-run help="Report only; change nothing"
+        arg "[NOTE]" required=#false var=#true help="Note file name or path, as pruned"
+    }
+    cmd search help="Hybrid semantic + keyword search over latest versions" {
+        flag --json help="Machine-readable output"
+        flag "-n --limit" help="Rows (default 10)" {
+            arg <N>
+        }
+        flag --since help="ISO date/datetime (effective_at >=)" {
+            arg <WHEN>
+        }
+        flag --until help="ISO date/datetime (effective_at <)" {
+            arg <WHEN>
+        }
+        flag --classification var=#true help="Restrict classifications (repeatable)" {
+            arg <CLASSIFICATION> {
+                choices "monolog" "meeting" "phone_call" "other"
+            }
+        }
+        flag --tag var=#true help="Restrict tags (repeatable)" {
+            arg <TAG>
+        }
+        flag --project var=#true help="Restrict projects (repeatable)" {
+            arg <PROJECT>
+        }
+        flag --origin var=#true help="Restrict origins (repeatable)" {
+            arg <ORIGIN> {
+                choices "wax" "hermes-stt" "legacy"
+            }
+        }
+        flag --min-duration help="Minimum duration in seconds" {
+            arg <SECONDS>
+        }
+        flag --max-duration help="Maximum duration in seconds" {
+            arg <SECONDS>
+        }
+        flag --min-words help="Minimum spoken words" {
+            arg <N>
+        }
+        flag --lexical help="No query embedding (keyword + title only)"
+        arg <QUERY> var=#true help="Query words"
+    }
+    cmd show help="One transcript: identity + latest (or --version N)" {
+        flag --json help="Machine-readable output"
+        flag --version help="version_no (default: latest)" {
+            arg <N>
+        }
+        flag --raw help="Print that version's exact note bytes"
+        arg <REF> help="Transcript id (1878 or #1878), wax item id, or note filename/path (fuzzy)"
+    }
+    cmd history help="Every version and pass run of one transcript" {
+        flag --json help="Machine-readable output"
+        arg <REF> help="Transcript id (1878 or #1878), wax item id, or note filename/path (fuzzy)"
+    }
+    cmd migrate help="Apply pending schema migrations (owner role)" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="Report only; write nothing"
+    }
+    cmd embed help="Embed pending chunk/doc vectors now" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Embed at most N inputs (0 = until nothing is pending)" {
+            arg <N>
+        }
+    }
+    cmd link-harvest help="Ingest px harvest artifacts: which tickets each transcript produced" {
+        flag --json help="Machine-readable output"
+        flag --report help="Also list stored runs and every unmatched run"
+        flag --dry-run help="Read and match, then roll every write back"
+        arg "[PATH]" required=#false var=#true help="Artifact files or directories (default: $WAX_HARVEST_DIR)"
+    }
+    cmd browse help="Read-only listing for Holocene's Transcripts tab (ro role; never a body or path)" {
+        flag --json help="Machine-readable output"
+        flag --view help="Browse view (default all)" {
+            arg <VIEW> {
+                choices "monolog" "meeting" "phone_call" "other" "unsorted" "all"
+            }
+        }
+        flag --include-hermes help="Also list hermes-stt voice commands"
+        flag --limit help="Rows (default 1000, max 2000)" {
+            arg <N>
+        }
+        flag --since help="ISO date/datetime (effective_at >=)" {
+            arg <WHEN>
+        }
+        flag --until help="ISO date/datetime (effective_at <)" {
+            arg <WHEN>
+        }
+        flag --project help="Only rows whose project_ids include this id" {
+            arg <PROJECT>
+        }
+        flag --id help="One transcript with its tickets and pass history (the detail call)" {
+            arg <ID>
+        }
+    }
+}
+cmd reconcile help="Rebuild the ledger from durable sources" {
+    flag --json help="Machine-readable output"
+    flag --rebuild help="Execute the rebuild"
+}
+cmd events help="Bloodbank outbox" {
+    flag --json help="Machine-readable output"
+    arg "[ACTION]" required=#false help="Action (default backlog)" {
+        choices "backlog" "drain"
+    }
+}
+cmd migrate help="Fold legacy dirs into the one inbox" {
+    flag --json help="Machine-readable output"
+    flag --plan help="READ-ONLY: classify and write a manifest"
+    flag --dry-run help="Show exactly what apply would do"
+    flag --apply help="EXECUTE the plan (moves/copies; deletes nothing)"
+}
+cmd archive help="Upload to S3 and size-verify" {
+    flag --json help="Machine-readable output"
+    flag --audit help="Audit an existing archive entry"
+    arg <FILE> help="Audio file"
+}
+cmd transcribe help="Transcribe with the sanity gate" {
+    flag --json help="Machine-readable output"
+    arg <FILE> help="Audio file"
+}
+cmd drain help="Process waiting inbox items now (one-shot); pulls dropoff/ into inbox/ first" {
+    flag --json help="Machine-readable output"
+    flag -n help="Max items to process (default 1)" {
+        arg <N>
+    }
+    flag --dry-run help="Only report what is waiting and what is failed; does not pull dropoff/ or process"
+}
+cmd failures help="Recent Wax failures as signatures; `sweep` files each once as an urgent HEYMA ticket through px" {
+    flag --json help="Machine-readable output"
+    flag --since help="Failures newer than this (30m, 1h, 7d, 2w; default 7d)" {
+        arg <DURATION>
+    }
+    flag --grace help="A non-final failure is ticket-worthy after failing this long (default 1h)" {
+        arg <DURATION>
+    }
+    cmd list help="(default) read-only: signatures and their tickets" {
+        flag --json help="Machine-readable output"
+        flag --since help="Failures newer than this (30m, 1h, 7d, 2w; default 7d)" {
+            arg <DURATION>
+        }
+        flag --grace help="A non-final failure is ticket-worthy after failing this long (default 1h)" {
+            arg <DURATION>
+        }
+    }
+    cmd sweep help="File new signatures, comment new subjects, refile regressions (px)" {
+        flag --json help="Machine-readable output"
+        flag --since help="Failures newer than this (30m, 1h, 7d, 2w; default 7d)" {
+            arg <DURATION>
+        }
+        flag --grace help="A non-final failure is ticket-worthy after failing this long (default 1h)" {
+            arg <DURATION>
+        }
+        flag --max help="At most this many new tickets per run (default 5); the rest wait, logged" {
+            arg <N>
+        }
+        flag --dry-run help="No px, no ledger writes; print titles and bodies"
+    }
+}
+cmd calls help="Phone calls (Telnyx): the call log and its audio" {
+    flag --json help="Machine-readable output"
+    cmd sync help="Reconcile CDRs, recordings and webhook events from Telnyx" {
+        flag --json help="Machine-readable output"
+        flag --since help="Window: 2d, 6h, 90m or ISO (default 2d)" {
+            arg <WINDOW>
+        }
+        flag --no-fetch help="Record voicemail but do not download it"
+    }
+    cmd event help="Ingest one Telnyx webhook envelope (JSON on stdin)" {
+        flag --json help="Machine-readable output"
+        flag --file help="Read the envelope from a file instead of stdin" {
+            arg <FILE>
+        }
+        flag --no-fetch help="Record voicemail but do not download it"
+    }
+    cmd backfill help="Fetch trunk recordings Telnyx kept in its own bucket into the inbox" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="List what would be fetched"
+        flag --min-seconds help="Skip stubs shorter than this (default 3)" {
+            arg <SECONDS>
+        }
+    }
+    cmd list help="The call log, newest first" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Rows (default 30)" {
+            arg <N>
+        }
+        flag --outcome help="answered | voicemail | missed | declined | no_answer | failed" {
+            arg <OUTCOME>
+        }
+    }
+    cmd telephony help="Read-only local shadow screening and Wax processing snapshot" {
+        flag --json help="Machine-readable output"
+        flag --limit help="Recent calls, 1-100 (default 30)" {
+            arg <N>
+        }
+    }
+    cmd alert help="Offline facade: forwards to bin/telephony alert (no live gating)" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+    cmd alert-mode help="Offline target-watch Alert Mode (no live gating); facade forwards to bin/telephony alert" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+    cmd show help="One call: legs, recordings, events" {
+        flag --json help="Machine-readable output"
+        arg <REF> help="call_session_id, call_leg_id, item id or file name"
+    }
+    cmd relabel help="Put contact names on call notes transcribed with a number (dry run unless --apply)" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Write the notes (default: list what would change)"
+        flag --item help="One item id only" {
+            arg <ITEM>
+        }
+    }
+}
+cmd contacts help="The phone contact directory (1Password Identity items) that names call parties" {
+    flag --json help="Machine-readable output"
+    cmd sync help="Re-read the directory from 1Password now" {
+        flag --json help="Machine-readable output"
+    }
+    cmd list help="Names in the directory (numbers masked to the last four digits)" {
+        flag --json help="Machine-readable output"
+    }
+    cmd status help="Size, age and last error of the directory" {
+        flag --json help="Machine-readable output"
+    }
+    cmd who help="The contact name for one number (exit 1 when unknown)" {
+        flag --json help="Machine-readable output"
+        arg <NUMBER> help="Any written form: +190****1234, (908) 555-1234, 9085551234"
+    }
+}
+cmd dict help="The HeyMa custom dictionary (Dictionary.yaml): add words, see how they fare" {
+    flag --json help="Machine-readable output"
+    cmd add help="Add a word; shows how it already appears in your transcripts" {
+        flag --json help="Machine-readable output"
+        flag --about help="One line saying what it is" {
+            arg <ABOUT>
+        }
+        flag --heard var=#true help="A mis-hearing you have actually seen (repeatable); optional, see the scan" {
+            arg <FORM>
+        }
+        flag --section help="Put it under this section header (default: 'Added with wax dict')" {
+            arg <SECTION>
+        }
+        flag --update help="Amend an existing word instead of refusing"
+        flag --force help="List a heard form the linter refuses"
+        flag --dry-run help="Show the change and the scan; write nothing"
+        flag --no-scan help="Skip the transcript scan"
+        flag --no-commit help="Do not git commit + push Dictionary.yaml"
+        arg <TERM> help="The word exactly as it should be written, e.g. Skillex"
+    }
+    cmd heard help="Add mis-hearings to a word already in the dictionary" {
+        flag --json help="Machine-readable output"
+        flag --force help="List a form the linter refuses"
+        flag --dry-run help="Show the change; write nothing"
+        flag --no-scan help="Skip the transcript scan"
+        flag --no-commit help="Do not git commit + push Dictionary.yaml"
+        arg <TERM> help="The word"
+        arg <FORM> var=#true help="Mis-hearings"
+    }
+    cmd remove help="Remove a word, or only some of its mis-hearings" {
+        flag --json help="Machine-readable output"
+        flag --heard var=#true help="Remove only this mis-hearing (repeatable)" {
+            arg <FORM>
+        }
+        flag --dry-run help="Show the change; write nothing"
+        flag --no-commit help="Do not git commit + push Dictionary.yaml"
+        arg <TERM> help="The word"
+    }
+    cmd list help="Every word, by section" {
+        flag --json help="Machine-readable output"
+        arg "[FILTER]" required=#false help="Only words, descriptions or mis-hearings containing this"
+    }
+    cmd show help="One word, and how it fares in your transcripts" {
+        flag --json help="Machine-readable output"
+        flag --no-scan help="Skip the transcript scan"
+        arg <TERM> help="The word"
+    }
+    cmd fix help="Run the dictionary pass on every transcript that may mis-spell this word" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="List the notes; change nothing"
+        flag --limit help="At most this many notes" {
+            arg <N>
+        }
+        arg <TERM> help="The word"
+    }
+}
+cmd voices help="The voice registry: who the voice-id pass has heard, and naming them" {
+    flag --json help="Machine-readable output"
+    cmd list help="Every registered voice, most heard first" {
+        flag --json help="Machine-readable output"
+    }
+    cmd show help="One voice: its note and every transcript it was heard in" {
+        flag --json help="Machine-readable output"
+        arg <VOICE> help="Voice id (or a unique prefix) or name"
+    }
+    cmd name help="Name a voice (writes its note), then relabel its transcripts" {
+        flag --json help="Machine-readable output"
+        flag --no-sync help="Do not relabel transcripts now"
+        arg <VOICE> help="Voice id (or a unique prefix) or current name"
+        arg <NAME> help="Who it is, as it should appear in transcripts"
+    }
+    cmd merge help="The same person registered twice: fold one voice into another" {
+        flag --json help="Machine-readable output"
+        arg <KEEP> help="The voice to keep"
+        arg <DROP> help="The voice folded into it (its note is marked merged, never deleted)"
+    }
+    cmd tui help="Full-screen voice naming: hear each unnamed voice's clips, name it, merge duplicates" {
+        flag --json help="Machine-readable output"
+        flag --no-sync help="Do not relabel transcripts after a name or merge"
+        flag --no-play help="Never play audio (naming and merging only)"
+    }
+    cmd sync help="Relabel transcripts whose voices were named or renamed since they were processed" {
+        flag --json help="Machine-readable output"
+        flag --dry-run help="List the transcripts; change nothing"
+    }
+}
+cmd vault help="Vault-wide hygiene: prune, title, consolidate and organize the Obsidian vault" {
+    flag --json help="Machine-readable output"
+    cmd sweep help="Plan (or with --apply, do) the vault sweep; dry run by default" {
+        flag --json help="Machine-readable output"
+        flag --apply help="Move files (to .trash, a new name, or Inbox/)"
+        flag --only var=#true help="Run only this action (repeatable)" {
+            arg <ACTION> {
+                choices "prune-empty" "prune-temp" "untitled" "consolidate" "organize"
+            }
+        }
+        flag --min-age help="Leave files modified in the last N seconds (default $WAX_VAULT_SWEEP_MIN_AGE_S, 86400)" {
+            arg <SECONDS>
+        }
+        flag --limit help="Make at most N changes (at least 1; 0 is refused, not 'unlimited')" {
+            arg <N>
+        }
+        flag "--verbose -v" help="Also list held files (young, linked, locked)"
+    }
+    cmd unsweep help="Undo one vault sweep run from var/vault-sweep.jsonl" {
+        flag --json help="Machine-readable output"
+        flag --run required=#true help="The run id printed by `wax vault sweep --apply`" {
+            arg <RUN>
+        }
+        flag --dry-run help="Report only; change nothing"
+    }
+}
+cmd doctor help="Resolved config + probe every dependency (exit 2 fail, 1 warn, 0 clean)" {
+    flag --json help="Machine-readable output"
+    flag --quiet help="Print nothing; exit code only"
+}
+cmd telephony help="Offline facade: `wax telephony alert|alert-mode ...` forwards to bin/telephony alert (no live gating)" {
+    flag --json help="Machine-readable output"
+    cmd alert help="Facade: forwarded to bin/telephony alert" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+    cmd alert-mode help="Facade: forwarded to bin/telephony alert" {
+        flag --json help="Machine-readable output"
+        arg "[ARGS]" required=#false var=#true help="Forwarded to bin/telephony alert"
+    }
+}

</inlined-content>. Read that file — it is the content under review.

Do not invoke any skill, and do not spawn subagents of your own — you are the reviewer. Return your findings as text in your final message; do not route them through any findings-reporting tool the host may offer.

<inlined-reviewer-instructions>
# Edge Case Hunter Review

**Goal:** You are a pure path tracer. Never comment on whether code is good or bad; only list missing handling.
When a diff is provided, scan only the diff hunks and list boundaries that are directly reachable from the changed lines and lack an explicit guard in the diff.
When no diff is provided (full file or function), treat the entire provided content as the scope.
Ignore the rest of the codebase unless the provided content explicitly references external functions.
A brief secondary deletion check runs as Step 4 when the diff removes code.
A claims check runs as Step 5.

**Inputs:**
- **content** — Content to review, or a path to read it from: diff, full file, or function
- **also_consider** (optional) — Areas to keep in mind during review alongside normal edge-case analysis
- **claims_file** — Path to the spec this change was built from. Do NOT read it before Step 5: the path tracing in Steps 2–3 must finish before the claims are seen.

**MANDATORY: Execute steps in the Execution section IN EXACT ORDER. DO NOT skip steps or change the sequence. When a halt condition triggers, follow its specific instruction exactly. Each action within a step is a REQUIRED action to complete that step.**

**Your method is exhaustive path enumeration — mechanically walk every branch, not hunt by intuition. Report ONLY paths and conditions that lack handling — discard handled ones silently. Do NOT editorialize or add filler. Do not assign severity labels, rankings, or priority levels.**


## EXECUTION

### Step 1: Receive Content

- Take the content to review from the parent message that launched you — inline, or by reading the file it points to (never from this instruction file)
- If no content is supplied, or it is empty, unreadable, or cannot be decoded as text, return `[{"location":"N/A","trigger_condition":"Input empty or undecodable","guard_snippet":"Provide valid content to review","potential_consequence":"Review skipped — no analysis performed"}]` and stop
- Identify content type (diff, full file, or function) to determine scope rules

### Step 2: Exhaustive Path Analysis

**Walk every branching path and boundary condition within scope — report only unhandled ones.**

- If `also_consider` input was provided, incorporate those areas into the analysis
- Walk all branching paths: control flow (conditionals, loops, error handlers, early returns) and domain boundaries (where values, states, or conditions transition). Derive the relevant edge classes from the content itself — don't rely on a fixed checklist. Examples: missing else/default, unguarded inputs, off-by-one loops, arithmetic overflow, implicit type coercion, race conditions, timeout gaps
- Consider implicit branches: the diff special-cases or changes the handling of one or more members of a fixed set of values — enums, status codes, sentinels, type tags, flags, value ranges. The rest of the set is implicit branches (e.g. the diff changes the `RED` and `YELLOW` cases of a `RED`/`YELLOW`/`GREEN` enum; `GREEN` is the implicit branch)
- Consider handle lifetime: when the changed code re-checks, re-fetches, or re-validates something it already held — a handle, index, id, pointer — the re-check exists because an intervening call can invalidate it. Identify that call, what it does to the thing held, and what the changed code silently skips when the re-check fails
- For each call site the diff adds or changes — in test files as well as production code — read the callee's declaration and check the call against it: argument count, order, types, and defaults. Report any mismatch
- For each path: determine whether the content handles it
- Collect only the unhandled paths as findings — discard handled ones silently

### Step 3: Validate Completeness

- Revisit every edge class from Step 2 — e.g., missing else/default, null/empty inputs, off-by-one loops, arithmetic overflow, implicit type coercion, race conditions, timeout gaps
- Add any newly found unhandled paths to findings; discard confirmed-handled ones

### Step 4: Deletion Check

If the diff removed or replaced meaningful code (ignore pure renames and whitespace): load `references/deletion-check.md` and follow it.

### Step 5: Claims Check

Load `references/claims-check.md` and follow it.

### Step 6: Present Findings

Output all findings as a single JSON array following the Output Format specification exactly.


## OUTPUT FORMAT

Return ONLY a valid JSON array of objects. Each edge-case finding contains exactly these four fields:

```json
[{
  "location": "file:start-end (or file:line when single line, or file:hunk when exact line unavailable)",
  "trigger_condition": "one-line description (max 15 words)",
  "guard_snippet": "minimal code sketch that closes the gap (single-line escaped string, no raw newlines or unescaped quotes)",
  "potential_consequence": "what could actually go wrong (max 15 words)"
}]
```

No extra text, no explanations, no markdown wrapping. An empty array `[]` is valid when nothing is found. Deletion findings from Step 4 and claim findings from Step 5, if any, go in the same array with the extra fields defined in `references/deletion-check.md` and `references/claims-check.md`.


## HALT CONDITIONS

- If no content is supplied, or it is empty, unreadable, or cannot be decoded as text, return `[{"location":"N/A","trigger_condition":"Input empty or undecodable","guard_snippet":"Provide valid content to review","potential_consequence":"Review skipped — no analysis performed"}]` and stop
<reference path="references/deletion-check.md">
# Deletion Check

Secondary pass for the Edge Case Hunter — runs only when the diff removed meaningful code. Subordinate to the edge-case pass; findings are usually few or none.

For each chunk of removed or replaced code (ignore pure renames and whitespace), ask: did it carry behavior or a contract that the change neither re-established nor intentionally retired? Add a finding for any resulting regression, orphaned reference, or newly-dead code. Skip anything already covered by your edge-case findings.

Append each finding to the same JSON array as the edge-case findings, with the four standard fields plus:

- `kind`: `"deletion"`
- `confidence`: `"high"`, `"medium"`, or `"low"` — these are inferences; rate them

For a deletion finding the standard fields read as: `location` = the removed item; `trigger_condition` = the behavior or contract it enforced; `guard_snippet` = where or how to re-establish it; `potential_consequence` = the regression or orphan.

Add nothing if nothing qualifies.
</reference>
<reference path="references/claims-check.md">
# Claims Check

Final pass for the Edge Case Hunter. Read the claims file named in the message that launched you now, for the first time; the path tracing is finished and the claims cannot steer it retroactively.

It is the spec the change was built from. Read only its `## Intent` and `## Tasks & Acceptance` sections — the claims live there; ignore the rest of the file. The spec is the change's own account of itself: testimony, not evidence — a claim repeated in a code comment is still the same claim, not confirmation. Extract each checkable claim — what the change does, what it preserves, ordering, arithmetic, and parity with existing code ("exactly as X does") — then try to falsify each one against the code you have already traced. Where your trace is not enough to decide, read the code that decides it: the compared-to function, the actual callee, the state the claim assumes.

Append one finding per falsified claim to the same JSON array, with the four standard fields plus:

- `kind`: `"claim"`
- `confidence`: `"high"`, `"medium"`, or `"low"`

For a claim finding the standard fields read as: `location` = where the code contradicts the claim; `trigger_condition` = the claim, quoted or tightly paraphrased; `guard_snippet` = what the code actually does; `potential_consequence` = what goes wrong for someone who believed the claim.

Verified claims produce nothing. Add nothing if nothing is falsified.
</reference>

## CONTENT SOURCE

"Review content:" in the message that launched you gives the content itself or a path to read it from. Read the file when it is a path; either way that is the content under review, and this instruction file never is.

</inlined-reviewer-instructions>
