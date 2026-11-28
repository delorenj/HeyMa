# Phone calls, voicemail, and the call log

Telnyx (+12154498437, the "DeLoNET SIP" credential connection) is the only source of call audio; the Verizon cell forwards to it. Groundwire recording and the Syncthing `telephony` folder were retired 2026-11-03. Wax owns call identity in `var/wax.db` (`calls`, `call_legs`, `call_recordings`, `call_events`); the code is `components/wax/src/wax/calls.py`. Two idempotent writers feed it:

- **Push:** Telnyx webhook → n8n workflow `9BkQCtKxdEtPWLAn` ("On Telnyx DeLoSIP Event") → the Wax Calls node (`n8n-nodes-heyma.waxCalls`) → `wax calls event` with the event JSON on stdin.
- **Pull:** `wax calls sync`, every 10 minutes via Candybar job `wax-calls-sync` (`*/10 * * * *`, id `01a1a365-819d-72ec-b518-f8de3976dead`, enabled, created 2026-11-03; ~300 invocations, 1 failure as of 2026-11-05).

The `calls` row is always recomputed by `derive()` from legs, recordings and events; nothing patches it in place.

## Telephony page and shadow rules

See [telephony](telephony.md) for the native page, `wax --json calls telephony`, local ringer and the default-off/shadow component. Shadow **would-block is not blocked**: it never changes Telnyx routing, normal recording or Wax audio processing. The existing direct SIP route is unchanged; pre-ring rejection requires a later explicitly approved cutover.

## The CLI

| Command | What it does |
|---|---|
| `wax calls sync [--since 2d] [--no-fetch]` | Pull CDRs, recordings and webhook deliveries from the Telnyx API; derives sessions; fetches pending voicemails unless `--no-fetch`. `--since` accepts `2d`/`6h`/`90m`/ISO. Moves `meta.calls.last_sync`. Never announces. |
| `wax calls event [--file F] [--no-fetch]` | Ingest one Telnyx webhook event (JSON on stdin; exits 2 with `error: stdin is not JSON` on bad input). Announces a newly settled call exactly once. |
| `wax calls list [--limit N] [--outcome O]` | Recent calls. Outcomes: `answered`, `voicemail`, `missed`, `declined`, `no_answer`, `failed`. Excludes RecordVerb second copies. |
| `wax calls show <ref>` | One call by session id, leg id, item id, or file name. |
| `wax calls backfill [--dry-run] [--min-seconds 3]` | Fetch trunk recordings that predate custom S3 storage (attached 2026-10-15T21:18Z): rows with no `object_name` and no `file_name`. Fetches the presigned URL from `GET /recordings/<id>` and writes `inbox/telnyx-<day>-<leg>-<epoch>.mp3`. Skips stubs under `--min-seconds`. |
| `wax calls relabel [--apply] [--item ID]` | For per-channel call notes whose party now has a contact name: renames channel B's turn heads (and a fallback `Channel A` to `Me`), sets `call-remote-name`, rewrites asr.json `channel_labels`/segment labels and carries voice sightings over. Only turn heads change; a hand-edited label is skipped (`label_not_in_note`). Dry run unless `--apply`. |

Errors print `error: ... (<code>)` and exit 2. API codes: `no_api_key`, `telnyx_auth_failed` (401/403), `telnyx_http_error`, `telnyx_unreachable`, `telnyx_bad_response`, `not_an_event`.

## Config

| Knob | Default |
|---|---|
| `WAX_CONTACTS`, `WAX_CONTACTS_VAULT`, `WAX_CONTACTS_TTL_S` | `1password` (`off` disables; the source label of the contact directory), `DeLoSecrets`, `900` |
| `WAX_TELNYX_API` | `https://api.telnyx.com/v2` |
| `WAX_TELNYX_API_KEY_OP` | `op://DeLoSecrets/74k7nz3xkryqns4lpf65a323ue/credential` |
| `WAX_TELNYX_LINE`, `WAX_TELNYX_CELL`, `WAX_CALLS_ME` | the DID, the Verizon cell, "Me" |
| `WAX_TELNYX_VOICEMAIL_HOSTS` | `voice-mail-prod.s3.us-east-1.amazonaws.com` (https-only allowlist) |

