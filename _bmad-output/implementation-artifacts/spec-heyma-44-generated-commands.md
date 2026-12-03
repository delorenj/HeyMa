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
- `components/wax/tests/hub_usage_authority.py` — registration-only grammar adapters: full argparse action shapes, provisioned usage probing, actual facade dispatch and read-only downstream registration/normalization AST (no foreign imports)
- `components/wax/tests/skill_hub_test.py` — extend with native parser/facade ↔ KDL parity and native-output ↔ hub-spec byte identity
- `components/wax/tests/hub_commands_generator_test.py` — NEW: isolated-fixture SKRILL-61 generator contract tests (drift exit 6, refusal exit 3, skip, byte preservation), node CLI via `$SKILLEX_CLI_JS` (default `Path.home()/code/skillex/dist/cli.js`)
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

Repair round for rejected candidate `bd201f798cdb81d49806c9849a2ede921cf547fa`.
All three independent reports were read in full from the active profile scratch
root (`heyma44-{spec,quality,blind}-review.md`), including referenced probe
scripts/results. Each finding below is recorded separately before grouping.
All confirmed adoption defects are direct `patch` corrections to the already
explicit full-Wax/byte-safety intent; no frozen intent was changed. Fresh
independent exact-candidate reviews are still required; status stays `in-review`.

| Finding | Verdict / route | Evidence and repair |
|---|---|---|
| Spec gap 1: delegated parser unobserved | high / patch | Old regex-only guard missed downstream flags/actions. Read actual wrapper/source, extract registration and normalization AST without imports, compare all four facade trees. |
| Spec gap 2: alias/argument semantics discarded | high / patch | Old canonical-only equality admitted value-less label, missing file, removed short alias. Compare all option groups, arity, required/repeatable flags, ordered positional cardinality/choices; 17 valid-KDL counterexamples must fail the actual assertion. |
| Spec gap 3: byte assertions tautological | high / patch | Old tests read post-call bytes twice. Snapshot full bytes before dry-run/refusal; fixture-only partial-write faults now fail the production assertions. |
| Spec gap 4: refusal branches absent | medium / patch | Add spec/SKILL.md/ancestor symlinks and nonregular-spec directory with protected backing-byte checks. EACCES itself remains untested: no permission changes authorized. |
| Spec other 1: incomplete facade KDL | high / patch | Replace opaque ARGS with real required targets/state-dir, projection-cache, identity-config, json, status/enable/disable/tone/alias add/remove/preview for every facade spelling; regenerated from native output. |
| Spec other 2: documents state choices narrower | medium / patch | Native registration accepts an unconstrained string; remove KDL validation choices, retain examples in help. |
| Quality Q1: facade scope incomplete | high / patch | Same confirmed root cause as spec gap 1/other 1; full delegated grammar now compared. |
| Quality Q2: aliases discarded | high / patch | Full short/long action spelling groups compared; unsupported -Z and missing -n/-v negative controls added. |
| Quality Q3: source drift erased by fixture | high / patch | Separate real-hub lint plus changed:false dry-run never regenerates/empties the source; stale source-copy countercheck now fails. |
| Quality Q4: dry-run/refusal no-write vacuous | high / patch | Full pre-call source/backing byte snapshots plus real-CLI-then-corruption negative controls. |
| Quality hygiene: huge runtime prompts/whitespace | low / patch | Preserve exact three owned prompt files in scratch, delete them from candidate; retain compact report pointers here. Base diff-check passes. |
| Blind 1: alias renames undetected | high / patch | Full spelling groups and missing/invented short+long controls. |
| Blind 2: positional arity/choices omitted | high / patch | Ordered cardinality/choices compared; split optional target and required variadic parts verified against real captured parser; choice mutation rejected. |
| Blind 3: facade grammar unguarded | high / patch | Actual downstream registration/normalization projected across source-derived dispatch aliases, no fallback grammar. |
| Blind 4: dry-run byte tautology | high / patch | Pre-call complete bytes asserted unchanged; injected partial write caught. |
| Blind 5: refusal bytes not observed | high / patch | Pre-call hub/spec/backing snapshots compared after actual exit 3; injected refusal write caught. |
| Blind 6: mise present is not usage available | medium / patch | Probe provisioned usage --version on PATH then mise with auto-install disabled; skip only absent tools, malformed real output still fails. |
| Blind 7: unreadable spec fixture absent | medium / patch | Directory/nonregular spec refuses exit 3 without chmod; not a claim of EACCES branch coverage. |
| Blind 8: only hub-directory symlink tested | medium / patch | Add spec-file, SKILL.md and ancestor-directory fixtures, assert unchanged backing/source bytes. |
| Blind 9: committed hub no executable drift gate | high / patch | Real source read-only lint/dry-run and untouched stale-copy negative control. |
| Blind 10: generated rows omit operands | medium / patch | Supported renderer is a command/flag index, not invocation grammar; scoped preamble explicitly hands off required operands to cli.md/usage.kdl and notes facade flag inheritance, covered by test. |
| External target-watch import failure | medium / defer (pre-existing) | Reviewer help probes failed importing IDENTITY_REF before parsing; this repair does not re-execute foreign CLI/imports. Static authority hash retained; owner follow-up, not a HEYMA-44 runtime fix. |

