---
id: SPEC-heyma-i11-classifier
initiative: I-11
ticket: HEYMA-13
sources:
  - components/wax/config/passes.d/bin/project-extraction
  - components/wax/src/wax/pjregistry.py
  - components/wax/src/wax/jev.py
companions:
  - evaluation.md
  - evidence.md
---

# Reusable independent project classifier — component plan

## Planning disposition and authority

**accepted — HeyMa component planning only.** Author: heyma-pm. This accepts the
proposed component boundary as a plan, not an implementation, publication,
installed interface, independent-review verdict, parent seam acceptance or pilot
activation. The live HEYMA-13 description and PM comment of 2026-11-23 authorize
component planning while forbidding implementation, workers/subagents, live model
calls, runtime changes, push and merge. The checkpoint remains local-only.

Canonical parent: `33GOD-89 / I-11`, specifically
`~/code/33GOD/_bmad-output/specs/spec-agent-impact-awareness/SPEC.md` and its
`routing-policy.md`, `brownfield.md` and `acceptance.md` companions. This document
is the owning-component refinement; it does not replace those contracts.

Owner references:

| Atom | Owner and interface boundary |
|---|---|
| Independent semantic classification and adapters below | HeyMa / heyma-pm, HEYMA-13 |
| Project identities, aliases, canonical paths and declared contract dependencies | PJangler, canonical registry API; no second project registry |
| Responsibility declarations and eligible employee recipients | Flume; scores never create an employee or select an invented recipient |
| Native request identity, hook ordering, context brief, policy execution, dispatch and event schemas | Bloodbank; no new event names or hook implementation here |
| Integration acceptance and product-backed pilot | Parent 33GOD-89; Voxxy provider and Phonograph consumer owners supply contract/receiver evidence |

### Overlap and existing work

The existing pass already accepts arbitrary Markdown and diarized transcripts,
uses independent Jev `noul` questions and compact registry hints, preserves
nonempty document project IDs, and emits declarative `wax.ep.v1` output. Reuse
those parts rather than copying the executable into Bloodbank or profiles.

`pjregistry.candidates`, `load_aliases`, and `with_hints` already validate and
project eligible projects; Jev's client already validates typed answers. Registry
transport and alias-file loading are adapters, not pure scoring. Existing
`build_result(path)` mixes file loading, registry lookup, credentials and inference;
it is not the proposed portable callable yet.

The current document pass uses .60/.75 mention cutoffs, max aggregation over long
text windows, at most eight accepted document projects, and omits scores below .20
from its evidence. Those are document behaviors, not awareness guarantees. Its
120-second runner timeout, 80K single-call limit and 60K windows do not meet the
parent's proposed 1.5-second combined request budget by assumption.

Neighboring work is retained, not duplicated: HEYMA-6 owns vault metadata hygiene;
HEYMA-7 enrichment quality; HEYMA-11 document/PDF intake; HEYMA-12 call-metadata
recovery. Their Done states are not new delivery evidence for this plan. HEYMA-40
owns live voice-id recovery and takes incident priority; this plan touches no
runtime or overlapping source file. No implementation ticket or BMAD execution
loop is created by this planning checkpoint.

## Why

Agent awareness is the second consumer of HeyMa's independent scoring strategy.
One reusable semantic boundary should serve document enrichment and an awareness
runner without turning project mentions into ownership or dispatch authority.
Pillars `~/code/33GOD/momo/PILLARS.md` #1 keeps the Phonograph-backed pilot narrow;
#2 reuses Wax/Jev; #3 extracts only at the second caller; #4 uses Adapter for callers
and Strategy for versioned questions. Runner-owned observers/delivery remain out
of the classifier.

## Capabilities

- **CAP-1 — portable classification:** both callers can supply bounded evidence
  and compact candidate snapshots; no filesystem, registry or credential lookup
  is implicit in the semantic core.
- **CAP-2 — distinct judgments:** mentions, ownership likelihood and actionable
  relevance use separate question revisions and independent per-project scores.
  None is normalized across projects, and none is an ownership grant.
- **CAP-3 — honest coverage:** every requested project/question/window is either
  evaluated or explicitly missing; failures are not successful empty results.
- **CAP-4 — compatibility:** extracting the core preserves document no-clobber,
  empty-document skip and declarative writes, while awareness never edits notes.

## Proposed callable / adapter boundary

All names and payload fields below are design proposals, not installed APIs.
A future HeyMa-owned module, tentatively `wax.project_classifier`, exposes
`classify(request, inference, deadline, cancellation) -> result`. The inference
Strategy is injected and may perform bounded network I/O; the core has no ambient
registry lookup, credential discovery, document mutation, ticket writes,
notification or worker startup. In the strict sense the networked classifier is
not a pure function: only question assembly, partition planning, validation and
aggregation are deterministic pure operations.

