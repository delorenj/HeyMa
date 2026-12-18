# Wax enrichment passes

An enrichment pass (EP) is an independently versioned command registered by a
YAML file in `config/passes.d/`. The registry is re-read on every call, so a
new or edited YAML and a new executable take effect with no restart; the Python
runner (`src/wax/passes.py`, `finalize.py`) is imported once into `waxd` and
needs `systemctl --user restart waxd`. Write YAML atomically and check
`wax ep list` afterwards: a YAML parse error silently disables that pass, and a
malformed `requires`, `after`, `skip_when` or `when` gets that pass — and only
it, plus anything gated on it — **quarantined** (`!! QUARANTINED: <reason>` in
`wax ep list`, a `pass registry quarantine` FAIL in `wax doctor`). The rest of
the fleet keeps running; fixing the YAML lifts the quarantine live.

New recordings follow this order:

1. upload and verify the immutable, content-addressed audio object;
2. transcribe and publish the initial Markdown note. A voicemail, or a note that
   is empty, one-to-three words, a test utterance or a short call, is rejected
   by the junk gate (`wax/junk.py`) before it is published: the item is
   `skipped` (`junk_*`) and steps 3 to 6 never run, so no pass spends a token on
   it (`WAX_JUNK_GATE=0` disables it);
3. run every enabled pass with `auto: true`, in dependency order;
4. **publish what is ready**: a completed pass's declared events are enqueued
   as soon as the pass's own `requires` subgraph is `completed`/`skipped` —
   the rest of the plan does not gate them (a wedged sibling with a 24h
   timeout must not withhold tickets that are done). Correlation anchors to
   the completion event id once one exists, to the pass's command id until
   then;
5. refresh the audio-to-transcript link, re-verify the audio object and park
   the local source;
6. **finalize**: once every planned pass is `completed` or `skipped` at its
   current version, write the one `transcription.completed` event (the
   plan-gated summary fact) and enqueue any pass events still pending — a
   dedup no-op for events step 4 already published.

A failed pass is recorded but does not stop its siblings or step 5. It does
withhold step 6: the item becomes `enrichment_pending` until the pass is
retried. Retries are no longer manual-only: the worker sweeps on a timer
(`WAX_SWEEP_INTERVAL_S`, default 900s) with the same attempt bound as
`wax ep sweep` (default 3, `dependency_failed` exempt). A pass that fails its
final permitted attempt emits **`bloodbank.audio.task.exhausted`** — the
dead-letter signal — exactly once per (item, slug, version); the receipt lives
in `passes.exhausted_at`, and a version bump clears it so a fixed
definition announces afresh (true wherever a run picks up the live
registry — manual `wax ep run` and plan-less legacy items; a planned
item's version is frozen with its plan, so its exhaustion clears only
through the explicit retry paths). Automatic runs skip a pass already
completed at the same `version` and the same definition; increasing
`version` causes the new definition to run once.

## Model chains for chat passes

Operator order, 2026-10-22: **no Anthropic models for Wax inference; Hyper and
free are fallbacks.** A chat pass (`title-slug`, `ticketable`, `summarize`; `classification` left
the chain for Jev in v2, 2026-10-29)
names an ordered list: the primary (`WAX_TITLE_MODEL` / `WAX_TICKETS_MODEL` /
`WAX_SUMMARY_MODEL`),
then the comma-separated `*_MODEL_FALLBACKS`. Today:

1. `automaticai/auto/fast` (the router)
2. `automaticai/personal/glm-5.3-flash`, 3. `automaticai/personal/glm-5.3`
   (explicit subscription GLM)
4. `automaticai/deepseek/deepseek-flash`, 5. `automaticai/deepseek/deepseek-v4-pro`
   (metered DeepSeek direct; it replaced metered Hyper on 2026-10-27 because
   the gateway blocks every Hyper request until AAI-64 proves subscription-only
   funding, so Hyper was skipped as `missing_model` on every pass)
6. `automaticai/cf-delonet/glm-4.7-flash`, 7. `automaticai/mistral-allowance/mistral-small`
   (HEYMA-50, 2026-12-03: named live routes ahead of the free router while 2-5
   are unfunded; cf-delonet is our own no-train Workers AI account)
8. `automaticai/free` (the free router)

The explicit GLM routes sit right after the primary because on 2026-10-22 every
other member answered 503 on the live gateway (auto/fast picked the
channel-less `hypercharm/glm-5.3`, Hyper had no channel in `aai-personal`, free
picked a channel-less Kimi) while explicit `personal/glm-5.3*` answered 200.
Implemented once, in `wax.provider.run_chain`, and used by all four passes.

| Failure | Next member? |
|---|---|
| 429, 402, 5xx, unreachable, timeout | yes |
| truncated body (`IncompleteRead`), garbled status line, peer hung up | yes (`provider_bad_response` / `provider_unreachable`, never a traceback) |
| unknown model (`model_not_found`, `missing_model`), 400 bad request | yes |
| 403 "This token has no access to model" (outside the token's scope) | yes |
| empty or unparseable content | yes |
| `no_api_key`, 401, any other 403 | **no** (the key is shared by every member) |
| served by an Anthropic model (`anthropic_model_served`) | **no**: the pass fails closed |

`title-slug`/`summarize` read `/v1/models` once and skip a member the token
cannot see (recorded as `missing_model`, `skipped`, no request). Router family
names the gateway never lists (`automaticai/free`) are never skipped for being
unlisted. `ticketable` runs the chain per window and relies on the 403 for scope.

**One deadline per run.** A socket timeout is not a deadline (urllib applies it
per connect and per recv, so a trickle never trips it), and the runner kills a
pass at `timeout_s` keeping nothing it printed. So the runner passes the timeout
it enforces as `WAX_PASS_TIMEOUT_S` (after the env block; YAML cannot override
it), and a chat pass runs its key lookup, catalog read and whole chain against
one monotonic deadline of that value less `RESERVE_S` (10s). Each request's
timeout is `min(*_REQUEST_TIMEOUT_S, remaining - 1s)` under a SIGALRM wall-clock
limit; a member with under 2s left is recorded as `deadline_exceeded` (skipped)
instead of started. `ticketable`'s windows each get an equal share of what is
left. Sizing: `title-slug`/`summarize` `timeout_s: 510` fits all eight
members at 60s plus the 10s catalog and 5s op read (495s <= 500s);
`ticketable` `timeout_s: 1800` gives each of 3 windows ~596s, room for the
primary and both GLM routes at 120s. Tests enforce both.

**Provenance.** The result's `evidence` is `{model, served_by, route, auto,
chain, fallbacks:[{model, reason_code, status, route, skipped}]}`: `model` is
the chain member Wax asked for, `served_by` is the response body's `model` (what
actually answered: `glm-5.3-flash`, not `auto/fast`), `route` is
`X-AutomaticAI-Route` and `auto` is `X-AutomaticAI-Auto` (or `-Free`) when the
gateway sends them. A failed member's `route` names what a router picked before
it failed (`auto/fast=provider_http_error/503->automaticai/hypercharm/glm-5.3`).
A successful run writes `model`, `served_by`, `route` (and `fell_through` when
a member failed) into the note's `wax.passes.<slug>` block.

**Fail closed on Anthropic.** If `served_by` or `route` ever names
claude/sonnet/haiku/opus/fable/anthropic, the pass exits
`reason_code=anthropic_model_served` without trying the next member (a fallback
succeeding would hide the scope regression); an Anthropic chain member is never
asked (`anthropic_model_refused`). The runner refuses the same evidence again
before applying any result, so a pass that forgets the check cannot write an
Anthropic answer into a note.

**Whole-chain failure** exits with the reason code of the first member that was
actually ASKED (a skipped member says nothing about the providers),
`provider_rate_limited` if every asked member was rate limited, `missing_model`
only when every member was skipped, and the detail lists every member as
`model=reason/status->route`.

**A restarting gateway is waited out, not fallen through.** While new-api
restarts (any gateway deploy), the edge answers every request `503`
`{"error":{"type":"overloaded_error","code":"gateway_restarting"}}` with
`Retry-After: 15`. That door is shared by every member, so falling through only
spends the whole chain in a second (2026-11-03). The chain instead sleeps the
Retry-After and asks the SAME member again, for up to `GATEWAY_PATIENCE_S`
(120s) and never past the chain deadline; then it stops with
`provider_http_error` / `detail_code=gateway_restarting` without asking the
rest, and the sweep retries. A wait is a journal note, never a `fallbacks` entry
(the member was not reached, so it did not fall through); a give-up records the
member once, with the total `waited`.

**Changing a chain.** Compiled pipelines freeze pass env and `timeout_s`, so
re-import the n8n release exports after changing a chain (dry-run the diff on a
copy of the ledger first; only chain and timeout env may change). An item's
plan is frozen too: `wax ep run` and the sweep re-run the env it was minted
with. An unfinished item minted under a dead chain moves only by the explicit
`wax ep replan <item> [--apply]` (refused for a completed item, a changed set
of passes, or a pass that already finished under the old definition), then
`wax ep run <slug> <item>` for each failed pass. The token scope is
`deploy/provision-inference` (see AGENTS.md). Kimi stays out of the chain until
gateway bug AAI-55 closes.

## Registry contract

```yaml
slug: title-slug
version: 3
description: Grounded title and summary, with a date-prefixed transcript filename.
enabled: true
auto: true
requires: []
after: []
clobber: []
timeout_s: 510   # 8 chain members x 60s + catalog + op read, inside 510s less the reserve
frontmatter_schema: "{home}/code/obsops/Settings/frontmatter-category-map.json"
env:
  WAX_TITLE_MODEL: automaticai/auto/fast
  WAX_TITLE_MODEL_FALLBACKS: automaticai/personal/glm-5.3-flash,automaticai/personal/glm-5.3,automaticai/deepseek/deepseek-flash,automaticai/deepseek/deepseek-v4-pro,automaticai/cf-delonet/glm-4.7-flash,automaticai/mistral-allowance/mistral-small,automaticai/free
  WAX_TITLE_REQUEST_TIMEOUT_S: "60"
