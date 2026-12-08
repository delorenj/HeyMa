# HEYMA-18 independent scoped review — 6f5ba87

## Verdict

**Independent code-review approval for ordinary landing.** No blocking code/spec findings in the scoped repair; I did not implement it. The PM retains the AC decision. No push, merge, board or service operation was performed. The prior submit-warning P2 is resolved on the exercised run-level and direct-submit paths.

## Independent proof

Executed five synthetic actual-CLI cases in heavy bwrap: `review-final-independent-6f-fixed.log`, **5 passed in 33.62s**. Unknown-stop status was injected at the wait-return seam; real capture finalization, splitting and submit handoff ran against isolated synthetic data.

- Both `wax --json split RID ... --submit 1` and `wax --json split submit RID 1`, with failures inside `_submit_locked` before handoff and immediately after the actual inbox rename, exited 2 with the split ID, manifest path, `encoder_stop=unknown`, `complete_original=false`, raw-evidence path, `handoff may already have occurred`, inspect instructions, and `do not blindly resubmit`. Before handoff inbox had zero copies; after it had one, with a durable held-state intent. All 24 previously closed raw segment bytes, recording sentinel, stop and finalization sentinels, held original, and manifest provenance survived.
- After the two actual handoffs, the probe first checked the manifest's dev/inode against the hold anchor and inbox file; only then did it invoke direct reconciliation. Each retry succeeded with exactly one inbox copy. It did not blindly resubmit an uninspected ambiguous state.
- In the run-level case, injected unreadable manifest reads within error formatting still preserved warning/path provenance via the in-memory report. For a direct-submit case where its manifest itself cannot be read, no in-memory capture report exists: error still supplies the intended manifest path and handoff warning, but cannot recover unavailable capture details. This is an honest nonblocking limitation, not proof of a particular inaccessible file's contents.

Command, with `D=/home/delorenj/HeyMa/agents/hermes/pm/runtime/reviews/HEYMA-18-20261208`:

```
bash "$D/run-final-review.sh" independent-6f-fixed /home/delorenj/.hermes/profiles/heyma-pm/cache/scratch/h18review-6f-independent/probe.py
```

The first independent attempt, `review-final-independent-6f.log`, had **3 passed, 2 failed** because my probe incorrectly expected an `anchor` field in the intent. The implementation uses `.submit-<index>.anchor` and records dev/inode instead. Corrected the scratch probe to check that actual contract; all five cases were rerun and passed. This was a test-authoring error, not a candidate fix.

## Inherited evidence and limitations

- Read full incremental diff and `implementation-repair-d.md`. The implementer's exact-candidate invalidated owner/live/submit/split/fence/hub suite log `review-final-repair-d-focused.log` reports **93 passed, 35 skipped**; independently verified the retained log, not rerun. Prior independent full-chain review and tests cover unchanged capture/settlement paths. Earlier nine-case actual-CLI matrix passed on dd29bc4, including analysis/cut/manifest errors and no-boundary behavior.
- Prior full Wax run was **1663 passed, 75 skipped, 1 failed**: GUI stage-7 failure reproduced on base. It is reasonably outside this incremental audio/recovery scope, but full suite is not green. No fresh full suite or production microphone, worker/service, provider, S3, or vault test.
- Ambiguous submit remains fail-closed for manual investigation when inode/ledger evidence cannot prove reconciliation. Real-world acoustic boundary accuracy remains limited as documented. An explicitly requested submit can process parts from a disclosed unproven original.
- `repair-d-commit.log` and `.exit` show the candidate commit with exit 0 and no-upstream advisory; handback says global hooks enabled. This is a reviewed receipt, not an independent replay or proof of pre-push; normal landing guards remain applicable.

## Identity and safety

HEAD `6f5ba87deccf31ca65f2632ff611e6ec454030d6`, parent `dd29bc4798b50c59b279de8899d21f65bb2f47aa`, original base `427b64b892639331232dcd1a8027f0ed55aa302f`. Parent-to-HEAD binary diff SHA-256 `c0fe74ba608e01ccbb1ba92546475927d265889d80cb32ab1a11f2cd4f4a5819`; original-base-to-HEAD `e2957a30dde5b8b4ac61f5cf59b8a011d57fa21545b82eae8b530fb4159d8df8`. Final worktree clean; `git diff --check` exit 0.

The launcher uses scratch-backed private HOME and `/tmp`, private `/run`, network and PID namespaces, pinned Wax roots, and read-only host. Outer shell initialization before isolation reported an Alacritty theme update and ignored `.env.inject.*` paths; no intentional application-source modifications were made. Evidence logs and this review are retained in the requested review directory; probe is in profile scratch.
