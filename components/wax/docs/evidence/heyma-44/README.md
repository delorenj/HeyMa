# HEYMA-44 — repaired generated Wax command candidate

**Awaiting fresh independent specification and quality review; not landed or
pushed.** BMAD remains `in-review`. No reviewer approval is claimed.

- Worktree: `/home/delorenj/HeyMa/.worktrees/heyma-44-generated-commands`
- Branch: `heyma-44-generated-commands`
- Base: `e49e9dfa4f4fa9aaba1386e72ba3d43bc6067d8d`
- Rejected/repaired predecessors: `bd201f798cdb81d49806c9849a2ede921cf547fa`,
  `79457546af79828ebb6d0627f909beb8adb81a18`
- The final candidate's full ID and clean-tree readback are recorded after
  committing in active-profile scratch `heyma44-repair/candidate-readback-r2.json`.
  A commit cannot embed its own content-derived ID. Use the exact ID in that
  readback/parent handoff for re-review, not a predecessor.
- Scratch root: `/home/delorenj/.hermes/profiles/heyma-pm/cache/scratch/`

## Latest R1/R2 repair — executed results

Quality re-review `heyma44-quality-review-final.md` resolved the earlier findings
but identified two more gaps on `79457546af79828ebb6d0627f909beb8adb81a18`.
Both were repaired without runtime/source-owner changes outside this candidate.
Predecessor specification approval is not approval of these new changes.

- **R1:** native `tx` groups `--today`/`--yesterday`/`--week`, **not `--list`**.
  Supported usage `conflicts` encode all three pairs; parity derives unordered
  complete-action pairs from actual argparse groups and usage JSON. Native and
  usage reject all six pair orderings; list alone/with each selector accepts.
  Removing any pair or inventing a list exclusion fails the actual parity test.
- **R2:** effective flag arity uses executable `flag.value_optional`, not nested
  `arg.required` display metadata. Valid optional-value mutations on both
  `rec start --label` and `rec toggle --label` lint successfully and usage
  accepts missing values, while native registration exits 2; parity rejects
  both mutations. No recording handler or foreign runtime is executed.
- Native output copied to regular hub KDL; **137 paths still match**, now also
  exclusions and executable optional-value policy. New required exclusive-group
  or positional-group forms fail closed pending explicit support.
- Real source CLI dry-run, actual generation, and identical second generation:
  **exit 0, changed:false, skipped:false** each; full hub/spec and outside bytes
  unchanged. Real hub lint: **exit 0, zero findings**, 260 lines/31 files/283 links.
  These grammar properties are not rendered in the command index, so they do
  **not** cause hub-render drift alone; the native/spec parity guard owns them.
- Narrow gate: **65 passed in 79.08s, exit 0, zero skips** (49 prior plus 16
  focused cases), using the same two modules/system Python/isolation below,
  `--basetemp="$TMPDIR/heyma44-repair/pytest-r2-pre-evidence" -q`.
  Raw output: [r2-pytest.txt](r2-pytest.txt). Base and predecessor diff-checks:
  exit 0. Usage lint: exit 0, same 0 errors/0 warnings/48 informational findings.
- Compact current receipt: [r2-validation.json](r2-validation.json); actual
  generator envelopes, parser errors and all focused mutations are retained in
  scratch `heyma44-repair/r2-receipts/results.json`, with runnable
  `heyma44-repair/receipts-r2.py`. Earlier receipts below remain historical.

Fresh exact-candidate specification and quality reviews remain required before
landing. No Plane actions, push, landing, permission changes or broader gates.

## Scope and authority

Wax applies because it owns a native CLI/parser and `--usage-spec`, not merely
a catalog link-source declaration. Canonical authoring is `skills/heyma/`, never
`.agents/skills/heyma` or an activation link. One ordered marker pair; one
regular colocated `usage.kdl`; no standalone-transcribe block.

The native KDL now has **137 command paths**, equal to Wax registration plus
actual delegated Alert Mode registration projected through all four source-derived
spellings: `calls alert`, `calls alert-mode`, `telephony alert`, `telephony
alert-mode`. Each has required `--targets`/`--state-dir`, optional
`--projection-cache`/`--identity-config`/`--json`, and inherited flags for
`status`, `enable`, `disable`, `tone`, `alias add/remove`, and `preview`.
Opaque `[ARGS]` is gone. `documents list --state` is an unconstrained string,
as native registration specifies; example states remain help text.