command: ["{component_root}/config/passes.d/bin/title-slug", "{md_path}", "{item_id}"]
```

| Field | Meaning |
|---|---|
| `slug`, `description` | Identity. `slug` defaults to the file stem. |
| `version` | Integer, default 1. Bump it whenever behaviour or output semantics change and existing items should rerun. |
| `enabled` | Available to `wax ep run` and, with `auto`, to the flow. Default false. |
| `capabilities` | List of media this pass can run over: `audio` (transcript notes) and/or `document` (plain Markdown documents). Absent means `audio` only. A document run replaces an absent list with `["audio"]` and skips the pass with `inapplicable_capability` — the audio flow is unchanged by this field. |
| `auto` | Part of the post-transcription flow (and so of the item's stored plan). Default false. |
| `requires` | Other **enabled** passes this one consumes. Orders the pass after them AND gates it: `run()` will not execute it until each is `completed` or `skipped` at the live registry version; otherwise it records `dependency_failed` (ledger row, a real attempt, and a `wax.passes.<slug>` note entry saying `waiting on <dep> (<state>@v<n>)`). An `auto` pass may only require other `auto` passes. A requirement that is missing, disabled, quarantined or manual-when-auto **quarantines the dependent**, loudly, instead of raising the whole registry down. |
| `after` | Ordering only. No gate: a failed `after` target never stops its dependent. It must still name an enabled pass, and (unlike `requires`) is not checked against the plan, so pointing it at a non-`auto` pass makes `run_auto` raise. |
| `when` | List of clauses `{field: <frontmatter key>, <operator>: <operand>}`; ALL must hold for the pass to run, checked against the note's frontmatter at run time. First unmet clause records `skipped` / `condition_unmet` with the failing clause in `detail` (ledger AND note). Operators: `equals`, `not_equals`, `in`, `not_in`, `exists`, `absent`, `empty`, `not_empty` (flag ops: write `true`), `length`, `min_length`, `max_length` (list/string size; missing field = 0). This is where routing lives — declarative, visible in `wax ep list`, dry-runnable — and it covers the multi-way branches `skip_when` cannot. A malformed clause quarantines the pass. |
| `skip_when` | Legacy single-clause skip-polarity form: `{field, equals}` matched against the note's frontmatter at run time; a match records `skipped` / `condition_matched` and runs nothing. Prefer `when` for anything new. |
| `kind` | `diarization` also skips (`explicitly_disabled`) when `WAX_DIARIZATION` is `0/false/no/off`. Its registry entry orders it `after: [classification]` and skips a `classification: monolog` note (`when`); an absent classification still diarizes. |
| `body_mutation` | `compare-and-replace` authorizes the `body_replace` result intent; absent means a returned `body_replace` fails the pass. |
| `clobber` | Frontmatter keys the pass may overwrite when non-empty. Default none. |
| `emits` | `<entity>.<action>` event types the pass may declare in `events`. Absent means it may declare none. |
| `env` | Variables added to the child's environment (placeholders expanded). They win over the unit and the shell. |
| `frontmatter_schema` | Vault base taxonomy stamped onto the note before the command runs (best effort, never fatal). |
| `gpu_min_free_mib` | Free VRAM (MiB, `nvidia-smi`) a CUDA pass needs before the runner starts it. Below it the run records `failed`/`gpu_busy` without spawning anything; an unmeasurable GPU runs the pass. Separately, any pass whose stderr shows a CUDA OOM is recorded `gpu_busy` whatever reason it gave. `gpu_busy` is retried on `DEFAULT_MAX_ATTEMPTS + ledger.GPU_BUSY_EXTRA_ATTEMPTS` (96, about a day at the sweep's 15-minute spacing) before it dead-letters (`wax.gpu`). |
| `stale_after_s` | Seconds after the item's transcript was published (`transcripts.created_at`) that a desk-effect pass is still worth running. Later, the run records `skipped`/`stale_desk_effect` and starts nothing, whether it is the first try, a sweep retry or `wax ep run`. A late clipboard copy would paste an old transcript over whatever the operator copied since, and a failed one used to hold the item in `enrichment_pending` forever (HEYMA-53). `clipboard-copy` sets 600. Absent means never stale. A plan frozen before the field existed still honours the live registry's window: the check only ever stops a run, so it cannot change what a pass produced. |
| `timeout_s` | Hard limit for the command; default 900. A timeout is `timeout`. |
| `command` | argv. Placeholders: `{component_root}`, `{home}`, `{item_id}`, `{md_path}`. |

**Executable identity (`command_sha256`).** Prompts and pass logic live in the
executable, not the YAML, so the registry hashes the file `command[0]` names
(after `{component_root}`/`{home}` substitution) into the definition as
`command_sha256`. It is computed on every registry read, never authored, and
absent for a bare program on `PATH` or a missing file. Being part of the
definition, it is part of `definition_id`: an edited prompt or executable mints a
new definition for **newly planned** items exactly as a YAML edit does, and each
ledger row's `definition_id` names the bytes its plan froze. `wax ep list` shows
the short hash. Already-minted plans keep the definition they ran under (an older
plan simply has no hash), so nothing re-runs; `wax ep replan` moves an unfinished
item's unfinished passes (a settled pass that differs only by the missing hash
keeps its old definition). A compiled pipeline freezes the hash per node, so an
edit shows as `registry_drift` until `wax pipeline compile` or the n8n release
export is re-imported; new audio plans get the new hash only then. A frozen plan
still names the file by path, so when the bytes moved on the run logs a warning,
and `task.started` always carries the `command_sha256` that actually ran. Code a
thin wrapper imports (`diarization`, `voice-id` run `src/wax/` modules) is not
covered: keep prompts in the executable.

Ordering is a depth-first walk over `requires` and `after` together; passes with
no dependency between them run alphabetically by slug. Cycles, missing/disabled
dependencies, malformed fields and auto-requires-manual all quarantine the
offending pass (and its dependents) rather than raising — `ordered()` never
raises on definition content.

The runner holds a per-item lock while the child runs, so a command must not
shell out to a `wax` command that needs the same item. Each run mints a
deterministic command id (`uuid5(WAX_NS, "ep:<item>:<slug>:<attempt>")`) and
issues `bloodbank.cmd.audio.task.start`, mirrored as `task.requested`, then
`task.started` and `task.completed|failed|skipped`, all correlated on that id. A
`dependency_failed` gate or a `skip_when` skip issues none of these: no command
was run.

## Result contract (`wax.ep.v1`)

Commands may log ordinary text, then emit one JSON object as their last stdout
line. They must not edit the note, rename it, or touch the ledger.

```json
{
  "wax_ep_version": 1,
  "frontmatter": {"title": "Modular Transcript Enrichment Passes", "summary": "...", "title-slug": "modular-..."},
  "transcript": {"slug": "modular-transcript-enrichment-passes"},
  "events": [{"type": "intake.detected", "key": "<stable dedup key>", "data": {"...": "..."}}]
}
```

| Key | Effect |
|---|---|
| `frontmatter` | Object of proposals. Applied through `frontmatters set` in one batch. A value lands only if the existing one is empty (`None`, `""`, `[]`, `{}`), identical, or the key is in `clobber`; a non-empty list, `0` and `false` are never replaced silently, and a new `[]` does not erase a non-empty list. Keys must match `[A-Za-z0-9_-]+`. Provenance keys (`wax-item-id`, the `wax` block, `source*`, `captured`, `created_at`, `vault-id`) are runner-owned and rejected. |
| `transcript.slug` | Collision-safe rename to `<date-prefix>-<slug>.md`; `transcripts.md_path` is updated before the pass is recorded, so later passes in the same run receive the new path. |
| `body_replace` | `{sha256, text}`; applied only when `body_mutation: compare-and-replace` and the current body still hashes to `sha256` (human edits win). Dropped from the completion payload. When the body it replaced was itself Wax's (the ASR render or the last recorded write), the runner records the written body's digest as `transcripts.wax_body_sha256`, so a later body-rebuilding pass can tell Wax's own edits from a human's (`ledger.wax_body_digests`). A pass that edited around a human's text never launders it. |
| `body_rebuilt` | `true` when the `body_replace` rebuilt the body from source over text later passes had already edited (diarization re-rendering from the timed ASR on a late retry). The runner first records every other `completed` body-mutating pass `failed`/`body_rebuilt` (a rebuild erases every earlier body edit whatever the ordering says), then re-runs the runnable ones in plan order (the item's plan over the live registry). A crash mid-cascade, a pass that cannot start, or a disabled one stays visible to `wax failures` and the sweep. Read-only successors (title, projects, clipboard) are not re-run. |
| `state` / `reason_code` | A pass may report `{"state": "skipped", "reason_code": "no_project"}`. Its frontmatter is still applied, the skip satisfies `requires` and finalization, and the reason lands in the ledger and the note. |
| `events` | Declared host events; see below. |
| `link_audio` | Historical. Accepted and ignored: the worker refreshes the S3 link after every run regardless of the passes. |

Anything else is ignored. A command that prints no `wax_ep_version` object still
runs and is tracked, but proposes nothing.

A pass that knows why it failed prints `reason_code=<code>` as the **first**
stderr line, matching `^reason_code=([a-z_]+)$` (lowercase and underscores only,
no digits). The runner records it; otherwise the failure is `nonzero_exit`,
`timeout`, `run_error` or, when the result cannot be applied,
`result_apply_failed`. The note keeps its own history in `wax.passes.<slug>`
(`state`, `version`, `attempt`, `command_id`, and `reason_code`/`detail` when
failed or skipped); the entry is replaced wholesale on every run, so a pass that
recovers carries no stale failure text.

### `events`

A result may list up to **50** events. Validation runs before anything touches
the note, so a violation fails only that pass with `result_apply_failed` and
leaves the note byte-identical. Each event is exactly `{type, key, data}`:

- `type` matches `^[a-z][a-z_]*\.[a-z][a-z_]*$` and is listed in the pass's
  registry `emits`. A pass with no `emits`, or an `emits` that is not a list of
  such strings, fails its own runs and nothing else.
- `key` matches `^[A-Za-z0-9][A-Za-z0-9:._-]{0,127}$` and is unique within the
  result. It is the identity of the event: choose one that is a function of the
  event's content, not of a counter or the run.
- `data` is a JSON object, at most 32 KiB encoded, with no `project` key (the
  envelope owns `project`, always `wax`) — and it must satisfy the Bloodbank
  schema at `$WAX_BLOODBANK_SCHEMAS/bloodbank/audio/<type>.json` (default
  `~/code/33GOD/bloodbank/schemas`). Wax publishes straight to NATS and bypasses
  bb-emit's guard, so the runner IS the schema enforcement point: a violation
  fails the pass with `result_apply_failed` before the note or ledger moves, and
  a type with no schema file fails the same way — schema-first is fail-closed.
  At result time the check relaxes `required` for the fields the runner stamps
  at emission (`item_id`, `transcription_id`, `transcript`, `transcript_uri`,
  `project`); finalize re-validates the fully stamped payload and drops a
  violation with a warning and a `pass_events_dropped` count. `wax doctor`'s
  `pass event schemas` probe pre-flights every enabled pass's `emits`.

A pass cannot publish anything itself. Events are stored with the pass result in
the ledger and published by `finalize.publish_pass_events()` once the pass's own
`requires` subgraph completes (see Finalization) — no longer held hostage to the
whole plan. Events on a skipped or failed result are never published.

## Finalization

Two publication gates now exist, deliberately separate:

- **`finalize.publish_pass_events(item)`** — the subgraph gate. Every completed
  pass whose transitive `requires` are all `completed`/`skipped` at the wanted
  version gets its declared events enqueued NOW. Called by the worker right
  after `run_auto`, by `wax ep run|run-all|sweep`, and by the tray's retry —
  before, and independent of, plan completion. Correlation: the completion
  event id once one exists, the pass's command id until then (both findable in
  Candystore via `?correlationid=`).
- **`finalize(item)`** — the plan gate. Serialized per item and idempotent;
  runs after the audio is parked, from `wax ep run|run-all|sweep|retry`, from
  the tray's retry, and from the worker.

finalize() itself:

1. **Gate.** Every planned pass must be `completed` or `skipped` at the plan's
   version and definition. Otherwise nothing is written (`passes_incomplete`,
   naming the first incomplete slug in plan order).
2. **One completion per plan.** The `transcription.completed` envelope carries
   the note's final path, metadata, body (or its URI if over the transport
   limit) and every pass result (minus `body_replace` and `events`). Its id is
   `uuid5(WAX_NS, "completion:<item>:<plan_id>")`; the `completions` primary key
   makes it at-most-once per plan.
3. **Pass events.** Every `completed` pass whose result lists events and has
   not already been published by the subgraph gate is enqueued, ordered by plan
   order, then slug, then the pass's own list order. (Events the early path
   already published are a dedup no-op here; events published early precede the
   completion in the outbox, correlated on the pass's command id.) Each becomes
   a `bloodbank.audio.<entity>.<action>` envelope:
   - id `uuid5(WAX_NS, "ep-event:<item>:<slug>:<type>:<key>")`, independent of
     plan and attempt, so a re-plan, a re-run or a backfill never duplicates;
     the `pass_events` table (`event_id` primary key) records what was enqueued
     and the outbox row it became;
   - the runner stamps `item_id`, `transcription_id`, `transcript` (the note's
     basename **at emission**, i.e. after the title-slug rename) and
     `transcript_uri` into `data`; these win over anything the pass supplied;
   - `correlationid` and `causationid` are the completion's event id, and
     `ordering_key` is `transcription:<item>`;
   - envelopes are built before the transaction, and a new completion inserts
     them in the same transaction as the completion row, immediately after it,
     so the outbox (drained in id order) delivers `completed`, then the events;
   - an event that cannot be built or exceeds the envelope limit is dropped with
     a warning and counted in `pass_events_dropped`; building never raises out
     of `finalize()`.
4. **Backfill.** A completed item keeps its stored plan, so a pass registered
   later never runs on it by itself. `wax ep run <slug> <item>` runs it by
   hand; the `finalize()` that follows sees the existing completion, enqueues the
   not-yet-published events correlated to it, and returns `pass_events: N`. It
   needs the note to exist (otherwise `pass_events_reason: missing_transcript`
   and the next call retries).

`wax doctor` includes `pass events enqueued`, which warns when a finalized item
has a completed pass whose declared events are not in `pass_events` and names
the `wax ep run` that fixes it.

## Retries

`wax ep sweep` re-runs every enabled pass whose latest attempt `failed` with
`attempt < --max-attempts` (default 3), then `run_auto` for each such item
(which reruns everything not completed, in dependency order, ignoring the
bound), then `publish_pass_events` and `finalize`. `dependency_failed` rows are
exempt from the bound: the pass never ran, and the gate lifts when a DIFFERENT
pass succeeds, so they must stay sweepable even after their dependency has used
up its attempts.

The sweep is also **scheduled**: the waxd worker runs it every
`WAX_SWEEP_INTERVAL_S` (default 900s) whenever the pipeline is enabled, so a
transient provider outage self-heals instead of waiting for a human to type
anything. Both paths share `worker.sweep_failed_passes()`.

A pass that fails at the attempt bound is **exhausted**: the runner stamps
`passes.exhausted_at` and emits one `bloodbank.audio.task.exhausted` event
(schema: `bloodbank/schemas/bloodbank/audio/task.exhausted.json`) naming the
item, slug, attempt, version and final reason. It fires at most once per
(item, slug, version) — a version bump clears the receipt — and never for
`dependency_failed`. This is the pipeline's dead-letter signal; ntfy-router
routes it like any other non-muted event.

## Switching a pass off (the operator overlay)

`wax ep disable <slug>` / `wax ep enable <slug>` — or the switches on the HeyMa
window's Settings page (tray → **Settings…**, `bin/heyma`) — flip one pass for
**every** pipeline at once, transcripts and documents alike. The state lives in
`var/settings.json` (`passes.disabled`), outside git, written atomically under
`var/settings.lock`.

It is an overlay read at execution time, not a registry edit, because compiled
pipelines froze `enabled:` along with the rest of each definition: editing
passes.d would change nothing for an item governed by `transcript-standard` or
`doc-standard`. `passes.run` records a switched-off pass as `skipped` with
`reason_code: operator_disabled` (ledger row and the note's
`wax.passes.<slug>` block). A skip, not a failure: it satisfies `requires`, so
dependents still run, and finalize completes. Items it skipped stay skipped
after the pass is switched back on; redo one with `wax ep run <slug> <item>`,
which ignores the switch (`operator_toggle=False`), as naming one pass for one
item outranks a standing switch.

A switched-off pass is never silent: `wax status` prints a `passes off` line,
`wax ep list` flags the row (`operator_enabled: false` in `--json`), and the
tray tooltip names it. It does not tint the icon; it is deliberate.

## Audio-to-transcript identity

S3 audio names are never renamed after upload. Object-store "rename" is a
copy-plus-delete operation, which would invalidate the verified key and both
recovery indexes. Instead:

- transcript frontmatter records `source-sha256`, `source-s3-key`, and
  `source-s3-uri`;
- `<audio-key>.wax.json` and `.by-content/<sha256>.json` record the current
  transcript filename, vault-relative path, title, slug, summary, and link time;
- S3 object tags mirror `Transcription`, `ItemId`, `Transcript`, and
  `TitleSlug` without moving audio bytes.

The content ID remains the durable join key even if a person later renames the
note again.

## Every applied pass is a version (the transcriptions store)

Each pass run on an audio transcript is recorded in the versioned
`transcriptions` Postgres store (design of record:
`docs/TRANSCRIPTIONS-STORE.md`; summary in `WAX-DESIGN.md`, "Transcriptions
store"). A pass author does nothing to opt in; the runner does it:

- **Completed:** the runner snapshots the note right after it writes the
  note's own `wax.passes.<slug>` entry, including any `transcript.slug` rename,
  and that snapshot becomes a new version keyed `pass:<command_id>`.
- **Skipped or failed** (a `when`/`skip_when` skip, a pass-reported
  `state: skipped`, a failure, `dependency_failed`): pass history only, a
  `pass_run` row and never a version. A skip that issued no command is keyed
  `skip:<item>:<slug>:v<version>:a<attempt>`. If a pass-reported skip did change
  the note, the next completed pass or the reconcile sweep versions that content.
- **A re-run that changed nothing** (same slug, same pass version, same
  content hash) mints no version; it records `pass_run.outcome = no_change`.
  Changing only `wax.passes.*` timestamps is not a content change.
- **Frontmatter-only passes cost zero embeddings.** Chunks are embedded from
  the body text alone (`search_text`), so `frontmatter-stamp`,
  `classification` and `clipboard-copy` reuse every chunk vector. `title-slug`
  and anything else that changes `title`, `summary` or `tags` costs at most one
  doc-vector embedding.
- **`body_mutation` passes re-chunk.** A pass that changes the body
  (`body_mutation: compare-and-replace`; today `summarize` and `diarization`)
  swaps the head's chunks; only chunk texts not
  already in the embedding cache are embedded, and only after the body has
  settled (no body-mutating pass in the frozen plan is still non-terminal, or 6 h
  have passed).
- **It can never fail your pass.** Capture is a SQLite insert; projection into
  Postgres is best-effort behind a 300 s breaker, and the waxd
  `wax-transcriptions` thread drains anything left over. A store or Ollama
  outage shows as `transcripts lagging|error` in `wax status`/`wax doctor`.

Inspect the result with `wax transcripts history <item>` (every version and
pass run) and `wax transcripts show <item> --version N --raw` (that version's
exact note bytes). Documents (`doc-<sha16>@binding`) are not versioned.

## classification (v2, Jev)

`classification` stores one of four values: `monolog`, `meeting`, `phone_call`, `other`
(`wax.frontmatter.CLASSIFICATIONS`; design of record `docs/HOLOCENE-TRANSCRIPTS-TAB.md` A.1-A.7, F). It no longer
uses the chat model chain. Rules run in order and the first match wins:

| # | Rule | Result |
|---|---|---|
| 1 | empty body | `skipped` / `empty_document` |
| 2 | an existing `classification` | kept, no call (unless reclassifying, below) |
| 3 | `source-audio` named `telnyx-*` | `phone_call`, `classification-source: rule:telnyx`, no model call |
| 4 | under 15 words AND under 10 s of audio | `other` + `classification-detail: no_content`, `rule:floor` |
| 5 | Jev (`jev-1.13.0`, the ingress) | one request, two questions |

The Jev request carries `state = {recording: {source, speaker_count, duration_s, word_count}, transcript: first 6000
chars + "…" + last 2000}` and two questions: `kind` (a `choice` over `monolog`, `meeting`, `phone_call`, `household`,
`no_content`) and `is_phone` (a `noul`). The top `kind` is accepted at P >= `WAX_CLASSIFICATION_MIN_P` (0.6).
`household` and `no_content` both store `other`, with the specific label in `classification-detail`. The pass
**abstains** when P is under the threshold, or when the two questions disagree (`kind` is not `phone_call` while
`is_phone` > 0.9, or `kind` is `phone_call` while `is_phone` < 0.5): it writes NO `classification`, only
`classification-detail: unsorted`, `classification-confidence` and `classification-source`, and the note shows under
"Unsorted" in Holocene. An absent classification is not `monolog`, so diarization still runs. (An abstain on an
ordinary document, item `doc-...`, stores `other` + `unsorted` so `doc-standard` still titles it.) A transport or
malformed answer fails the pass with the `provider_*` reason code from `wax.jev`.

Frontmatter written: `classification`, `classification-detail` (`household`, `no_content`, `unsorted` or absent),
`classification-confidence` (the top probability, 3 decimals; 1.0 for a rule) and `classification-source`
(`jev-1.13.0`, `rule:telnyx` or `rule:floor`). All four are in the YAML `clobber` list so a reclassification can
refresh them. Key: HeyMa's own jev-litellm virtual key, alias `heyma-wax-classification`, $0.50/day, 120 rpm
(`WAX_JEV_API_KEY_OP`, an `op://` item-UUID reference; never project-extraction's key).

