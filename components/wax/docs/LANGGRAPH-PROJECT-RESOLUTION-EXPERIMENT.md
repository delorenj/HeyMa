Neighbouring level: **all Wax transcripts needing project-mention resolution**, starting with one ambiguous transcript (`belsky-doctrine`).

# LangGraph experiment: reviewable project resolution

## Problem

Wax already assigns transcripts to canonical pjangler projects. Its existing pass documents ASR-mangled names, score jitter and long-document score saturation; it preserves existing project IDs and records probability evidence. Its reported 25-call calibration is historical, not a current independent measurement.

- Existing pass: `/home/delorenj/HeyMa/components/wax/config/passes.d/bin/project-extraction`
- Registry adapter: `/home/delorenj/HeyMa/components/wax/src/wax/pjregistry.py`
- Existing synthetic tests: `/home/delorenj/HeyMa/components/wax/tests/project_extraction_test.py`
- Platform ownership: `/home/delorenj/code/33GOD/features.toml`

**Experiment:** run a read-only shadow workflow that proposes project assignments, preserves evidence, and pauses borderline decisions for human review. It must not overwrite frontmatter. The inspected code does not establish that a durable review queue is currently absent.

## Why LangGraph here

A graph is worth testing where long transcripts benefit from independent window scoring and a borderline assignment needs to survive a process restart while awaiting review. `Send`, reducers, conditional edges and checkpointed interrupts make those behaviors explicit and inspectable.

It is **not** a replacement for Wax’s classifier, pjangler’s project identity, Krebs dispatch, Candybar scheduling or Bloodbank transport. Keep LangGraph behind a Wax-internal adapter (`framework-agnostic`, `stay-on-the-edge`); if durable review is uncommon, the current pass plus a simple script may be better.

## Graph design

**State:** a Python `TypedDict` containing:

- `document_id`, `document_hash`, `thread_id`, and source-window references with offsets.
- Canonical candidate IDs and aliases, supplied by the existing pjangler adapter.
- `window_scores: Annotated[list, reducer]`, accumulating per-window candidate scores and references. The reducer merges by stable `(window_id, project_id)` key; aggregation sorts deterministically and keeps the best score per project.
- Thresholds, proposed IDs, verified evidence spans, review reason, reviewer verdict and evaluation metadata.

**Flow:**

1. **Load and window** the document; preserve Wax’s existing human-supplied IDs. For a short document, score once. For independent long-document windows, use `Send` to fan out scoring through an adapter to the existing classifier; fan in with the reducer.
2. **Aggregate and route:** accept, reject or flag near-threshold candidates for review. A window reference is not itself proof of a mention: validate any quoted span separately.
3. **Review:** `interrupt()` with candidate IDs, scores and evidence; resume with `Command(resume=...)` and the same thread ID. Keep side effects outside the interrupt node: it re-executes on resume.
4. **Propose:** produce a read-only assignment and evidence report. Never mutate canonical IDs in the experiment.

Use `SqliteSaver` for the local, single-process experiment. Derive a stable `thread_id` from the document ID, document content hash and experiment version: retries resume the same case; changed content starts a distinct case. SQLite is not the proposed production multi-worker store.

**Future integration, not tonight:** an existing Wax invocation, a Bloodbank event, or a Candybar-triggered invocation can start the component; Candybar remains the only clock and Krebs the only dispatcher. After validating the actual event contracts, a separate idempotent publisher could emit a versioned proposal/review-result event through Bloodbank, keyed by case and result version. No live events or writes in the skeleton.

## Evaluation plan