`tests/hub_usage_authority.py` captures Wax before parsing, never handlers. It
resolves the delegated module from actual worktree `bin/telephony` AST and
extracts only downstream registration before `parse_args` and entrypoint argv
normalization. It does **not** import/run foreign state, registry, policy,
credentials, audio or business logic. No hardcoded expected grammar replaces
that authority. Missing downstream source explicitly skips, never fabricates a
pass; this run had **zero skips**. New registration call/import shapes fail
closed. External source is not pinned by HeyMa: recheck it during every review.

Parity compares complete short/long option groups, executable value cardinality
(including flag-level optional values), requiredness, repetition, ordered
positional cardinality, declared choices and mutually exclusive flag pairs.
Display metavars/names are not equality constraints. Split optional TARGET,
required variadic PARTS, repeated submit and native default-to-run dispatch are
independently exercised on parser registration only. Runtime behavior and
`components/wax/bin/wax` / `bin/telephony` remain unchanged from the base.

The supported renderer emits a **command/flag index**, not full invocation
syntax. The scoped preamble says it omits positional operands, links the CLI
reference/`usage.kdl`, and explains inherited facade flags. Original router and
reference prose is retained. Router-only budget excludes generated rows; the
whole hub remains within Skillex's 500-line budget.

## Previous repair checks (historical predecessor receipts)

The following commands/results describe `79457546af79828ebb6d0627f909beb8adb81a18`,
not the latest R1/R2 gate above. From this worktree, except pytest from
`components/wax`:

```text
MISE_AUTO_INSTALL=0 mise exec -- usage lint -W components/wax/wax.usage.kdl
# exit 0; 0 errors, 0 warnings, 48 informational missing-help findings
/usr/bin/python3 -B components/wax/bin/wax --usage-spec > skills/heyma/usage.kdl
cmp components/wax/wax.usage.kdl skills/heyma/usage.kdl
# identical regular files

MISE_AUTO_INSTALL=0 node /home/delorenj/code/skillex/dist/cli.js skill commands \
  --path <absolute-worktree>/skills/heyma --dry-run --json
# before repair generation: exit 0, changed:true, skipped:false
# actual generation: exit 0, changed:true
# identical second generation: exit 0, changed:false; full bytes compared
# final source dry-run: exit 0, changed:false, skipped:false
MISE_AUTO_INSTALL=0 node /home/delorenj/code/skillex/dist/cli.js skill lint \
  --path <absolute-worktree>/skills/heyma --json
# exit 0, zero findings; 260 lines, 31 files, 283 links

env -u PYTHONPATH PYTHONDONTWRITEBYTECODE=1 MISE_AUTO_INSTALL=0 \
  /usr/bin/python3 -m pytest -p no:cacheprovider \
  --basetemp="$TMPDIR/heyma44-repair/pytest-candidate" \
  tests/skill_hub_test.py tests/hub_commands_generator_test.py -v
# 49 passed in 64.64s; exit 0; no skips

git diff --check e49e9dfa4f4fa9aaba1386e72ba3d43bc6067d8d
# exit 0
```

Installed Skillex lacks `skill commands`; the delivered source CLI was used
read-only, not built/installed/edited. Tests use `$SKILLEX_CLI_JS` or portable
`Path.home()/code/skillex/dist/cli.js`. They probe provisioned `usage --version`
via PATH then mise with auto-install disabled. Versions: usage 7.4.0, Node
v26.5.0, system Python 3.13.7. Agent Python/PYTHONPATH mixes incompatible numpy
packages, so the explicit system interpreter is used.

Initial repair gate: 48 passed / 1 failed because the new freshness assertion
expected envelope `path` to be a directory; the real CLI reports `SKILL.md`.
Corrected to the observed contract, then reran complete narrow gates. No runtime
failure was discarded. Final raw output: [repair-pytest.txt](repair-pytest.txt).

### Negative controls and safety

- **17 valid-KDL mutations** pass real `usage lint -W` and JSON parsing, then
  fail the actual parity assertion: missing/invented short/long aliases, label
  value omission, missing file, split optional/variadic operands, repeated and
  required flags, choices, missing inherited flags, invented facade options
  and missing delegated verbs. Each test requires that failure.
- Captured parser accepts `-n`/`--limit`, rejects unsupported `-Z` and missing
  label value/file/parts/run flag with exit 2, and verifies default split
  rewriting. Extracted downstream parser verifies every action under all four
  facade spellings, global flags before/after actions and negative operands.
- **Checked-in hub is checked as-is**, never regenerated/emptied for freshness.
  A stale source-copy row fails that same production test with command drift.
- Full pre-call hub/spec byte snapshots protect dry-run. Actual generation
  checks exact outside bytes and second-generation full identity. Refusals
  compare pre-call hub/spec/backing bytes. Real CLI followed by deliberate
  fixture-only partial writes now fails the production assertions: `dry run
  must not write` / `refusal changed source bytes`. These are injected faults,
  not claims of delivered Skillex corruption.
