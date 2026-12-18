# Project-resolution LangGraph experiment (shadow only)

This experiment runs alongside Wax's live `project-extraction` pass without replacing it. It tests whether LangGraph's parallel fan-out, its pause for human review and its checkpointed resume improve how project assignments get reviewed. The spec is [`docs/LANGGRAPH-PROJECT-RESOLUTION-EXPERIMENT.md`](../../docs/LANGGRAPH-PROJECT-RESOLUTION-EXPERIMENT.md).

**It is read-only.** It writes nothing to frontmatter, the pjangler registry or Bloodbank. The checkpoint database lives in runtime state (`$XDG_STATE_HOME/wax/project-resolution.sqlite`, or `$WAX_PR_DB`), never in the repo.

## Run it

```bash
cd components/wax/experiments/project_resolution
uv sync
uv run pytest -q                                   # 14 guards (drift, fan-out, pause/resume, Jev adapter on a fake transport)
uv run python eval.py                              # baseline vs graph on the labelled fixtures

uv run python cli.py start t05-weak-alias          # pauses; prints the review payload and thread id; process exits
uv run python cli.py show   <thread-id>
uv run python cli.py resume <thread-id> --reject pebble-ledger     # new process picks up the checkpoint
uv run python cli.py resume <thread-id> --accept quillmark
uv run python cli.py resume <thread-id> --abstain
```

## Run it on real transcripts (Jev)

The `jev` scorer asks the live pass's own question (`project-extraction`'s `question()`, loaded from `config/passes.d/bin/project-extraction`) once per window, against the live pjangler candidates plus `config/project-aliases.yaml` hints. The key comes from `WAX_JEV_API_KEY` or its `op://` ref (`WAX_JEV_API_KEY_OP`, else the live pass's default); it is never printed or written.

```bash
uv run python cli.py start --file ~/code/DeLoDocs/Transcripts/<note>.md            # existing project-ids short-circuit
uv run python cli.py start --file ~/code/DeLoDocs/Transcripts/<note>.md --rescore  # ignore them, score from scratch
uv run python cli.py resume <thread-id> --accept soundjangler                       # or --reject / --abstain
uv run python cli.py retry  <thread-id>                                              # finish a run that died mid-fan-out

uv run python compare.py ~/code/DeLoDocs/Transcripts/<notes>.md > ~/.local/state/wax/pr-compare.json  # before/after, no labels needed
uv run python labels.py draft --recent 15 > ~/.local/state/wax/pr-labels.yaml     # then fill every gold by hand
uv run python eval.py --labels ~/.local/state/wax/pr-labels.yaml                   # baseline vs graph on your labels
```

- **Routing band** for Jev is a hypothesis: auto-accept ≥ 0.85, review 0.45–0.85, reject below (`config.ROUTING["jev"]`; override with `--auto-accept/--review-floor`). The stub keeps 0.8/0.5.
- **Labels are yours to write.** `labels.py` emits `gold: null` with the note's `project-ids` as a comment. Those ids are the live pass's output, not ground truth; `eval.py` skips any case still `null`. Use `[]` for an explicit "no project".
- **Spans are located, not reported.** Jev returns a probability per question, not a span. The adapter finds the excerpt by alias search (rule `jev+located`); when no alias appears it reports `jev` with no excerpt.
- **Spend:** each run prints calls, tokens and request ids. Cost reads `null`: the Jev ingress does not report it. One `CachingScorer` is shared across baseline and graph systems, so an eval pays for each window once.
- **Windows:** 80K single call, 60K windows with 2K overlap (`--live-sizing` on fixtures); `jev_too_large` halves once, like the live pass.

First real case (12/16, `20261215-141617`, `--rescore`): pjangler 0.88 auto-accepted; soundjangler 0.59 landed in the review band (a rerun on 12/18 gave 0.56). The live pass rejects it at 0.6, a margin inside Jev's documented ±0.06 jitter. Jev returns no span and no alias appears in the text, so the reviewer gets no excerpt for it. That borderline is exactly the class this experiment exists to route to a human.

## What's here

| file | role |
|---|---|
| `graph.py` | `load` → `Send` one `score_window` per window → keyed reducer fan-in → `aggregate` (accept / review / reject) → `review` (`interrupt()`) → `propose`. Existing `project-ids` short-circuit straight to `propose`. |
| `baseline.py` | The live pass's decision rule (best window per project, a 0.6 or 0.75 threshold, cap of 8), using the same scorer, so any difference comes from routing alone. |
| `scorer.py` | `StubScorer`: deterministic and offline. It matches names and aliases fuzzily, and treats a *weak* alias (a project alias that is also a common word, like OFAC's "weak a.k.a.") as suspect. **It is not Jev**, so the numbers say nothing about Jev's quality. |
| `config.py` | Constants mirrored from the live pass (a test fails if they drift), plus windowing that reuses `wax.provider.windows`. |
| `fixtures.json` | 9 synthetic labelled cases: clean, ASR-mangled, multi-project, no-match, weak-alias collision, near-miss, long-document fan-out, existing ids preserved, and a weak alias inside a real mention. |
| `eval.py` | Compares three systems: baseline, `graph+abstain` (nobody answers the review) and `graph+oracle` (the review answers per the labels). `--labels PATH` runs on real transcripts with Jev. |
| `jev_scorer.py` | `JevScorer` (live question wording, one `jev.decide` per window, halve-once on too-large, per-call provenance) and `CachingScorer`. |
| `live.py` | Read-only bridges to the live pass: its script, the registry candidates with alias hints, the key, and note reading. |
| `labels.py` | Drafts a hand-label YAML file from recent transcripts. |
| `compare.py` | Before/after without labels: the note's current tags, the live rule on a fresh score, and the graph's three-way routing on the same score. |
| `cli.py` | `start` / `show` / `resume` / `retry` against the SQLite checkpoint. |

## First result (stub scorer, 9 synthetic cases; illustrative only)

```
baseline       P=0.80 R=1.00 FA=2 miss=0 abstain=0 reviewed=0
graph+abstain  P=1.00 R=0.88 FA=0 miss=1 abstain=3 reviewed=3
graph+oracle   P=1.00 R=1.00 FA=0 miss=0 abstain=0 reviewed=3
```

The baseline accepts the weak-alias collision ("a smooth pebble") and the near miss ("lantern fishing"). The graph routes both, plus the ASR-mangled "quil mark", to review. The precision gain belongs to the **reviewer**, not to LangGraph: with nobody answering, the graph trades one miss for zero false assignments. What LangGraph contributes is the plumbing. A case pauses, the process exits, and a different process resumes it with a human verdict and keeps the evidence spans.

## Gotcha found while building (LangGraph 1.3.4)

`Command(resume={})` does **not** resume: LangGraph reads an empty dict as an empty interrupt-id map (every key would be an interrupt id, vacuously), matches nothing, and the node interrupts again. `[]`, `0` and `False` do resume; only `{}` traps you. It hung the eval loop. The fix is to always resume with a non-empty value (`{"abstain": True}`); `test_empty_resume_value_does_not_progress` pins the behaviour.

## Next steps (not done)

1. Label 10–20 of your own transcripts by hand against the registry (spans plus explicit "none"). Freeze the labels before scoring. Existing `project-ids` are hints, not ground truth.
2. Tune `AUTO_ACCEPT_P` and `REVIEW_FLOOR_P` on a development split, report on a held-out split, and track review rate as the cost.
3. Kill criteria are in the spec. If real cases rarely land in the review band, keep the hand-rolled pass.