- Start with **5–10 synthetic labelled transcripts**, including ASR-like aliases, incidental name collisions, multiple projects and genuine no-match cases. Labels are manually authored project IDs and exact supporting spans.
- Then sample **Jarad’s own historical transcripts** from `/home/delorenj/code/DeLoDocs/Transcripts/`. Jarad or a reviewer independently reads each selected transcript and labels the projects actually discussed against the pjangler registry, plus supporting spans and explicit unknowns. Existing `project-ids` are candidate hints, **not ground truth**: they may be machine-generated. Freeze labels before scoring and keep development and held-out examples separate.
- Compare against the current pass on the **same examples**. Report per-project micro-precision and recall at the current short/long thresholds and selected alternatives; also report false assignments, misses, abstentions, review rate and citation correctness. Mark undefined metrics as such and show counts: a tiny sample is illustrative, not a statistical accuracy claim.
- Measure wall-clock latency and actual provider-reported or known billed cost per item; report stub-only runs as zero provider cost, not as production cost. Compare with baseline under the same inputs and scoring conditions.
- Use a local evaluator by default. LangSmith datasets/evaluators are optional only if access and data handling are appropriate; do not send private transcripts to hosted tracing by default.

## Walking skeleton for tonight — approximately 90 minutes

1. **0–10 min:** In `/home/delorenj/HeyMa/components/wax`, set up an isolated `uv` environment with `langgraph` and `langgraph-checkpoint-sqlite`; use synthetic data only initially. Dependency installation may extend the estimate.
2. **10–30 min:** Create `experiments/project_resolution/graph.py` and `fixtures.json`: typed state, synthetic candidate records, labelled examples and a deterministic scoring stub. Clearly label stub results as simulated; do not claim a classifier-quality improvement.
3. **30–55 min:** Add window fan-out/fan-in, routing and one review interrupt. Create `experiments/project_resolution/cli.py` to start a case, exit at the pause, and resume it in a new process using the same SQLite database and thread ID.
4. **55–75 min:** Create `experiments/project_resolution/eval.py` to compare baseline and graph decisions on the same fixtures, count errors and abstentions, check spans, and record latency and cost. Where the stub supplies the same scores to both paths, the comparison tests orchestration—not Jev quality.
5. **75–90 min:** Demonstrate pause → process exit → resume → proposal; document what ran and what remains. If time and existing access permit, add a separate read-only adapter to the real classifier and evaluate a small independently labelled local sample. Keep live registry, frontmatter and events unchanged.

Store SQLite and private data as local runtime state, not committed fixtures. No secrets in code or files; any later provider access uses existing environment injection or `op://` references.

## Kill criteria

Drop LangGraph and keep the existing pass plus a small script if:

- Real cases rarely need review pauses, restart recovery or parallel windows.
- The graph adds latency, cost or maintenance without a useful improvement in reviewability or recovery.
- The baseline matches or beats it on held-out examples, or apparent gains come only from human review rather than graph behavior.
- Reliable evidence, idempotent outputs or an appropriate production checkpoint store cannot be provided without disproportionate work.

## Interview talk track

**Only if the skeleton is built and demonstrated:**

1. “I built a local LangGraph shadow prototype around an existing transcript-to-project matching problem, rather than replacing the working classifier.”
2. “It fans out independent windows, checkpoints an ambiguous case, and resumes after a human decision; its output is a proposal, not an automatic write.”
3. “I evaluated a small labelled set and tracked false assignments, misses, abstentions and evidence; it’s an exploratory prototype, not production sanctions screening.”

**If it is not built:** “I haven’t used LangGraph in production yet. I identified an existing project-resolution workflow where I’d test checkpointed review and fan-out against the current baseline, and I can explain the trade-offs and evaluation plan.”

## D&B mapping

| Wax experiment | Analogous D&B problem |
|---|---|
| Noisy transcript mention | Noisy organization or person mention in source material |
| Pjangler canonical project ID | Canonical entity record |
| Alias and per-window candidate scores | Candidate generation and match evidence |
| Verified transcript span | Provenance to a source passage |
| Abstention and human review | Adjudication of uncertain entity matches |
| Checkpoint and resume | Recoverable long-running ingest or review |
| Labelled local evaluation | Entity-resolution evaluation set and false-match analysis |

The mapping is conceptual: this prototype is neither sanctions/PEP screening nor a production compliance system.