**Redoing a value (`--reclassify`).** The script itself never writes; `config/passes.d/bin/classification --reclassify
NOTE.md` prints the result it would apply, which is the dry run. `WAX_CLASSIFICATION_RECLASSIFY=1` in the environment
does the same for a runner-driven pass. A reclassify redoes a value that has no `classification-source` (v1's chat
model never wrote one) or whose source is `rule:*` / `jev-*`; any other source is a human's decision and is kept
(`--force-human` overrides). If Jev abstains on a note that already has a value, the old value stays. A finished item's
plan is frozen at v1, so redo it with `WAX_CLASSIFICATION_RECLASSIFY=1 wax ep run classification <item> --live`
(`--live` runs the live registry definition; an unfinished item is refused).

## dictionary-correction (Jev, the HeyMa custom dictionary)

Speech recognition does not know the speaker's own words, so it spells them a
new way every time: Skillix, "skill X" and "skill ex" for Skillex, "D low net"
for DeLoNET, "delo dot sh" for delo.sh. `dictionary-correction` respells them
against **`$WAX_ROOT/Dictionary.yaml`** (`~/HeyMa/Dictionary.yaml`;
`WAX_DICTIONARY` overrides), the HeyMa custom dictionary. The file is read on
every run, so an edit applies to the next transcript with no compile or
restart: the compiled pipeline freezes the pass's command and env, never the
file. Its format notes are at the top of the file. An `about` containing a
comma or a colon must be quoted.