1. **Document adapter:** retain the current executable/YAML and Wax pass protocol.
   It reads frontmatter and body, applies existing-ID preservation *before*
   inference, resolves its registry/hints and inference adapter, asks only the
   mention strategy, then maps results to the existing declarative output.
   Wax's runner alone applies that output. Empty input remains `skipped`.
2. **Awareness adapter:** Bloodbank's supported runner supplies original bounded
   request or changed-contract evidence, declared scope and canonical snapshots.
   It asks the separately versioned ownership/relevance strategies, calls the
   same HeyMa-owned boundary, and combines returned estimates with deterministic
   ownership/dependencies. It owns final context injection and dispatch.
3. **Transport adapter:** reuse `wax.jev` and existing gateway routing with an
   explicitly supplied credential handle and deadline. No model/provider fallback
   that changes the effective model without a new revision/result identity.

A worker may later extract the seam only under a separate implementation grant.
No new daemon, scheduler, queue, packaging distribution or import by file-path
copy is proposed. The precise supported install/import mechanism for Bloodbank
is an owner integration dependency, not a hidden implementation decision.

## Compact input contract

| Field group | Required content / exclusion |
|---|---|
| Identity | request revision and purpose (`document_mentions`, `request_awareness`, `change_awareness`); native turn/root IDs are runner lineage, not score semantics |
| Evidence | bounded source text or changed-contract summary, immutable source references, full-source digest, included ranges and declared omissions; never whole private transcript by default |
| Scope | explicit project/task owner binding and contract IDs as data; conflicting bindings are reported by the runner, not resolved by a model |
| Candidates | canonical project ID, display name, verified aliases and short purpose only; caller retains provider/board/recipient routing metadata |
| Snapshot provenance | project, alias and dependency revisions/digests, projection revision, eligible candidate IDs and exclusion reasons |
| Strategy | requested semantic dimensions, question revision and prompt digest, effective model revision/route, policy and aggregation revisions |
| Limits | absolute monotonic deadline, cancellation signal, provider token/question limits, evidence window and partition caps |

The full PJangler registry, secrets blocks, board credentials, recipient profiles
and unrestricted repository paths never enter model state. Compact hints already
exist; any truncated hint records its original digest and included size. Unknown
canonical alias/dependency revisions may use content-addressed snapshots as a
proposal; absence of both a revision and digest makes reuse unverified, not fresh.
Do not fabricate owner API fields that are not available today.

## Compact output and evidence contract

- Overall outcome: `complete`, `partial`, `unavailable`, `cancelled`, or
  `skipped`, with a machine-readable reason and original request revision.
- Per canonical project and requested dimension: independent finite [0,1] score
  when evaluated, or explicit unknown/reason. Dimensions are `mention`,
  `ownership_likelihood`, `actionable_relevance`; no reused mention score fills a
  missing dimension. Ownership likelihood is advisory even at high confidence.
- Coverage: all eligible IDs, requested/evaluated/missing partitions and source
  windows, explicitly excluded IDs/reasons, original/included character counts,
  truncation ranges, candidate/projection digest and completeness flags.
- Provenance: input digest, exact question/model/policy/aggregation revisions,
  project/alias/dependency snapshot revisions, request IDs and source references.
- Observations: actual call count, tokens, elapsed time and reported cost;
  unreported cost is `unknown`, never zero. Do not expose raw provider bodies,
  credentials or full sensitive source text in error evidence.

No owner reassignment, selected agent ID, broker receipt, frontmatter write or
claim of dependency completeness is emitted by the semantic core. A complete
successful result whose scores all fall below a caller policy is a real no-match;
an unavailable or partial result is not. Runner views may be compact, but the
coverage record retains all evaluated scores including those below .20.

## Question, model and policy versioning

Keep a frozen legacy mention question revision for the document adapter.
Ownership questions ask whether evidence suggests accountability *absent a
binding*; relevance questions ask whether this specific request/change matters
actionably to the project. Neither asks for one winning project. Exact wording
and true/false criteria require a future reviewed versioned artifact before use.

Version independently: input schema, candidate projection, alias snapshot,
question template plus prompt digest per dimension, resolved model revision and
route, aggregation, and caller policy. An unknown provider model revision is
recorded explicitly and prevents a false claim of exact replay. A question,
alias or aggregation change invalidates calibration and affected cache entries.
Historical +/- .06 jitter and the .60/.75 document thresholds are not measured
ownership or impact accuracy.

## Batching, partitioning and aggregation

Start with every eligible canonical project in stable ID order, independently
scored for each requested dimension. Use one provider request when the complete
project-question/evidence product fits the actual provider limits. Otherwise
partition deterministically by sorted candidate IDs/dimensions and evidence
windows, recording the complete expected partition manifest before inference.
No global ranking prunes unscored projects.