- Isolated command and flag changes independently yield **exit 6 /
  W_HUB_COMMANDS_DRIFT**, then regeneration clears each. Independent broken
  link retains **exit 3 / E_HUB_REFERENCE_MISSING** before/after regeneration;
  both findings coexist before regeneration.
- Missing spec: exit 0 / `I_HUB_COMMANDS_SPEC_MISSING`, skip, bytes unchanged.
  Invalid spec: exit 3 / `E_HUB_COMMANDS_SPEC_INVALID`. Absent/duplicate/reversed
  markers: exit 3 / `E_HUB_COMMANDS_MARKERS`. Spec/SKILL.md/hub/ancestor symlinks
  refuse exit 3 with protected source/backing bytes unchanged.
- A spec **directory** refuses exit 3 / `E_HUB_COMMANDS_SPEC_INVALID`, preserving
  hub/sentinel bytes. This proves non-file refusal, **not EACCES**. Actual chmod
  or permission-denied probing was neither authorized nor run.

Actual argv/envelopes, hashes and fault messages:
[repair-receipts.json](repair-receipts.json). Native lint output:
[repair-usage-lint.txt](repair-usage-lint.txt). Receipt runner and original
independent probe scripts/results remain in profile scratch.

## Bytes and identities

| Readback | SHA-256 |
|---|---|
| Native KDL = native stdout = hub KDL (current R1/R2) | `61f01846456e9785eaae8bf7397fae5023ca59e4d5fb7fac98ca80bac1c451e1` |
| Base router = current router minus only scoped insertion | `25dfa7d08a97604958252e6af8d109390e151d631b3faee11d71571a799d01e5` |
| Outside-marker bytes before/first/final generation | `8482746831a6a1672e7e79ec9fe2113e3a7c871b941519798d44860154c1c54d` |
| Downstream alert_cli.py (read-only) | `e595203bab416ecf1b5bf251bac2cdc9c19167c4a5682506f67a81245963fa7f` |
| Delivered Skillex dist/cli.js | `03712a4471198faf460ada24c30fa32f9bbcb98aaeec172a5b80536b5173a83a` |

Removing exactly the generated Commands section reconstructs the original hub
byte-for-byte. Three intake planning files compare identical to intake-owned
originals. Exactly one ordered marker pair; no discovery links authored.

**Guard distinction:** parser changes alone fail parser/native parity, **not**
`W_HUB_COMMANDS_DRIFT`. Lint compares only hub/spec rendering: changes to rendered
commands/flags without regeneration cause drift; constraints such as conflicts
and value_optional are not rendered and must be caught by parity. Two identical
authored KDL files alone never prove parser authority.

## Review repairs, ownership and limits

All three predecessor reviews requested changes. Individual verdicts/repairs
are in the implementation spec Review Triage Log. Fresh approvals remain
pending. Three huge owned reviewer-prompt files were preserved in scratch
`heyma44-repair/review-prompts/` and deleted from the candidate (also recoverable
from predecessor history), removing 7,394 duplicated generated lines and the
whitespace failures. No foreign files deleted.

Owned paths: native KDL; hub KDL/SKILL.md/CLI reference; two test modules/new
registration helper; evidence directory; child implementation spec, three
unchanged intake planning files and bounded deferred-work entry. Commits use
explicit owned paths only. Shared dirty status and dirty Wax/telephony hashes
compared unchanged; no stash/reset/rebase/branch switch/foreign source writes.

- **Fresh exact-candidate independent spec AND quality review required before
  landing.** Parent owns ticket handback and landing coordination. No Plane
  writes, push, landing, deployment, restart, install or publication here.
- Reviewers' safe help probes found pre-existing external target-watch
  `ImportError: cannot import name IDENTITY_REF from target_watch.targets`.
  This round only reads static authority, never re-runs foreign CLI/imports.
  End-to-end facade execution is **not** proven. Owner follow-up is recorded
  in the bounded deferred-work entry, not repaired here.
- Full Python suite/SKRILL-62 baseline gate **not run or claimed**. No live
  Postgres/services/DB/pipeline, audio/device/voice/record/playback,
  transcription/model, credential/permission or scheduler operations.
- **Standalone transcribe: explicit prerequisite/skip.** Root `bin/transcribe`
  plus `scripts/transcribe.py` lacks a native usage spec and is not `wax
  transcribe`. No fallback/spec/second block authored. HeyMa owner follow-up
  must define wrapper+Python native contract; return unresolved row to Grolf
  for **33GOD-142** inventory. It does not block the Wax candidate.