```yaml
terms:
  Skillex:                                         # the word only
  Plane: "the ticket-board tool"                   # the word and what it is
  pjangler: [pee jangler]                          # the word and how it gets misheard
  DeLoNET: {heard: [d low net, dlonet], about: "the home lab"}
```

The pass runs in three steps.

1. **Scan** (`wax.dictionary.candidates`, deterministic). Runs of one to four
   words on one line, joined only by spaces or hyphens, are matched in this order:
   - `heard`: a listed mis-hearing.
   - `exact`: the term's own letters with the wrong case or spacing ("Delo net").
   - `case`: a case-only change to an ordinary English word ("plane", "in hindsight").
   - `fuzzy`: a sound-alike. This needs at least five letters and a spelling
     ratio of 0.82 or more (`WAX_DICTIONARY_MIN_SCORE`), or 0.9 if every word
     in the run is ordinary English.
   - `dot`: a spoken "dot" between labels that end in a TLD or file suffix
     ("delo dot sh" becomes `delo.sh`, "a dot env" becomes "a .env").
     `WAX_DICTIONARY_SPOKEN_DOT=0` turns this off.

   The scan never edits frontmatter, the `# Transcription:` header,
   `**Speaker**` labels, code, wiki links, link targets or URLs. It also never
   matches:
   - letters spelled aloud (J-A-R-A-D, "C-A-L dot D-E-L-O dot SH");
   - a correct sentence-case spelling;
   - a run that begins or ends with a function word, unless that form is
     listed ("Dami and" and "in Telephoria" keep their "and" and "in");
   - a sound-alike that ends in a number ("GoHighLevel2", "Vox CPM2") or
     crosses a spoken "dot";
   - a domain term whose suffix was not heard ("delos" is not delo.sh).

   Where readings nest, the listed or exact reading wins over a fragment inside it.