Note (2026-11-05): the `74k7nz3x…` item above is the working key — the 18:00 sync succeeded with no override. An older memory claiming it was truncated and 401ing (with a fallback at item `32l3qtxf…`) is stale.

## The schedule

`wax-calls-sync.service` (template `components/wax/deploy/systemd/user/wax-calls-sync.service`) is a static oneshot — **no `.timer`, by design**; Candybar is the clock. It runs `bin/wax --json calls sync --since 2d` with `TimeoutStartSec=240`, `Slice=batch.slice`, `Nice=10`. Manifest: `components/wax/deploy/candybar/wax-calls-sync/candybar.toml`.

Discrepancy (2026-11-05, reported, not fixed): the manifest carries `enabled = false` (the register-disabled-first state) while the Candybar registry has the job **enabled** and it runs every 10 minutes. If the manifest is ever re-registered from scratch it will come up disabled.

## How a call becomes a row

`derive()` computes the outcome from all evidence:

- `answered` — any real leg answered (completed or with `call_sec`), or a `call.answered` event (outbound, or inbound without voicemail).
- else `voicemail` — a `calls.voicemail.completed` event, or a voicemail leg (`happy_voicemail_deposit`) with `call_sec`.
- else inbound: `declined` if a leg's `hangup_details` ends with "refuse", otherwise `missed`.
- else outbound: `no_answer` for ORIGINATOR_CANCEL / NO_ANSWER / USER_BUSY / NORMAL_CLEARING, otherwise `failed`.
- `in_progress` — no legs, no hangup, no end.

### Who the other party is: the contact directory

<<<<<<< HEAD
Remote names come first from the **contact directory** (`components/wax/src/wax/contacts.py`, 2026-11-17). The phone's address book never reaches this box and Telnyx keeps no contacts, so DeLoSecrets is canonical (agents read it via op; humans edit it in Bitwarden, folder DeLoSecrets): every **Identity** item in `DeLoSecrets` with a phone field is a contact, labelled by its `call name` / `nickname` field, else its first name, else its title. To name a caller, give their Identity item a phone number; the next `wax calls sync` (Candybar, every 10 min) picks it up, and every call from that number shows the name from then on; `wax calls relabel --apply` fixes notes already transcribed. Items holding our own line or cell (and items named like them) are the operator and skipped; a number on two differently named items is ambiguous and unused.

- Read path: one `op item list | op item get -` round-trip, cached in `var/wax.db` (`contacts`) as the last good read (a vault outage keeps the old names). Refreshed when older than `WAX_CONTACTS_TTL_S` (900 s) by `wax calls sync`, the call-metadata pass and channel labelling; the Telephony page and `wax calls relabel` (dry run and apply alike) read the cache only. Nothing in it ever raises.
- The name is applied where it is shown (`calls.remote_name()`), never stored in `calls.remote_name`, which stays CNAM-only. So a contact deleted or renamed in Bitwarden never lingers. The announcement carries it by the operator's choice (2026-11-17): `wax calls event` adds `call.contact_name` (cache only, never a vault (op) round-trip on the webhook); the n8n workflow shows it first on the ntfy line (`← Alex · answered · 42s`) and sends it as the bloodbank `call.ended` `data.remote_name` (contact, else CNAM, else null; the schema defines that field as CNAM or the contact book, and x-sender consumers read it).
=======
Remote names come first from the **contact directory** (`components/wax/src/wax/contacts.py`, 2026-11-17). The phone's address book never reaches this box and Telnyx keeps no contacts, so DeLoSecrets is canonical: every **Identity** item in `DeLoSecrets` with a phone field is a contact, labelled by its `call name` / `nickname` field, else its first name, else its title. To name a caller, give their Identity item a phone number; the next `wax calls sync` (Candybar, every 10 min) picks it up, and every call from that number shows the name from then on; `wax calls relabel --apply` fixes notes already transcribed. Items holding our own line or cell (and items named like them) are the operator and skipped; a number on two differently named items is ambiguous and unused.

