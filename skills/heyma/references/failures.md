# Failures: `wax failures`, HEYMA tickets and reason codes by shape

Wax degrades by **recording**, not by crashing: a failed pass, an exhausted
document receipt, a failed item or a stale outbox row sits in `var/wax.db`
where `wax status` counts it and nobody reads it. `wax failures` turns those
into fleet work. It is a deterministic collector over the ledger (no LLM, no
network) plus a sweep that files each recurring failure as **one** urgent ticket
on the HEYMA board through `px`. Verified against
`components/wax/src/wax/failures.py` on 2026-11-05.

## Commands

```
wax failures [list] [--since 7d] [--grace 1h]      # read-only: signatures and their tickets
wax failures sweep [--since 7d] [--grace 1h] [--max 5] [--dry-run]
mise run wax:failures                              # the mise wrapper
```

| Option | Default | Meaning |
|---|---|---|
| `--since` | 7d | Look-back window (`30m`, `1h`, `7d`, `2w`, or bare seconds). |
| `--grace` | 1h | A non-final failure becomes ticket-worthy only after failing this long. waxd sweeps passes every 900 s and scans documents every 120 s, so a failure standing for an hour will not heal itself. |
| `--max` | 5 | New tickets per sweep. What the cap leaves is returned in `capped`, never dropped silently. |
| `--dry-run` | off | Writes nothing and takes no lock; shows the ticket body it would file. |

**It is not scheduled** (`AGENTS.md` says so, and there is no Candybar manifest:
only `wax-calls-sync` exists under `components/wax/deploy/candybar/`). Nothing
files a ticket unless someone runs the sweep. Any recurring schedule must be a
Candybar manifest, not a timer, cron or Hermes job.

## What counts

The collector reads through the definitions Wax already has, in eight kinds:

| Kind | Source | Ticket-worthy reasons | Re-run recipe (`_RERUN_RULE`) |
|---|---|---|---|
| `pass` | failed `passes` rows | the pass's `reason_code`, at the current version, exhausted or past the grace | audio: `wax ep run <slug> <item>`; document: `wax documents run <pipeline> <note>` |
| `document` | failed `document_receipts` with a failed document and no failed pass row to blame | pipeline-level faults (a run crash, a halt) | `wax documents retry <pipeline> --doc <doc_id>` then `wax documents scan <pipeline>` |
| `item` | items `failed`, `suspect` or `source_missing` | the transition `cause_code` | `wax retry <item_id>`; `wax skip <item_id>` parks it (audio kept in `skipped/`); for `source_missing` the recipe is to put the same file back in `inbox/` (the row revives) or `wax skip <id>` to acknowledge the loss. Doctor's `failed items` probe lists the same rows that are still in the inbox (`hints.in_inbox`), so `wax doctor`, `wax status` and this list name the same items; this list also keeps history whose audio is gone |
| `recording` | the call log | `fetch_error`, `voicemail_unfetched`, `recording_undelivered` (a trunk recording ≥ 3 s with no item; added 2026-11-09 after the paused-intake outage) | `wax calls sync --since 2d`; for `recording_undelivered`: `candybar resume telnyx-s3-intake` (object in S3) or the next `wax-calls-sync` beat, which backfills it (no object; `wax calls backfill` to retry now) |
| `outbox` | unpublished event rows | `outbox_stale` | `wax events drain` |
| `snapshot` | transcriptions-store queue | `snapshot_rejected`, `projection_failed` | `wax transcripts sync` |
| `hygiene` | document-hygiene sweeps | `sweep_error` | `wax documents sweep-empty` or `sweep-untitled` |
| `worker` | inbox machine `error` | `worker_exception` always; `stranded_work` only past the grace | the queue draining again |