The awareness proposal starts at <=30K characters per evidence window. Count
serialized questions and state against actual token limits with safety reserve;
characters alone are not a token guarantee. If a single question/window cannot
fit, split the evidence or return `input_too_large` with precise missing coverage.
A hard call/deadline cap ends as partial/unavailable, never silent truncation.
Parent limits remain provisional until an authorized evaluation.

Preserve legacy document max-over-window aggregation and thresholds unchanged.
For awareness, propose max over declared evidence windows *per dimension*, keep
contributing window references, and calibrate for false-positive inflation before
activation. Missing windows prevent global no-match regardless of observed low
scores. Missing partitions cannot remove a verified dependency recipient.
The eight-project document cap is not an awareness scoring cap: all scores and
semantic overflow survive; only the runner's provisional semantic-only FYI cap
is eight. Mandatory dependency/explicit recipients bypass that selection cap.

## Cache and admission identity

Proposed successful-judgment TTL: ten minutes, not a new recurring task. Expiry
is checked on read. Key a canonical serialization digest over semantic evidence
and included-range digest, purpose/dimensions, projection digest, question/prompt,
effective model/route, policy/aggregation, project/alias/dependency snapshot
revisions and truncation/window plan. Keep outcome evidence alongside the key.
Do not cache transport errors or partial coverage as complete no-match.

Admission dedupe is runner-owned and separate: use native external-turn lineage
for one admission, not the text digest. Identical text in a genuine new turn may
reuse semantic scores but still receives new admission handling. Cached scores
never suppress deterministic dependency checks. Owner bindings and Flume recipient
eligibility are revalidated by their owning runner immediately before dispatch;
they are not a cached semantic permission. Recipient selection/delivery cache, if
any, additionally invalidates on responsibility/eligibility revisions.

## Deadlines, cancellation and failures

The parent's proposed 1,500ms budget covers lookup plus classification, not each
call. The runner passes the remaining monotonic deadline; adapter socket timeouts,
lookup/retry delays and credential resolution must fit it. Check cancellation and
remaining budget before every partition, retry and response acceptance; cancel
in-flight transport or use a supported bounded request/process boundary. A client
that cannot bound child/network work is not eligible for request-path activation.
No background inference after turn cancellation is assumed or installed.

| Condition | Required future behavior |
|---|---|
| Empty document / invalid existing IDs | Preserve existing skip/refusal semantics; no inference or clobber |
| Registry unavailable/invalid or identity snapshot missing | Unavailable/unknown candidate coverage; retain deterministic declared owner; never infer no relevant projects |
| Missing/malformed aliases | Distinguish absent optional hints from invalid configuration; do not silently replace canonical identity |
| Auth, quota, provider timeout or malformed/missing `noul` | Typed failure/partial result with missing IDs; no fabricated zero scores or successful empty output |
| Some partitions succeed | Preserve actual scores plus omissions; forbid complete no-match; retain known dependency effects in runner |
| Too-large input / cap reached | Precise source and question omissions; partial/unavailable; no accuracy or full-coverage claim |
| Cancellation / late response | Discard routing use after deadline; correlate any retained diagnostic only to original revision; no transfer of active work |

Known cross-scope guards remain in force when classification is unavailable;
ordinary already-authorized in-scope work may continue. Inference never launches
another worker or accepts a handoff. There is no implementation of these new
cancellation/partition semantics in this planning checkpoint.

## Constraints and unresolved boundaries

No source/runtime/configuration/clock edits; no live doctor probes, Jev spending,
audio, event publication, push or merge in this planning pass. Offline existing
fixtures and documentation checks are permitted evidence, not live calibration.

Precise external dependencies remain: PJangler must expose verifiable alias and
dependency snapshots/edges; Flume must resolve the real Phonograph receiver;
Bloodbank must prove native turn identity and before-skills context consumption,
select its schema and accept a supported classifier import/adapter mechanism.
Those block activation, not completion of this boundary/evaluation plan. No
cross-repo file is changed and no parent acceptance is recorded here.

See [evaluation.md](evaluation.md) for the parent matrix mapping and future
calibration protocol, and [evidence.md](evidence.md) for actual local checks and
limitations. Independent review must be reported separately from author checks;
the no-subagent restriction is not waived by this plan.

## Planning acceptance criteria

1. **AC-1:** this plan returns an explicit disposition, names owners/artifacts,
   reconciles HEYMA-6/7/11/12 and separates invocation, publication and acceptance.
2. **AC-2:** two adapters share one HeyMa boundary; compact input/output separates
   mentions, ownership and relevance; document no-clobber and runner effects stay.
3. **AC-3:** versions/cache include evidence and project/alias/dependency snapshots;
   all-project partition coverage and truncation/secret exclusions are explicit.
4. **AC-4:** deadline, cancellation, registry/provider failure and partial/unknown
   rules cannot turn an unavailable classifier into empty success or ownership.
5. **AC-5:** evaluation maps the parent matrix, held-out calibration, cost/latency
   and stopping rules without live inference or pretending provisional guarantees.
