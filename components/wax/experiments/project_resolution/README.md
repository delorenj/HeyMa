# Project-resolution LangGraph experiment (shadow only)

This experiment runs alongside Wax's live `project-extraction` pass without replacing it. It tests whether LangGraph's parallel fan-out, its pause for human review and its checkpointed resume improve how project assignments get reviewed. The spec is [`docs/LANGGRAPH-PROJECT-RESOLUTION-EXPERIMENT.md`](../../docs/LANGGRAPH-PROJECT-RESOLUTION-EXPERIMENT.md).

**It is read-only.** It writes nothing to frontmatter, the pjangler registry or Bloodbank. The checkpoint database lives in runtime state (`$XDG_STATE_HOME/wax/project-resolution.sqlite`, or `$WAX_PR_DB`), never in the repo.

## Run it

```bash
cd components/wax/experiments/project_resolution
uv sync
uv run pytest -q                                   # 8 guards (drift, fan-out, pause/resume across processes)
uv run python eval.py                              # baseline vs graph on the labelled fixtures

uv run python cli.py start t05-weak-alias          # pauses; prints the review payload and thread id; process exits
uv run python cli.py show   <thread-id>
uv run python cli.py resume <thread-id> --reject pebble-ledger     # new process picks up the checkpoint
uv run python cli.py resume <thread-id> --accept quillmark
uv run python cli.py resume <thread-id> --abstain
```

## What's here

| file | role |
|---|---|
| `graph.py` | `load` → `Send` one `score_window` per window → keyed reducer fan-in → `aggregate` (accept / review / reject) → `review` (`interrupt()`) → `propose`. Existing `project-ids` short-circuit straight to `propose`. |
| `baseline.py` | The live pass's decision rule (best window per project, a 0.6 or 0.75 threshold, cap of 8), using the same scorer, so any difference comes from routing alone. |
| `scorer.py` | `StubScorer`: deterministic and offline. It matches names and aliases fuzzily, and treats a *weak* alias (a project alias that is also a common word, like OFAC's "weak a.k.a.") as suspect. **It is not Jev**, so the numbers say nothing about Jev's quality. |
| `config.py` | Constants mirrored from the live pass (a test fails if they drift), plus windowing that reuses `wax.provider.windows`. |
| `fixtures.json` | 9 synthetic labelled cases: clean, ASR-mangled, multi-project, no-match, weak-alias collision, near-miss, long-document fan-out, existing ids preserved, and a weak alias inside a real mention. |
| `eval.py` | Compares three systems: baseline, `graph+abstain` (nobody answers the review) and `graph+oracle` (the review answers per the labels). |

## First result (stub scorer, 9 synthetic cases; illustrative only)

```
baseline       P=0.80 R=1.00 FA=2 miss=0 abstain=0 reviewed=0
graph+abstain  P=1.00 R=0.88 FA=0 miss=1 abstain=3 reviewed=3
graph+oracle   P=1.00 R=1.00 FA=0 miss=0 abstain=0 reviewed=3
```

The baseline accepts the weak-alias collision ("a smooth pebble") and the near miss ("lantern fishing"). The graph routes both, plus the ASR-mangled "quil mark", to review. The precision gain belongs to the **reviewer**, not to LangGraph: with nobody answering, the graph trades one miss for zero false assignments. What LangGraph contributes is the plumbing. A case pauses, the process exits, and a different process resumes it with a human verdict and keeps the evidence spans.

## Gotcha found while building (LangGraph 1.3.4)

`Command(resume={})` is falsy and does **not** resume: the node interrupts again. A falsy verdict hung the eval loop. The fix is to always resume with a non-empty value (`{"abstain": True}`); `test_empty_resume_value_does_not_progress` pins the behaviour.

## Next steps (not done)

1. A `JevScorer` adapter that calls `wax.jev.decide` read-only, using the key through `WAX_JEV_API_KEY` or its `op://` ref, never written to a file.
2. Label 10–20 of your own transcripts by hand against the registry (spans plus explicit "none"). Freeze the labels before scoring. Existing `project-ids` are hints, not ground truth.
3. Tune `AUTO_ACCEPT_P` and `REVIEW_FLOOR_P` on a development split, report on a held-out split, and track review rate as the cost.
4. Kill criteria are in the spec. If real cases rarely land in the review band, keep the hand-rolled pass.