- Read path: one `op item list | op item get -` round-trip, cached in `var/wax.db` (`contacts`) as the last good read (a DeLoSecrets outage keeps the old names). Refreshed when older than `WAX_CONTACTS_TTL_S` (900 s) by `wax calls sync`, the call-metadata pass and channel labelling; the Telephony page and `wax calls relabel` (dry run and apply alike) read the cache only. Nothing in it ever raises.
- The name is applied where it is shown (`calls.remote_name()`), never stored in `calls.remote_name`, which stays CNAM-only. So a contact deleted or renamed in DeLoSecrets never lingers. The announcement carries it by the operator's choice (2026-11-17): `wax calls event` adds `call.contact_name` (cache only, never a DeLoSecrets round-trip on the webhook); the n8n workflow shows it first on the ntfy line (`← Alex · answered · 42s`) and sends it as the bloodbank `call.ended` `data.remote_name` (contact, else CNAM, else null; the schema defines that field as CNAM or the contact book, and x-sender consumers read it).
>>>>>>> 2fbbdd6 (docs: 1Password is frozen, DeLoSecrets lives in Bitwarden (folder DeLoSecrets))
- Channel B's label, `call-remote-name`, `wax calls list`, the Telephony page and voice-id's caller-id rule (a far channel labelled with a name is that contact) all read it.
- Privacy: the directory includes family items. Contact names reach private surfaces (notes, transcripts store, Telephony page) the operator's ntfy `telephony` line and the bloodbank `call.ended` event (`data.remote_name`, operator's choice 2026-11-17), so Candystore and every bus consumer see them too; logs carry counts; `wax contacts list` masks numbers. Only Identity name and phone fields are read, never a credential. `WAX_CONTACTS=off` disables it (the test suite pins this).
- Check: `wax contacts status`, `wax contacts who <number>`.

Then CNAM, filtered by `person_name()`: spam/unknown values, all-caps "CITY ST" place names, `Unassigned`/`Restricted`/`Private` and digit strings are dropped. An outbound call reuses a known name from an earlier inbound call from the same number. The Diversion SIP header sets `forwarded_from` / `forward_reason`. The Verizon forward changed from conditional (no-answer/user-busy) to **unconditional** on 2026-11-05T01:11Z — older notes saying "conditional" are stale.

Feet-era (TeXML, before 2026-10-25) RecordVerb second copies have a 16-digit microsecond epoch in the file name and are never the master recording.

## Voicemail

**Telnyx voicemail is OFF on the number since 2026-11-17** (operator order: no voicemail, ever). `GET /v2/phone_numbers/3062760977469539746/voicemail` reads `enabled: false`; an unanswered call now just ends as `missed`/`declined`. The custom greeting is kept as Telnyx media `vm_greeting_3062760977469539746`, so re-enabling is `PATCH .../voicemail {"enabled": true, "greeting": {"mode": "custom_greeting", "media_name": "vm_greeting_3062760977469539746"}}` (a bare `enabled` PATCH resets the greeting to default). Any `telnyx-vm-*` file that still reaches the inbox is rejected by the Wax junk gate before transcription (see [transcription](transcription.md)). The fetch path below is kept for history and for a re-enable.

A voicemail is a `calls.voicemail.completed` event carrying a 7-day WAV link on `voice-mail-prod.s3.us-east-1.amazonaws.com`. It is fetched once per event (under `var/calls-voicemail.lock`), staged to `inbox/.staging/telnyx-vm-*.part`, then moved to `inbox/telnyx-vm-<UTC date>-<session>-<epoch>.wav`. Fetch errors persist in `call_recordings.fetch_error`:

| Code | Meaning | Retry |
|---|---|---|
| `voicemail_empty` | under 64 bytes — a caller who hung up on the beep | **Final, never retried** |
| `voicemail_untrusted_url` | host not on the allowlist | manual |
| `voicemail_expired` | HTTP 403 — the 7-day link died | final in practice |
| `voicemail_http_error` | other HTTP error | next sync retries |
| `voicemail_unreachable` | network failure | next sync retries |

## Announcement