2. **Judge.** Jev decides every distinct (heard text, term) pair as one
   `noul` question. Requests are batched 40 at a time, and at most 160 pairs
   are asked per document; any beyond that are dropped and the drop is noted.
   Each request's state is `{speaker_vocabulary: {term: about},
   excerpts: {cN: up to two occurrences in context}}`, with the header and
   labels blanked. The ingress is `jev-1.13.0`, using HeyMa's own virtual key
   (alias `heyma-wax-dictionary`, $0.50/day, 120 rpm,
   `op://DeLoSecrets/sazfdn52xd3a3uyatrbo43hiei/credential`).
3. **Apply.** A candidate is accepted when its probability reaches the bar
   for its source:

   | Source | Bar | Variable |
   |---|---|---|
   | `heard` | 0.4 | `WAX_DICTIONARY_MIN_P_HEARD` |
   | `case` | 0.65 | `WAX_DICTIONARY_MIN_P_CASE` |
   | everything else | 0.5 | `WAX_DICTIONARY_MIN_P` |

   Overlapping readings are resolved with the most probable first, then the
   longer span. The corrected body comes back as a `body_replace`
   compare-and-replace intent, so an edit made while the pass ran wins.

The bars were measured on 2026-11-04. 588 candidates mined from the 944 vault
transcripts were labelled blind and then replayed through the scan's rules.
At the shipped bars the results were:

| Source | Precision |
|---|---|
| `heard` | 1.00 |
| `exact` | 0.97 |
| `case` | 0.98 |
| `fuzzy` | 0.94 |
| `dot` | 1.00 |

Recall was 0.92 overall. The edge-word, number, spelled-address and nesting
rules came from that labelling. Before them, precision was 0.92.

**Placement.** The pass is `after: [diarization]`. Diarization re-renders the
body from the timed ASR and skips a body it no longer recognises
(`human_edits`), so corrections must come after it. In `transcript-standard`
(v12), title-slug, clipboard-copy and project-extraction are ordered after this
pass, so they read the corrected text. That ordering lives in the pipeline,
not the registry, so switching the pass off never quarantines them. The YAML
declares `capabilities: [audio, document]`, but only the transcript pipeline
binds it today.

**Results.**
- Nothing to correct is a completed run with no body change and no Jev call.
- An empty note is `skipped`/`empty_document`.
- A missing or unparseable dictionary fails with `dictionary_missing` or
  `dictionary_invalid`. It never runs as if the dictionary were empty.
- A Jev failure fails with the `provider_*` reason code.
- `evidence` records the dictionary's path, sha and term count; the
  candidate, asked and dropped counts; request ids; the bars; and up to 60
  `corrections` rows (`from`, `to`, `count`, `p`, `source`, `accepted`,
  `applied`).

Only diarization's body edit marks `transcripts.diarized`. This pass's edit
leaves it alone.

**Doctor.** `wax doctor` checks two things:
- `jev api key (dictionary-correction)`: a free key lookup, covering a block
  or a spent budget.
- `custom dictionary`: the file parses, plus its term and mis-hearing counts.

**Growing it: `wax dict`.** Nobody has to hand-edit the YAML or invent
mis-hearings (code `src/wax/dictedit.py`):

```bash
wax dict add Kapture --about "the browser automation daemon"   # add a word
wax dict heard Kapture "cap sure"      # list a mis-hearing you actually saw
wax dict show Kapture                  # how it fares in the vault, now
wax dict fix Kapture [--dry-run]       # re-run the pass on notes that may misspell it
wax dict list [filter] | remove TERM [--heard FORM]
```