Grouping after individual verdicts: delegated authority/KDL; full grammar parity;
source freshness; byte safety; refusal fixtures; tools; renderer handoff; prompt
hygiene. The external dependency is the sole pre-existing defer. No approval or
landing verdict is asserted. Checks and limitations are in the evidence README.

### R1/R2 follow-up on candidate `79457546af79828ebb6d0627f909beb8adb81a18`

Read the independent quality re-review `heyma44-quality-review-final.md` and its
exclusive/optional-value probes/results in active-profile scratch. Previous
findings were resolved; specification approval of that predecessor does not
approve these new changes. Parent will arrange fresh exact-candidate reviews.

| Finding | Verdict / route | Evidence and repair |
|---|---|---|
| R1: native mutually exclusive tx selectors flattened away | high / patch | Native registration groups only today/yesterday/week; list is separate and remains combinable. Supported KDL conflicts encode all three pairs. Parity derives unordered action pairs from native groups and real usage JSON; all six ordered combinations reject, four list controls accept, three missing and one invented relationship fail actual parity. Required/positional group forms fail closed rather than silently flattening. |
| R2: executable flag value_optional omitted | high / patch | Real usage explain confirms flag-level policy, not nested display requiredness, controls missing values. Compare effective value cardinality. Valid optional-value mutations on rec start AND toggle pass usage lint but now fail actual parity; captured native rejects the missing label with exit 2 while mutated usage accepts it. No capture handler runs. |

No public CLI behavior changed, no new fallback or generator authored. Native
KDL was copied from safe native stdout to hub KDL; real delivered generator
runs remain byte-identical because its command/flag index does not render these
constraints. Native/spec parity, not hub drift lint, enforces this semantic
metadata. Latest narrow checks and compact receipts are linked in the evidence
README; full probe output stays in scratch. BMAD remains `in-review`.

## Verification

**Commands:**
- `mise exec -- usage lint -W components/wax/wax.usage.kdl` -- expected: exit 0
- `python3 components/wax/bin/wax --usage-spec | cmp - skills/heyma/usage.kdl` -- expected: identical
- `node /home/delorenj/code/skillex/dist/cli.js skill commands --path skills/heyma --dry-run --json` -- expected: `changed:false`
- `node /home/delorenj/code/skillex/dist/cli.js skill lint --path skills/heyma --json` -- expected: no `W_HUB_COMMANDS_DRIFT`
- `cd components/wax && python3 -m pytest tests/skill_hub_test.py tests/hub_commands_generator_test.py -q` -- expected: pass
