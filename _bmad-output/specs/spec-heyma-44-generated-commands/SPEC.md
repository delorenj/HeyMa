---
id: SPEC-heyma-44-generated-commands
companions:
  - cli-authority-and-acceptance.md
sources:
  - https://plane.delo.sh/33god/browse/HEYMA-44/
  - https://plane.delo.sh/33god/browse/33GOD-108/
---

# Generated Wax hub commands — HEYMA-44

## Why

Use the delivered Skillex generator for every Wax CLI command and flag in the one owner-source HeyMa hub. Agents need a command block that agrees with the native CLI rather than a second handwritten surface. This is the HeyMa-owned child of 33GOD-108 Story 7.7, not a new generator or a live pipeline change.

## Capabilities

- **CAP-1**
  - **intent:** Agents can discover the actual Wax command and flag surface from its native spec and hub.
  - **success:** A valid colocated spec agrees with actual parser/facade authority, one ordered marker pair holds the generated surface, two generations are identical, bytes outside the block are unchanged, and real hub lint reports no command drift.
- **CAP-2**
  - **intent:** Maintainers can detect stale documentation and refuse unsafe generation without corrupting a hub.
  - **success:** Command and flag mutations produce `W_HUB_COMMANDS_DRIFT` with exit 6; regeneration clears that drift while independent errors retain exit 3. Missing specs skip explicitly; invalid specs, unsafe markers and symlink paths refuse without changing source bytes.
- **CAP-3**
  - **intent:** The parent owner can account for both referred CLI surfaces without hiding an unsupported one.
  - **success:** Wax adoption is evidenced separately from the registry-declared `transcribe` CLI. The latter's missing native spec is returned as an explicit HeyMa-owned prerequisite/skip, not confused with `wax transcribe`, replaced with a handwritten block or silently excluded.

## Constraints

- Use canonical `skills/heyma/`, its existing link-mode ownership, valid regular-file `usage.kdl`, and exactly one `skillex:commands:start/end` pair. No second hub or write through a discovery link.
- Reconcile native Wax KDL with actual argparse and early facade dispatch before deriving the hub spec. Native-output equality alone is insufficient because `wax --usage-spec` currently prints a static file. Require independent command-and-flag parity coverage.
- Follow the delivered SKRILL-61 contract and the source CLI fallback in the companion. Skillex owns the generator and catalog; coordinate catalog/inventory gaps with Grolf, never edit foreign ownership.
- Preserve all audio/device/voice holds and unrelated work. No record, playback, transcription/model execution, live data or pipeline mutation, registry/discovery/activation/scheduler/permission changes, deployment or restart.
- Only Krebs dispatches implementation. The worker supplies narrow isolated checks and independent exact-candidate specification and quality review before ordinary source landing. Delivery authority is already confirmed; PM judges acceptance, not merges.
- Report the separate SKRILL-62 baseline Python failure honestly. No full Python gate is claimed.

## Non-goals

- Creating the missing standalone `transcribe` native spec in this adoption slice, changing its behavior, or synthesizing a replacement command block.
- Rebuilding the BMAD loop, repairing hooks or loadouts, rewriting the full sprint, changing Skillex's reusable generator, or closing parent 33GOD-108.

## Success signal

A reviewed source candidate demonstrates Wax parser/spec/hub agreement and safe deterministic generation on the real hub, while Grolf receives evidence and the explicit standalone `transcribe` prerequisite. Intake does not claim implementation or runtime delivery.
