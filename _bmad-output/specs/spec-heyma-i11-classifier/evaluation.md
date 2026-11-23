# Evaluation plan — HEYMA-13

This is a future evaluation protocol, **not calibration results**. No live Jev
call, paid inference, recipient wakeup, TTS or pilot activation is authorized by
HEYMA-13. Existing offline tests only establish the brownfield behaviors named in
`evidence.md`; they do not implement this proposed callable.

## Dataset and measurement protocol

1. Prepare at least **30 source-controlled, human-labelled request/change cases**
   before reading scores. Include positive, negative, alias-only, ambiguous,
   multi-project and long-evidence examples. Preserve immutable source references,
   canonical owner bindings, registry/alias/dependency snapshots and expected
   affected consumers. Do not place private transcripts or secrets in fixtures.
2. Keep a labelled calibration subset separate from a frozen held-out subset;
   record exact split and per-class counts. Fit mention, ownership likelihood and
   actionable relevance independently, never by relabelling held-out failures.
   A tiny held-out subset requires an explicit uncertainty warning and shadow-only
   disposition even when point estimates clear a target.
3. Under a separate budget/implementation grant, execute the actual shared
   classifier on calibration data. Record raw typed answers for every eligible
   project/dimension, question/model/policy versions, partition/window coverage,
   request IDs, retries, tokens, cost and elapsed time. No synthesized scores or
   historical mention results may substitute for returned awareness evidence.
4. Select provisional thresholds on calibration data, then freeze policy before
   held-out replay. Starting proposals from the parent are .60 local advisory,
   .75 relevance plus actionable relationship for semantic FYI, and .90 ownership
   likelihood with .20 margin for proposed handoff only. Binding scope wins;
   mandatory changed-contract dependencies bypass semantic suppression. Score
   alone grants neither ownership nor a recipient.
5. Report per-dimension and per-class precision/recall and confusion matrices,
   abstention/unknown rate and partition coverage. Do not count unknowns as correct
   negative examples. Record repeated identical-input variance in calibration,
   including whether max-over-window aggregation inflates false positives.
6. Measure cold and warm request-path p50/p95, lookup/classification breakdown,
   call counts including retries/partitions, input/output tokens and actual cost
   per case and aggregate. Separate local stub elapsed time from live latency.
   Unreported cost is unknown, not zero. Live evaluation requires an owner-approved
   total spend ceiling before execution; this plan invents no approved dollar cap.

## Parent acceptance matrix mapping

All rows below are required future seam tests. HeyMa owns only the classifier
portion; the named owners provide hook/policy/recipient evidence. No row claims an
executed integration test in this checkpoint.