A call is announced exactly once, when it settles: an outbound call at hangup; an answered inbound call at the hangup after the answer; a voicemail when the message lands. Missed and declined calls are never announced. `wax calls event` returns `ended: true` on settlement; the n8n workflow turns that into `bloodbank.telephony.call.ended` (ordering key `call:<session>`) plus one ntfy line on topic `telephony` (`← <contact name or CNAM or number> · <outcome> · <talk>s`; the name comes from `call.contact_name`, see the contact directory above, and the event's `data.remote_name` carries the same contact-or-CNAM name). The claim is `calls.announced_at`, taken with a conditional `UPDATE ... WHERE announced_at IS NULL`.

Two traps:

- **The sync path never announces.** Only `wax calls event` does. If the webhook path was down (a broken working tree broke it 2026-11-05T18:50Z with `NameError: name 'contextlib' is not defined` in `failures.py`), the sync recovers the rows but those calls stay unannounced.
- The `announced_at` migration backfilled it to `updated_at` for already-ended rows, so `announced_at` means "claimed", not necessarily "announced".

Ledger state 2026-11-05: 140 calls since 2026-10-05; outcomes answered 98 (72 in / 26 out), declined 11, failed 14, missed 10, no_answer 3, voicemail 4. 133 rows have `announced_at`.

## Audio to call

The `call-metadata` pass (see [passes/catalog](passes/catalog.md)) joins a `telnyx-*` inbox item to its call and stamps 14 `call-*` frontmatter keys; unknown values are absent. Join order for a leg: its own CDR first, then recording, then events, even when the CDR session differs from the recording session. A row with no CDR or no `ended_at` is provisional and triggers a bounded refetch (-10 min to +4 h, no voicemail fetch, no sync advance). For legless second trunk recordings, `calls.twin_of` links to a call only when exactly one different trunk recording with a legged session starts within an actual 2 seconds (fractional timestamps included) and differs in duration by at most 1 second; no match or ambiguity leaves the call unknown. After verified backup and before transcription, the worker parks the incoming counterpart only if the other has a real, unpruned note on disk. Otherwise the incoming recording can publish the sole note, and a later counterpart is parked. The duplicate marker and the matched primary `recording_key` are recorded before publishing a legless twin; neither is by itself proof of a published note. Selection requires the exact recorded pair: the worker and `twin_of` resolve each `telnyx-<day>-<leg>-<object-epoch>[-<intake-receipt>].mp3` by the recording ledger's `object_name` (or exact `file_name`) to a unique `recording_key`, then the worker checks the other item's exact recording key and an unpruned on-disk note. Object epochs and receipt hashes are transport identity, **not** recording start timestamps: the 2-second start/1-second duration limits use the recording API's precise fractional start and duration. If a legless filename has no unique object/file mapping, `twin_of` returns no match and call metadata does not borrow another recording's call merely because its leg matches; the worker processes rather than suppressing. Ordinary own-CDR joins still prefer the CDR session. Neither path guesses a twin by leg/session or by a filename-time window. A late CDR for the twin cannot erase the saved pairing; a different recording on the same leg even one second later keeps its own note. Audio remains in `skipped/duplicate-call/`; a destination journal lets the worker finish a move interrupted after rename on its next selection. Identical re-deliveries go to `skipped/duplicate-call/duplicates/` without replacing the canonical parked copy or transcribing again. Existing transcripts and notes are untouched (HEYMA-26 owns cleanup). Dual-channel (non-voicemail) call audio is transcribed per channel and labeled by party: channel A is always `Me` (our SIP leg) and channel B the other party, in both directions. Inbound was first mapped the other way, from Telnyx's "first leg on A" docs; answered calls proved that wrong on 2026-11-11 (the GoodLeap caller's "This is Ravon" was on channel B), and the 23 live inbound notes plus 40 `asr.json` files transcribed that way were relabelled (incident log). See [transcription](transcription.md).

## Runbook