`add` writes one line in the file's own style (a new trailing `Added with wax
dict` section, or `--section NAME`), proves the new file loads and that only
that entry changed, replaces it atomically under `var/dictionary.lock`, and
then commits and pushes `Dictionary.yaml` alone (`--no-commit` or
`WAX_DICT_COMMIT=0` to skip). It then scans the vault for the term and reports
three numbers: how often it is already spelled right, what the pass would
already offer Jev (those need no `heard:` entry), and the **near misses**,
spans that sound close (fuzzy score 0.72 up to the pass bar) but would not be
offered. A near miss that really is the term is the only `heard:` form worth
listing, and the report prints the `wax dict heard` command for it.

The linter refuses (without `--force`) what went wrong in calibration: a
single ordinary English word, and a fragment of the term ("jangler" for
pjangler). It warns on phrases made of ordinary words ("candy bar" caught a
snack) and on forms that begin or end with a function word. A form spelled
like the term, or its plural, is reported and not written: the pass matches it
already. Collisions with another term or another term's `heard:` are errors.

`wax dict fix` runs the pass on each note the scan found: a Wax item through
`passes.run` (ledger and frontmatter as for `wax ep run`), any other note
through the manual `dictionary-only` pipeline; a note carrying another item's
id is skipped. To redo one finished item by hand:

```bash
wax ep run dictionary-correction <item>
```

To preview without writing, run the script directly; it prints the result it
would apply:

```bash
config/passes.d/bin/dictionary-correction NOTE.md
```

## project-extraction and ticketable

Two passes turn a transcript into pjangler-attributed tickets. Their YAMLs and
executables are `config/passes.d/{project-extraction,ticketable}.yaml` and
`passes.d/bin/`; both use `clobber: []`.

| Pass | Owns | How |
|---|---|---|
| `project-extraction` | `project-ids` (pjangler ids, most probable first; `[]` = ran, none) and `projects` (names, index-aligned) | Candidates come from the pjangler registry (`GET $PJ_REGISTRY_URL/v1/registry`, default `http://127.0.0.1:8764`) plus the spoken forms and one-line descriptions in `config/project-aliases.yaml`, which fills the registry's empty descriptions. Decided by TypeSafe's Jev (`jev-1.13.0`, through the fleet Jev ingress): one `noul` question per project in a single request, a project is kept when P(true) is at least `WAX_PROJECT_MIN_P` (0.6), or `WAX_PROJECT_MIN_P_LONG` (0.75) for transcripts over 30K characters, where scores saturate. |
| `domain-extraction` | `domain-ids` (pjangler DOMAIN ids, most probable first; `[]` = ran, none) and `domains` (names, index-aligned). Never a bare `domain` key | Sibling of `project-extraction` (shared core `src/wax/noul_extraction.py`: same per-candidate `noul` scoring, thresholds 0.6 / 0.75 over 30K chars, windowing, preserve-existing, skip-empty, fail-loud). A *domain* is a registered repo with a bound portable specialist (product, marketing, 3d-art) instead of a PM; candidates are the registry's top-level `domains` map (`id`, `name`, `domain.about`, `domain.aliases`), read by `pjregistry.domain_candidates`. With no domain registered (map absent or empty) it skips as `no_domains`. Evidence adds `classifier: "domain-extraction:v1"` and `declared_for_projects`: the candidate domains declared (through `domain.projects` edges) for the note's existing `project-ids`; informational in v1, never a boost or a gate. Own Jev key `heyma-wax-domain-extraction` ($0.50/day). Ordered after `project-extraction` in `transcript-standard` and `doc-standard`. Existing non-empty `domain-ids` are kept. Thresholds: `WAX_DOMAIN_MIN_P`, `WAX_DOMAIN_MIN_P_LONG`. |
| `ticketable` | `ticketable`: a list of `{project_id, description, transcript}`; `[]` = ran, none | `requires: [title-slug, project-extraction]`, so `transcript` is the final filename. Extracted through the same eight-member model chain as `title-slug` (`automaticai/auto/fast` -> personal GLM -> metered DeepSeek -> `cf-delonet/glm-4.7-flash` -> `mistral-allowance/mistral-small` -> `automaticai/free`) (`WAX_TICKETS_MODEL` / `WAX_TICKETS_MODEL_FALLBACKS`, the `heyma-wax-inference` token) with a strict JSON schema whose `project_id` is an enum of the note's `project-ids`. Declares `emits: [intake.detected]` and returns one event per distinct ticket, keyed by a hash of `(project_id, description)`; the event's `intake_id` is `<item>:<first 12 hex of that key>`. If the note has no `project-ids` it reports `skipped` / `no_project`. |

The runner publishes each ticket as `bloodbank.audio.intake.detected` after
`transcription.completed` (schema:
`bloodbank/schemas/bloodbank/audio/intake.detected.json`); n8n relays it to the
ntfy `audio` topic, and the project's PM triages it (`repo.intake.triaged`
closes the loop through `data.intake_id`).

**Jev goes through the fleet's Jev ingress, not the AutomaticAI gateway.** The
gateway has no decisions route. `project-extraction` posts to
`https://jev.delo.sh/typesafe/v1/systemone` (`WAX_JEV_URL`): the jev-litellm
LiteLLM proxy (`~/docker/stacks/ai/jev-litellm`), which forwards to TypeSafe's
System One API with the TypeSafe credential injected server-side. HeyMa holds
its own LiteLLM **virtual** key there (`WAX_JEV_API_KEY_OP`, an `op://`
reference; alias `heyma-wax-project-extraction`, $1/day budget, 120 rpm).
Never give the pass the ingress master key or the raw TypeSafe key, never
route the ticket model through the Jev key, and never route the Jev call
through the gateway token.

The model is pinned to `jev-1.13.0` (`WAX_JEV_MODEL`) because the thresholds
above were measured on 1.13; `jev-latest` resolved to `jev-1.14.0` on the
ingress on 2026-10-22. OpenRouter's `typesafe/jev-1.13` spelling 400s on System
One. The wire shape is OpenRouter's old `alpha/decisions` shape minus the body
`id` and `usage.cost`: the request id comes from the `x-typesafe-request-id`
response header, and the result's `evidence.cost` is `null` (with
`evidence.input_tokens` recorded) because the cost is the ingress's to meter.
Read it from LiteLLM's spend log:

```bash
docker exec jev-litellm-postgres psql -U litellm -d litellm -c \
  "select \"startTime\", model, spend, prompt_tokens from \"LiteLLM_SpendLogs\"
   where metadata->>'user_api_key_alias' = 'heyma-wax-project-extraction'
   order by \"startTime\" desc limit 20;"
```

Until 2026-10-22 the pass called OpenRouter's `alpha/decisions` proxy directly;
that account ran out of credits on 2026-10-21. It was re-calibrated on the ingress
and **enabled on 2026-10-29** (`enabled: true`, `auto: true`; design
`HOLOCENE-TRANSCRIPTS-TAB.md` F.11), and joined `transcript-standard` and
`doc-standard` as the independent `Projects` node. To try it without touching a
note, run the executable directly: it only prints the result it would apply.

```bash
components/wax/config/passes.d/bin/project-extraction ~/d/Transcripts/<note>.md
```

Re-running: a non-empty existing value (human or earlier run) is kept and
reused without a provider call. To redo one, clear the key in the note, then
`wax ep run project-extraction <item>` (and `ticketable` after it). Events keep
their keys, so an unchanged ticket is never published twice; a changed ticket
has a new content hash and is published as a new intake.