| Parent case | Classifier contribution and expected negative | Integration/evidence owner |
|---|---|---|
| Vox / Voxxy / Phonograph / old Dubplate | Versioned alias fixture resolves voxxy and phonograph; no new Dubplate ID or Vinyl substitution; retain actual independent scores | PJangler alias evidence; HeyMa scores; source brief from Bloodbank |
| Other owner, current repo merely mentioned | Separate mention/ownership/relevance; declared owner outranks suggestions; no transfer | PJangler/Flume binding plus Bloodbank no unintended claim/write |
| Multi-project request | Two or more high independent scores allowed, no softmax winner | HeyMa typed answers and question/model revision |
| Identical text in new external turn | Semantic cache may hit; new admission identity must survive | Bloodbank actual distinct native-turn IDs and cache/admission receipts |
| Repeated hook/tool loop for same request | One admission; reuse successful result rather than paid rescoring | Bloodbank lineage plus actual inference-call count |
| Voxxy changed `/voices` or `/synthesize` contract | Low semantic score cannot erase verified Phonograph consumer edge | PJangler versioned edge; Bloodbank deterministic targeting; Flume eligible target |
| Unrelated internal edit | No actionable relation even if project mentioned; no wakeup | Bloodbank diff/no-op decision and dispatch evidence |
| File or shell crosses project root | Recompute evidence/snapshot revision only at real boundary, no per-tool inference | PJangler path identity; Bloodbank cumulative diff and hook evidence |
| Failed edit or pure read | No change evidence, no change notice, no classifier fanout | Bloodbank tool outcome and unchanged digest |
| Cancelled plan / commit not deployed | Cancelled result unusable for rerouting; source phase never inferred from score | Bloodbank revision/phase receipts and cancellation correction |
| Registry/Jev unavailable, malformed score, too large, deadline | Typed unavailable/partial, exact missing partitions; never empty success or owner transfer | HeyMa offline fault injection and later real deadline evidence; runner retains deterministic scope |
| More than eight semantic recipients | Score every eligible project; preserve overflow; mandatory dependencies untouched | HeyMa full coverage; Bloodbank selected/deferred/mandatory lists |
| Alias/dependency/recipient changes after cache | Semantic key invalidates on evidence/snapshot change; final recipient eligibility revalidated | HeyMa key tests; PJangler/Flume revisions; Bloodbank final read |
| Broker ack / consumer crash / ack loss | Classifier result replay does not generate new intent or scores | Bloodbank durable inbox/outbox, PubAck and exact accepted/handled IDs |
| Missing/disabled Phonograph receiver | No invented target; scoring is not successful delivery | Flume enrollment evidence and Bloodbank undeliverable disposition |
| FYI and “got it” reply | Notice/receipt origin never admitted as external request | Bloodbank zero child notices and lineage/hop evidence |
| Wrong-owner notice | No semantic auto-forward loop; at most one verified forward | Flume actual owner; Bloodbank visited-target/hop/disposition evidence |

## Future component regression and adversarial checks

- Re-run existing document fixtures with unchanged outputs: ordinary Markdown,
  diarized input, empty documents, valid existing IDs, invalid handwritten IDs,
  registry failure, unknown projects, long text, max aggregation and eight-result
  document cap. No source note is modified by the executable.
- Inject missing/NaN/wrong-type scores, missing partitions, malformed hints,
  provider auth/quota errors, overflow, timeout before first call, timeout between
  partitions, midflight cancellation and late response. Assert no fabricated
  no-match, no cached error-as-success and no orphan child/network work.
- Fixture more projects/questions than a provider request fits. Assert stable
  partition manifests cover the complete Cartesian set of requested dimensions,
  candidates and required windows; repeat with one lost partition and disclose
  exact omissions. Ensure sensitive sentinel fields from a full registry never
  enter any serialized model payload.
- Test cache invalidation independently for text/ranges, source revision,
  candidate/alias/dependency/projection revisions, question wording, resolved
  model/route and caller policy/aggregation. Test expired, partial and unknown-model
  cases. Keep native turn idempotency distinct from reusable semantic scores.
- Compare the two future adapters against one semantic fixture/injected Strategy;
  document adapter preserves legacy writes while awareness returns no write or
  dispatch effect. Demonstrate the actual supported import/install seam rather
  than importing a copied executable.

## Activation gates and stopping rules

Parent's initial activation target is **>=90% actionable-FYI precision on held-out
cases** and **100% inclusion of known changed-contract dependencies**. Report
class counts, confidence limitations and all unknown coverage; passing a small
sample is not a universal accuracy claim. Proposed combined request-path p95 is
**<=1.5s**, with no work beyond cancellation deadline. Existing .60/.75 mention
thresholds, +/- .06 jitter and historical ~$0.0003 calls certify none of these.

Stop activation on missing recipient identity, unproven before-skills context or
native turn identity, unknown contract naming, incomplete mandatory dependency
coverage, failed duplicate/crash recovery, unbounded cancellation, or inadequate
sample confidence. Continue nonblocked planning/offline work. Any live replay,
shadow inference, pilot dispatch, implementation or publication needs its own
explicit grant; independent spec/quality review and parent seam acceptance remain
separate gates.