Never ticket-worthy: `dependency_failed` (its upstream gets the ticket),
`voicemail_empty` (a caller hung up at the beep, final, never retried), call
outcomes such as `CALL_REJECTED` (a person's choice), documents that were
superseded, trashed or vanished, transcripts pruned by `wax transcripts prune`
(`transcripts.pruned_at`), items the junk gate skipped (`skipped`, cause `junk_*`), passes that are switched off (registry or
operator), and failures at a version older than the registry's.

A **signature** folds failures by `(kind, slug, reason_code)`; its fingerprint is
`sha256("kind|slug|reason")[:12]`. One signature is one ticket however many
items it affects (up to 20 subjects are listed).

## What the sweep does

| Ledger row (`failure_tickets`, created lazily by the sweep, never by waxd) | Action |
|---|---|
| none | create the ticket (Todo, urgent, labels `bug,wax-failure`) with marker `wax-failure:<fp>.<gen>` in the body |
| `uncertain` (an earlier create failed or timed out) | create again with the **same** marker, so `px` adopts the ticket if it exists |
| `filed`, no new subjects | nothing, no `px` call |
| `filed`, new subjects | `px show`; if open, comment the new subjects; if closed or deleted, file `generation + 1` with a regression note |

A real sweep holds `var/failures-sweep.lock`; a second one does nothing and
says `locked`. A `px` failure never raises: the row stays `uncertain` with
`last_error` and the sweep moves on. The ticket body points the triage agent at
`skills/heyma/subskills/doctor/SUBSKILL.md` (constant `failures.DOCTOR_SKILL`,
checked by `components/wax/tests/skill_hub_test.py`, so moving the doctor
sub-skill fails the suite) and at the re-run recipe. The board's own lanes do
the rest: `heyma-pm` grooms it, a delegated worker fixes it. HEYMA-12
("[wax] pass call-metadata: call_not_found (1 affected)", 2026-11-05) is the
first ticket this produced; see the
[incident log](../subskills/doctor/references/incident-log.md).

## Live state, 2026-11-05

`wax failures` reports 0 signatures in 1w. The doctor board's
`no-recent-pass-failures` check still shows two `title-slug` rows (document runs
`doc-dfdc82fe4e248c41` and `doc-788597991e1603ea`, `provider_bad_response` and
`provider_rate_limited`, attempt 1 on 2026-11-04). **Unexplained:** by the rules
above they look ticket-worthy after the grace, yet the collector does not
surface them. Treat the doctor board as the broader view and read
`sqlite3 -readonly var/wax.db "SELECT ... FROM passes WHERE state NOT IN
('completed','skipped')"` when the two disagree. (Raw rows are the ground truth;
a zero from `wax failures` is a statement about tickets, not about health.)

## Failed-item disposition

`wax doctor`'s `failed items` probe, `wax status` and `wax failures` all read one
predicate (`ledger.failed_inbox_items()`), so the rows in the probe's detail are
the items to work. One item at a time:

1. **Read the evidence, not the column.** `wax queue --json` gives the item's
   `state` and transition `cause_code` with evidence (for `asr_empty_output`, the
   measured mean/max dB). The transcriber's own output is in
   `var/logs/<item>/transcription*.log` and `rejected*.md`. An empty
   `items.audio_gain_db` means the quiet-speech boost never ran on that item.
2. **Measure the audio before choosing a disposition.**
   `ffmpeg -hide_banner -i <file> -af "silencedetect=n=-45dB:d=0.4,volumedetect" -vn -f null - 2>&1 | grep -E 'silence_|mean_volume|max_volume'`.
   A `silence_start`/`silence_end` pair bracketing a fraction of a second is a
   transient (a click, tap or keyboard thock), not speech; no silence at all on a
   10 s file is continuous sound. Speech at the expected level would have been
   transcribed; audio above the silent thresholds that whisper still returns zero
   segments for is non-speech.
3. **Retry, then read the result.** `wax retry <item_id>` requeues the item to
   `state: pending`; it is asynchronous — waxd does the work, so poll
   `wax queue --json` (30 s is enough for a short recording) for the new state.
   Whisper is deterministic over the same bytes: a retry that lands back in
   `failed` with the same `cause_code` is the final answer, not a reason to retry
   again. `wax retry --all` retries every failed or suspect item at once; per-item
   retry is what keeps each outcome attributable.
4. **Dispose explicitly.** `wax skip <item_id>` parks the item: the audio moves to
   `skipped/` and is never deleted (it warns when the item has no verified S3
   backup — check the archive probe if it does). Skipping is the authorized
   disposition for a recording that carries no transcribable speech; never delete
   audio to clear a probe.
5. **Verify the specific probe, not the exit code.** `wax doctor --json`, then
   read `probes[]` for `probe == "failed items"`. `wax doctor` exits 2 for *any*
   failing probe (other probes such as pass failures or call-recording delivery
   belong to their own tickets), so an exit 2 with `failed items` at `pass` is a
   pass for this scope. A pass detail of "N older failed row(s) have no audio in
   the inbox (history)" is a pass: those rows have no audio in the inbox and are
   listed by `wax failures` as history, not as items to work.
6. **Hand back** with the disposition per item: id, file name, what the audio
   contains, the retry result and the skip, and the probe's new status.

## Reason codes by shape

A failure's `reason_code` usually tells you which of the three shapes it is.
Full code tables are in
[reason codes](../subskills/doctor/references/reason-codes.md); the shapes are in
[the doctor procedure](../subskills/doctor/SUBSKILL.md).

| Shape | Typical codes | Why |
|---|---|---|
| 1. An observer guessing at something it does not own | `call_not_found`, `uninstructed_exit`, `stranded_work`, `source_changed`, `s3_reverify_failed` | Something inferred state instead of asking the owner. Fix the inference. |
| 2. The code that ran was not the code that was edited | `passes_incomplete` after a manual run, `nonzero_exit` with an import error, `anthropic_model_served`, `diarization_failed` from a missing runtime, `transcribe_failed` from a drifted shim | A drifted path, a frozen plan or a stale checkout. Check `same-checkout` and `wax ep replan`. |
| 3. A sub-stage degrading to an empty value with no path to a human | `provider_bad_response`, `missing_model` (skipped), `empty_transcript`, `human_edits`, `diarized: false` | The failure is real but quiet. This is the class `wax failures` exists to surface. |

Rules of thumb:

- A new code that does not fit any shape is a fourth shape; write it in the
  incident log.
- A transient provider code (`provider_rate_limited`, `timeout`) at attempt 1 is
  usually the sweep's job (`WAX_SWEEP_INTERVAL_S`, 900 s). It becomes a ticket
  only after the grace or on exhaustion.
- An exhausted pass emits `bloodbank.audio.task.exhausted` and is final at once;
  re-arm it with `wax ep run <slug> <item>`.
- Never ticket a symptom the doctor can explain: run `doctor.sh` first and put
  its first failing layer in the ticket.
