# HEYMA-44 — generated Wax hub commands (candidate evidence)

Candidate branch `heyma-44-generated-commands`, worktree
`/home/delorenj/HeyMa/.worktrees/heyma-44-generated-commands`, base commit
`e49e9dfa4f4fa9aaba1386e72ba3d43bc6067d8d` (main HEAD at dispatch).
Scratch logs: `$TMPDIR/heyma44/` (usage-lint.log, commands-dryrun-after.log,
skill-lint.log, pytest.log, skill-markers.sha256, outside-before.txt).

This is implementation evidence only. Independent spec and quality reviews of
the exact candidate commit are arranged by the parent; no reviewer approval is
claimed here.

## What changed (owned paths)

- `components/wax/wax.usage.kdl` — reconciled with the real argparse tree
  (`components/wax/bin/wax:3112-3532`) and the pre-argparse facade dispatch
  (`components/wax/bin/wax:3102-3108`). 105 command paths total: 101 argparse
  paths + 4 facade-only paths (`telephony`, `telephony alert`,
  `telephony alert-mode`, `calls alert`; `calls alert-mode` is argparse-registered).
  Fixes from the intake audit: dictionary verbs moved from `contacts` to
  `dict`; added `contacts who`, `ep enable/disable`, and
  `calls telephony/alert-mode/show/relabel`; every registered flag declared,
  including per-command `--json` (accepted at any position) and the pre-parse
  root `--usage-spec`.
- `skills/heyma/usage.kdl` — NEW regular file (not a symlink), byte copy of
  `python3 components/wax/bin/wax --usage-spec` output. sha256 of both files:
  `85f297081d0b0c5a4f68b27b224aee4ce0f7fb24b4ec3c64791a7deb4b901426`.
- `skills/heyma/SKILL.md` — one scoped `## Commands (generated)` section with
  exactly one ordered `skillex:commands:start/end` pair; the block between
  them is generator output (105 rows). Outside-marker bytes are provably
  unchanged (see Byte preservation).
- `skills/heyma/references/cli.md` — one added paragraph naming `usage.kdl`,
  the generator, `W_HUB_COMMANDS_DRIFT` and the no-link/no-hand-edit rule;
  all prior prose retained.
- `components/wax/tests/skill_hub_test.py` — new `HubUsageSpecTest`:
  parser+facade↔native-spec command/flag parity (facade forms derived from the
  dispatch tuples in `bin/wax` source, not hardcoded), native `--usage-spec`
  output↔hub spec byte identity, regular-file assertion, single ordered marker
  pair. Tool detection: `usage` on PATH, else `mise exec -- usage`; skip if
  neither exists.
- `components/wax/tests/hub_commands_generator_test.py` — NEW isolated
  SKRILL-61 generator contract tests on tmp_path fixture copies of the real
  hub: deterministic generation + outside-byte preservation; command mutation
  → `W_HUB_COMMANDS_DRIFT` exit 6, regen clears; flag mutation → same; drift +
  independent error (`E_HUB_REFERENCE_MISSING`) → exit 3 with both findings,
  regen clears only the drift; missing spec → `I_HUB_COMMANDS_SPEC_MISSING`
  skip, bytes unchanged; invalid spec → `E_HUB_COMMANDS_SPEC_INVALID` exit 3,
  bytes unchanged; none/duplicate/reversed markers → `E_HUB_COMMANDS_MARKERS`
  exit 3, bytes unchanged; symlinked hub path → refusal exit 3.
- `_bmad-output/implementation-artifacts/spec-heyma-44-generated-commands.md` —
  bmad-build plan spec (status in-progress; review is parent-arranged).
- `_bmad-output/specs/spec-heyma-44-generated-commands/{SPEC.md,cli-authority-and-acceptance.md,.memlog.md}` —
  the three intake planning files, preserved byte-exact (verified with `cmp`).

## Checks actually run (all on the worktree)

- `mise exec -- usage lint -W components/wax/wax.usage.kdl` → "No issues
  found.", exit 0 (usage 7.4.0). No warnings: args ordered required-before-
  optional, variadic last.