Start with `wax calls list` and `wax calls show <ref>`; `wax status` has a calls line (`ok synced N min ago`, or `error` when voicemails are unfetched, call recordings never reached the inbox, or the last sync is over 3 h old), and `wax doctor` probes "call log synced" (WARN > 30 min, FAIL > 3 h or never), "voicemails fetched", "call recordings delivered" (FAIL when a trunk recording ≥ 3 s that ended 15+ min ago in the last 30 d has no `telnyx-*` item and no backfill `file_name`; with no S3 object it is named `<leg> (no S3 object)` and the fix is `wax calls backfill`; the detail says "N ... (oldest X)" and every member is listed under it, and in `--json` as `lines`, so a ticket filed from the snapshot keeps the whole set: HEYMA-15 kept only "6, oldest X" and its other five had to be rebuilt from the ledger), and "telnyx api key" (`GET /v2/balance`).

| Symptom | Likely cause | Do this |
|---|---|---|
| Calls show `[1 audio]` in `wax calls list` but no transcript; doctor FAILs "call recordings delivered" | S3 intake stopped. On 2026-11-07 the Candybar job `telnyx-s3-intake` was paused from the Holocene Candybar page and calls went untranscribed for two days | `candybar show telnyx-s3-intake` (state `paused`?), `candybar resume telnyx-s3-intake`, then `bin/telnyx-s3-intake status`. The backlog delivers in one run. See [intake](intake.md). A finding named `<leg> (no S3 object)` means Telnyx never wrote it to our bucket: `wax calls backfill --dry-run`, then without it |
| A missed call shows nothing | Working as designed: missed and declined calls are rows only, never announced, no ntfy | `wax calls list --outcome missed` |
| A voicemail was not fetched | Check `fetch_error`: `voicemail_empty` is final; `voicemail_expired` means the 7-day link died | Otherwise `wax calls sync --since 7d` retries the fetch. Doctor hint: the Telnyx link dies 7 days after the call, so sync promptly |
| A call was not announced | The webhook path missed it (n8n down, workflow error, broken working tree) and only the sync — which never announces — saw it | Confirm in the n8n `9BkQCtKxdEtPWLAn` execution log. Rows recover via `wax calls sync`; the announcement does not. Prevention is the only fix |
| `wax status` calls line says `error` / doctor FAILs "call log synced" | The Candybar job is failing or the sync is stale | `systemctl --user start wax-calls-sync.service`; `candybar show wax-calls-sync -n 5`; then `wax calls sync --since 2d` by hand and read the error code |
| call-metadata reports `call_not_found` | The session isn't in the ledger yet (webhook missed it and the 10-min sync hasn't run), or the filename didn't match `telnyx-<date>-<uuid>-<epoch>` | `wax calls sync --since 2d`, then `wax ep run call-metadata <item>` — or let the sweep retry it. `wax calls show <item-id>` shows what the join sees |
| call-metadata stays `call_not_found` after a sync (exhausted, doctor FAILs `passes.failed`) on a test call via the `target-watch-ring` or `heyma-inbound-probe` connection | A probe call's recording leg/session is not the CDR's `telnyx_session_id`, so the join can never match it (seen 2026-11-09: three "Hello?" / "HeyMa probe" calls) | It is not a human call: prune it. `wax transcripts prune` (dry run), then `--apply`; a pruned item no longer counts as failing. If the note is already gone (`wax transcripts show <item>` says MISSING), put it back first from the store (`wax transcripts show <item> --raw`, check the size equals `note_size`, back it up, restore its mtime), then prune. Do not loosen the join to a time window to make these match |
| Old trunk recordings missing from inbox | They predate custom S3 storage (2026-10-15T21:18Z) and were never fetched | `wax calls backfill --dry-run`, then without `--dry-run` (2026-11-05: 10 candidates, 2 stubs skipped, 8 fetched) |
| Telnyx API errors (`telnyx_auth_failed`, `no_api_key`) | Key env or the `op://` item | Confirm `WAX_TELNYX_API_KEY_OP` resolves: `op read "op://DeLoSecrets/74k7nz3xkryqns4lpf65a323ue/credential"`. Never paste the value anywhere |

To force a full resync of a window: `wax calls sync --since 7d` (CDRs, recordings and webhook deliveries are all re-pulled; ingestion is idempotent by event/recording/leg id).