`wax doctor` probes what these passes cannot work without: `pjangler registry`
(reachable, and HeyMa's frozen id `transcription-queue` is registered; when it
is not, register it with `POST /v1/index` and the repo's `.project.json`, never
`pj init --apply`, which rewrites the manifest and the `heyma-pm` agent key),
`jev ingress` (the URL is the ingress, the model is not OpenRouter's spelling,
and the TypeSafe pass-through answers), `jev api key` (a virtual key, not
blocked, budget left; both probe free endpoints; project-extraction's key only,
classification's `heyma-wax-classification` key is not probed), and `pass events enqueued`.

## call-metadata

`config/passes.d/call-metadata.yaml`, no model. For a phone-call recording it joins the
item's original file name to the Wax call log (`src/wax/calls.py`) and stamps, absent when
unknown and never null: `call-direction`, `call-outcome`, `call-remote-number`,
`call-remote-name`, `call-line`, `call-forwarded-from`, `call-forward-reason`,
`call-started`, `call-answered`, `call-ended` (vault-local offsets), `call-talk-seconds`,
`call-session-id`, `call-leg-id`, `call-source`. All fourteen are in `clobber`, so a
re-run follows the call log.

The join, by name shape:

| file | key |
|---|---|
| `telnyx-<date>-<leg>-<epoch>[-<sha256>].mp3` (S3 intake, `wax calls backfill`) | the recording's `call_leg_id`, else the CDR leg, else a leg seen in a webhook event |
| `telnyx-vm-<date>-<session>-<epoch>.wav` (voicemail) | the `call_session_id` in the name |
| `rec_<profile>_[<name>_]<digits>@yymmdd_hhmmss.*` (retired Groundwire) | remote number and local start within ±5 s, an answered leg first |

Anything else ends `skipped`/`not_a_call`. A legless trunk recording links only through `calls.twin_of`: exactly one other trunk recording within an actual 2 seconds (fractional seconds included) and 1 second of duration, with call legs and a call row. Its own leg's CDR always takes precedence even when its recording session differs. The returned twin call includes `duplicate_of_call_session_id`; the worker parks a new counterpart before note creation only when the other recording already has an on-disk, unpruned note. If the other is undelivered, failed, pending, pruned or missing its note, the incoming twin may publish the sole note and the later counterpart is parked (see [the calls route](../../../skills/heyma/references/calls.md)). An unmatched or ambiguous recording gets no arbitrary call. An unknown call is fetched once from the Telnyx
API before the pass fails with `call_not_found`; an API failure is `telnyx_auth_failed`,
`telnyx_http_error` or `telnyx_unreachable`. The same join names the two channels of a
dual-channel Telnyx call (`calls.channel_parties`: outbound ch0 is Me, inbound ch0 is the
caller) for channel-separated transcription.

## voice-id (TitaNet, the voice registry)

Fingerprints every speaker with NeMo TitaNet-large on CUDA (in
`.venv-diarization`), matches the voice registry (`voices`,
`voice_exemplars`, `voice_sightings` in `var/wax.db`; one note per voice in
`~/d/Voices`), renames a known voice's generic `Speaker N` turns
(`compare-and-replace`) and lists the voices heard in `voices:`. A stranger
with enough clean speech is registered with an empty `name:` and a clip, and
the operator is notified to name it. A call's channel A is the owner
(`WAX_VOICE_OWNER`) and a contact-named far channel is that contact, by
construction. A speaker the voice leaves uncertain (or would register) is
named from the transcript when Jev's context and the voice's likelihood ratio
agree (`voice_context`, verdict `context`; never registers or learns). It is
the one pass that writes state of its own outside the runner: the three `voice*` tables and `~/d/Voices`. Calibration, thresholds and
`wax voices`: `skills/heyma/references/passes/voice-id.md`.

## summarize and the untitled-standard pipeline

`summarize` (`config/passes.d/summarize.yaml`, `passes.d/bin/summarize`) gives a
Markdown document a grounded summary in two places at once: the short `summary`
frontmatter field (1-3 sentences) and a `## Summary` section of 3-6 bullets
prepended to the body. It is `capabilities: [document]` only (an audio
transcript gets its summary from `title-slug`), `auto: false`, `requires: []`,
`clobber: []`, version 1.

| | |
|---|---|
| Model | The same gateway, token and eight-member chain as `title-slug`, under `WAX_SUMMARY_*` (`API_BASE`, `MODEL`, `MODEL_FALLBACKS`, `API_KEY_OP`, `REQUEST_TIMEOUT_S`). Strict JSON schema `{summary, bullets}`; `max_tokens` 1024; `timeout_s: 510`. A catalog preflight skips members the token cannot see. No Anthropic model, by operator order. |
| Body edit | `body_mutation: compare-and-replace`. The result carries `body_replace: {sha256, text}` where `sha256` is the digest of the body exactly as `frontmatter.read` splits it (what the runner recomputes) and `text` is `## Summary\n\n- b1\n- b2\n\n` followed by that body. If the body changed while the pass ran, the runner refuses the replacement and the pass fails rather than overwrite a human edit. |
| Idempotent | A Summary heading among the first five non-blank lines of the body means no `body_replace`; the heading plus an existing `summary` field means no model call at all. An existing `summary` is kept, never replaced. Unparseable frontmatter gets the field but no section (it would land above the broken block); `evidence.body` says why. |
| Empty | A whitespace-only body is `skipped` / `empty_document`, not a failure. |
| Long documents | At most the first 22,000 and last 10,000 characters are sent (`evidence.truncated`, plus a stderr note); the digest still covers the whole body. Frontmatter is never sent. |

`config/pipelines.d/untitled-standard.yaml` chains it: `trigger: manual` with
no folders (nothing scans it; invoke it by name), `failure_policy: halt`, passes
`summarize` then `title-slug` with `requires: [summarize]`. `title-slug` keeps
the summary this pass wrote and only produces the title and slug. A document
run never renames, so renaming the note to `<title-slug>.md` is the caller's
job (the nightly untitled sweep). `halt` is deliberate: a title with no summary
behind it is not wanted, so a failed `summarize` stops the run and the note
keeps its name; a skipped one (empty body) does not.

```bash
wax pipeline compile untitled-standard    # NOT bare `compile`: see below
wax documents run untitled-standard ~/d/Inbox/Untitled.md
```

Compile it by name. A bare `wax pipeline compile` compiles every authored YAML,
including `doc-standard.yaml`, and the live `doc-standard` is n8n-sourced: the
YAML would replace it. The `n8n-nodes-heyma` package generates a `Wax Pass ·
Summarize` node from the registry (`npm run nodes:passes`).

## Document runs

The same runner also enriches **plain Markdown documents** — no audio item, no
`transcripts` row, no rename. A document is content-addressed at first sight:
`doc_id = "doc-" + sha256(file bytes)[:16]`, tracked **per folder binding** in
the `documents` ledger table. The same bytes under a second binding are a
second registration (overlapping pipelines keep separate outcomes); the same
bytes at a new path within one binding are the same document (a scan
re-claims nothing).

Identity survives Wax's own writes: a run's frontmatter output changes the
file hash, so every run records the post-run hash as `current_sha256` on the
same row — the next scan sees its own write as known content, never as a new
arrival. A **human** edit after processing is new CONTENT but not a new
ARRIVAL: the path is already known, so scans leave it alone — `wax documents
run <pipeline> <file>` is the explicit path for edits, registering the edited
bytes as a new document under its own identity (no-clobber frontmatter rules
still protect human values). A retried failure adopts the failed row's
identity instead of minting a fresh `doc_id`, and only while the bytes still
match what failed — a human change supersedes the retry, it is never
consumed silently.

Pass rows key on the binding-scoped key `doc-<sha16>[@<binding-id>]`, so
gating, attempts and outcome tallies behave exactly like audio.

Differences from an audio run, all enforced in `passes.run()`:

- the pass must declare `capabilities: [document]` (with or without `audio`);
  otherwise it records `skipped` / `inapplicable_capability` and satisfies
  ordering exactly like any other skip — a dependency gated on an
  inapplicable pass RUNS, it is never silently dropped;
- the note is the document itself; there is no `transcripts` provenance block,
  no `transcript.slug` rename, and `md_for()` falls back to the document path
  for `{md_path}` placeholders;
- `events` are **rejected**: a document run returns `result_apply_failed` if a
  result declares events. Document enrichment proposes frontmatter (and, with
  `body_mutation`, body edits) only; anything that should become a Bloodbank
  fact waits for the audio flow or an explicit n8n workflow.

The durable receipt is per **(binding, document, pipeline, compiled
definition)** in `document_receipts`: a completed receipt makes a duplicate
arrival a no-op; a `failed`/`halted` receipt counts attempts and
dead-letters at `WAX_DOCUMENT_MAX_ATTEMPTS` (default 3) with `exhausted_at`,
after which scans stop retrying it (visible in the catalog — recent runs
carry the `reason_code` only, never the stored error detail, which can embed
secrets). An exhausted arrival is re-armed explicitly, without ledger
surgery: `wax documents retry [<pipeline>] [--doc <doc-id>]` clears
`exhausted_at` and resets the attempt budget, and the next scan (or an
explicit `wax documents scan <pipeline>`) retries it.

Per-document exclusion is a real **cross-process `flock`** under
`var/doc-locks/` held for the whole run: a live holder cannot be stolen —
not by a timer, not by a concurrent scan or CLI run — and a crashed holder
releases it with its process (no staleness window). The DB `processing`
state is the *visible* progress marker, claimed only under the lock; a
stale `processing` row (crash mid-run) is re-claimed by the next run that
holds the lock, and a scan only adopts a `processing` retry candidate when
its run lock is actually free (probed, not guessed from timestamps).

## Safe discovery: `wax catalog`

`wax catalog --json` is the one read Holocene (and n8n's loadOptions) consume.
It is a safe projection by construction: every registered pass with its
purpose, `capabilities`, availability **and why** (`available`, `disabled`,
`placeholder`, `quarantined`, `unparseable`), run conditions, dependency edges,
declared emissions, and a bounded outcome tally per state (`completed`,
`failed`, `skipped`, `running`, `exhausted`, `stale` — counts at the current
version, older versions folded into `stale`). Pipelines (below) appear with
authored/compiled identity, drift, the **frozen compiled graph** (nodes with
their authored n8n names, conditions, per-node registry drift; the stored edge
list, never re-derived from the live registry), bindings with scan timing,
bounded `recent_runs` from the durable receipts, and a `worker` freshness
block (heartbeat age, pipeline-enabled state, document scan cadence) that
distinguishes *live*, *healthy idle* and *worker down*. The Never list is
enforced by an allowlist in `src/wax/catalog.py`: no `env`, no command argv,
no result bodies, no stderr — a key added to the catalog is a key a hosted
surface may display, so additions are deliberate.

## Pipelines

A pipeline is an **authored graph** compiled into an immutable, versioned
definition. Author YAML lives in `config/pipelines.d/<name>.yaml`:

```yaml
name: doc-standard
description: Document enrichment standard
trigger: documents          # transcription | documents | manual
enabled: false
failure_policy: independent # independent | halt
folders: [/home/delorenj/d/Inbox/Wax]
passes: [classification, title-slug]
```

A pass entry may also be an object with per-node graph authoring:
`{slug: title-slug, when: [...], requires: [classification], after: [...]}` —
the same mapping an n8n import produces.

**The compiled definition is frozen and is the only thing that executes.**
Each node carries the full runnable pass definition as it stood at compile
time (command, env, edges, conditions, capabilities, version) and the edge
list is stored, not re-derived. A registry edit therefore changes nothing
until an explicit recompile; `registry_drift` in the catalog names exactly
which frozen nodes no longer match the registry.

- **Compile is explicit**: `wax pipeline compile [names…]` (no args = all
  authored). The compiled definition and its sha256 `definition_id` are stored
  in the `pipelines` table; `version` increments when the definition changes.
  Nothing recompiles on its own — `wax pipeline list` reports `drift`
  (authored ≠ compiled) until a human or n8n compiles, and drift is a visible
  badge in Holocene, never an error.
- A `requires` edge naming a pass **outside the graph is a compile error** —
  a missing required dependency is never silently dropped. `after` edges may
  leave the graph (vacuously satisfied) and are recorded as `after_external`.
  Cycles, duplicate passes, unknown slugs and non-automatic passes in a
  `transcription` pipeline are all loud compile failures.
- With exactly one compiled **and enabled** `trigger: transcription` pipeline,
  new audio plans are minted from its frozen definition
  (`pipelines.transcription_authority()`); with none, the legacy
  live-registry plan stands; with more than one, the choice is refused and
  recorded (`ambiguous_transcription_authority`) before falling back — an
  ambiguous graph is never fabricated as the active one. A minted plan
  NEVER migrates — completed or not: an item finishes (or is retried) under
  the graph it was given, because its attempts, exhaustion receipts and
  halt policy all hang off that plan. New items get the new graph; moving
  an unfinished item onto a changed authority is an explicit operator
  decision, never a scan side effect.
- `failure_policy: halt` stops a document run at the first failed node;
  `independent` runs siblings anyway. Either way the run is recorded and only a
  fully-terminal run writes the completed receipt — a failed pass stays
  retryable, and completed passes replay as no-ops on re-run.

## Authoring in n8n: `wax pipeline import`

An exported n8n workflow JSON is a second authoring source — nothing more:

```
wax pipeline import <export.json> [--name slug]
```

- the **Wax Pipeline** wrapper node supplies trigger / folders / failure
  policy / enabled / description;
- **Wax Pass** nodes (the per-pass node types generated from
  `WaxPassNodeBase`, or the generic Wax Enrichment Pass) are the graph nodes,
  with optional `when` / `skipWhen` JSON conditions;
- a **`main`** connection is a continue edge (`after`, ordering only); a
  **`requirement`** connection is a gated edge (`requires`);
- sticky notes are annotations; everything else — native triggers, actions,
  dynamic (`=`-prefixed) parameters, unknown connection types, cycles,
  duplicate passes — is **rejected loudly**. An exported schedule trigger is
  rejected by construction, so n8n can never become a second scheduler.

Import compiles the frozen definition exactly like YAML authoring and stores
the source identity (`n8n`, workflow name, export hash). Re-importing a
changed export is the explicit adopt; `drift` for an n8n-sourced pipeline
reports the workflow identity (authored content lives in n8n, which Wax
cannot read), and `registry_drift` still reports frozen-vs-registry movement.

## Document folder bindings

A binding (`documents` trigger) is **new-arrivals-only**:

- the first scan of an **existing** folder seeds it by registering every
  document already there **without processing** (state `seeded`); a missing
  folder is reported `folder_missing` and never claims to be seeded — the day
  it appears, it seeds then. An **unreadable** file is a `seed_error`: the
  binding stays unseeded and the next scan retries the seed, because claiming
  a folder seeded when a file could not even be hashed is how history goes
  quietly uncovered. Covering seeded history needs an explicit
  `wax documents backfill <pipeline>`.
- **Arrival is a PATH question, not a content question**: a file whose path
  the binding already knows is never an arrival, whatever its bytes. Human
  edits to notes Wax has already seen are deliberately not auto-processed —
  `wax documents run <pipeline> <file>` is the explicit path for edits. A
  genuinely new path whose content the binding already ran (a move) is not
  an arrival either; only new paths with content this binding has never
  processed are picked up.
- The worker scans bindings on its own cadence
  (`WAX_DOCUMENT_SCAN_INTERVAL_S`, default 120s, gated on
  `wax pipeline enable`): a file dropped into a bound folder processes
  without anyone typing a scan, and **failed arrivals retry each scan** until
  they recover or exhaust their attempt budget. The scan is bounded,
  lock-guarded (the per-document flock above) and **isolated per document**:
  one document raising mid-scan is reported as an error result and never
  stops its siblings. The worker's unnamed scan also respects a compiled
  pipeline's `enabled: false` (refused) — while **naming the pipeline**
  (`wax documents scan <pipeline>`) is an explicit operator action that runs
  the compiled graph even while disabled: the toggle gates automatic pickup,
  not a human invoking the pipeline.
- `wax documents list --binding B --state pending|seeded|processed|failed`,
  `wax pipeline bindings`, and the catalog all report binding state: folder
  existence, document counts by state, exhaustion counts, last scan time, and
  the worker heartbeat that says whether anyone is scanning at all.
- `wax documents run <pipeline> <file> [--binding B]` is the explicit manual
  executor; without `--binding` it defers to any binding that already
  completed the same content at the same definition (a duplicate drop is a
  no-op), while bindings never suppress one another.