- argparse↔KDL parity probe (same logic as `HubUsageSpecTest`): "PROBLEMS:
  none"; 101 argparse paths + 4 facade-only = 105 KDL paths; flags identical
  per path; root adds `--usage-spec`.
- `python3 components/wax/bin/wax --usage-spec | cmp - skills/heyma/usage.kdl`
  → byte-identical.
- Generator (installed `skillex` lacks `skill commands`; source fallback
  `node /home/delorenj/code/skillex/dist/cli.js`, skillex 0.5.1, node via
  PATH):
  - dry run → `changed:true`, exit 0, SKILL.md untouched;
  - generation → `changed:true`, exit 0, block written;
  - second generation → `changed:false`, exit 0 (deterministic);
  - post-generation dry run → `changed:false`;
  - `skill lint --path skills/heyma --json` → exit 0, zero findings (228
    lines, 31 files, 283 links; no `W_HUB_COMMANDS_DRIFT`).
- Byte preservation: pre-generation SKILL.md sha256
  `49ea4ba024ab5c9b293b4ecace6b25912e0a349fb57b7f4eeccb22fba5a440a1`
  (after marker insertion) equals the hash of outside-marker bytes after
  generation (start marker + "\n" + end marker reconstruction). Proven again
  by `test_generation_deterministic_and_outside_bytes_preserved` on fixtures.
- `env -u PYTHONPATH /usr/bin/python3 -m pytest tests/skill_hub_test.py
  tests/hub_commands_generator_test.py -q` in `components/wax` → **21 passed**
  (exit 0). Note: `/usr/bin/python3` is the runtime (apt packages); the
  hermes-session `python3` and its `PYTHONPATH` contaminate imports
  (numpy 3.14 venv), so PYTHONPATH is unset explicitly.

## Checks NOT run (honest exclusions)

- Full `components/wax` pytest suite: NOT run and NOT claimed. SKRILL-62 owns
  separate alias baseline failures; only the two hub test files above were
  executed.
- `tests/transcriptions_pg_test.py` (real Postgres): NOT run (live-service
  boundary).
- No audio record/playback/transcribe/model/device/voice execution, no DB or
  pipeline mutation, no installs/restarts/deploys, no registry/catalog/
  discovery/activation changes. The only native CLI invocation was
  `wax --usage-spec` (prints a static file; no runtime side effects).
- `skillex skill commands heyma` (registry name resolution) was NOT used:
  name resolution points at the main checkout, so the worktree was driven
  with `--path` as directed.
- Foreign repos (`/home/delorenj/code/skillex`) were read-only; nothing there
  was built or edited.

## Standalone `transcribe` — explicit prerequisite/skip (CAP-3)

The registry-declared `transcribe` CLI (33god-platform
`components/transcribe.yaml`, owner repo HeyMa) is the root `bin/transcribe`
wrapper plus `scripts/transcribe.py` — NOT `wax transcribe`. No tracked native
usage spec exists for it (verified: no `*.usage.kdl` outside
`components/wax/wax.usage.kdl`). Per HEYMA-44 AC this is an explicit
prerequisite/skip: no second block, no handwritten fallback, no hidden
exclusion. Follow-up: HeyMa owner (via HeyMa PM) authors a separate native
usage-spec contract for wrapper + Python arguments; Grolf tracks the
inventory row under 33GOD-142.

## Known risks / notes for reviewers

- `components/wax/wax.usage.kdl` is the authored source; `wax --usage-spec`
  prints it verbatim. If the argparse surface changes without the KDL, both
  `HubUsageSpecTest` and `W_HUB_COMMANDS_DRIFT` fire — that is the intended
  guard, since the native output alone cannot detect static-spec drift.
- Facade parity derives expected forms by regexing the dispatch tuples in
  `bin/wax`; if the dispatch is restructured, `facade_command_paths()` fails
  loudly ("update this test") rather than passing silently.
- Main shared checkout remains dirty with others' work
  (`components/wax/bin/wax`, `bin/telephony`, etc.); this candidate uses only
  committed versions and does not touch, stage or stash those paths.
