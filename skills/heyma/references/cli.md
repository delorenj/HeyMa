# The `wax` CLI and mise wrappers

`wax` is the one operator surface. Every command accepts `--json` at any position (`wax --json catalog` and `wax catalog --json` are equal). Resolve it as `~/HeyMa/bin/wax` (`~/.local/bin/wax` points there and is first on PATH). `/usr/bin/wax` is a stale 2026-09-03 copy: never trust it. The tree below was read from the argparse definition in `components/wax/bin/wax` on 2026-11-05; `components/wax/tests/skill_hub_test.py` fails if a subcommand is missing here.

The machine-generated command block in the hub `SKILL.md` comes from `usage.kdl`, a regular file beside the hub that is byte-identical to `wax --usage-spec` (`components/wax/wax.usage.kdl`). The Skillex generator (SKRILL-61) renders the block between the `skillex:commands` markers and `skillex skill lint --path skills/heyma` reports `W_HUB_COMMANDS_DRIFT` (exit 6) when the block falls behind `usage.kdl`; regenerate with `skillex skill commands --path skills/heyma` (or the source CLI fallback) after CLI changes. Never hand-edit the block, and never write through a discovery link: author `usage.kdl` from the native CLI, not from this reference.

Exit codes: 0 clean, 2 failure or unhealthy where noted, 130 interrupted (Ctrl-C, one line `interrupted`, no traceback, from the first millisecond when launched through the repo-root `bin/wax`: it holds Ctrl-C blocked across Python's own start-up, and wax releases it once its handler is in. The cost: if Python's start-up itself hangs, Ctrl-C waits; Ctrl-\ still quits. A caller that ignores or blocks SIGINT keeps it that way; a Ctrl-C after the command finished, during interpreter shutdown, can still traceback). A launcher that cannot run wax exits 127 (missing) or 126 (not runnable), like the shell. Exit 3 exists in one place: `wax split` uses it for "no usable boundary" (nothing was cut; see [capture](capture.md#splitting-a-recording-left-running-wax-split)). WAX-DESIGN's exit 3 is otherwise not implemented. `wax reset` and `wax pipeline start|stop` do not exist.

## Capture

| Command | What it does |
|---|---|
| `wax live [--follow] [--since SECONDS]` | Read live capture phrases as JSON lines; follow waits for recordings, and since starts that many seconds back. Uses the local ASR server; writes no transcripts |
| `wax rec start [--label L] [--bitrate 32k]` | Begin a capture. Writes the intent sentinel before the first audio byte |
| `wax rec stop [rid]` | Stop and finalize a capture |
| `wax rec cancel [rid]` | Discard a capture |
| `wax rec salvage [rid]` | Recover a capture left by a dead encoder or daemon |
| `wax rec toggle [--label L]` | Start if idle, stop if recording. The hotkey entry; exit 2 when refused |
| `wax rec quiesce` | Idempotent session-shutdown hook; idle is success |
| `wax rec list` | List captures |

### Split (recover a recording left running)

| Command | What it does |
|---|---|
| `wax split [run] [TARGET] [--dry-run] [--submit SEG]... [--force] [--halt-timeout-s 180] [--min-quiet-s 300] [--margin-db 10] [--floor-dbfs -60] [--min-range-db 12] [--blip-s 3] [--tail-slack-s 60] [--pad-s 5] [--min-active-s 30] [--min-drop-db 20]` | Propose a sustained trailing-quiet boundary from the waveform alone and cut there; it cannot infer meeting meaning. `TARGET` is a capture id, an item id prefix (6+ hex digits), a registered audio item's name/path, or an unregistered file in `inbox/`; with none, the active capture or the item in processing. `run` is implied. Derived parts are held under `skipped/split/<split_id>/` until submitted. Exit 0 split, proposed (`--dry-run`) or already split; 2 refused or failed (including: an item that needs a halt while the running waxd predates the fence and does not advertise `daemon.capabilities` `item-fence/1`: "restart waxd first", nothing changed); **3 no usable boundary** (no cut; initial detection changes nothing, but a live post-stop recheck can release the unsplit original into `inbox/`) |
| `wax split run TARGET` | The explicit spelling of the line above |
| `wax split submit SPLIT_ID SEG...` | Copy held parts (1-based index or `all`) into `inbox/` through a hidden temp name and an atomic rename, so the worker backs each one up to S3 before transcription. Submission is serialized and retry-reconciled; ambiguous handoffs are refused rather than duplicated |
| `wax split list [SPLIT_ID]` | Held splits, their parts and whether each was submitted |

Detail, thresholds and limits: [capture](capture.md#splitting-a-recording-left-running-wax-split).
The 2026-11-14 acceptance rerun (fixture characteristics, real CLI output,
isolated daemon fencing and candid test-environment limits) is retained in
`components/wax/docs/evidence/heyma-18/acceptance-2026-11-14/README.md`.
The quality followup stages transcriber output privately before publication;
split preserves even a killed child's partial/no-stdout note without sweeping
the vault ([transcription](transcription.md)).

The hotkey must call `~/.local/bin/wax-toggle` (symlink to `components/wax/bin/wax-toggle`), never a PATH lookup of `wax rec toggle`.

## Watch folders

`wax --json watch-folders` lists configured source directories. `wax --json watch-folders --set /absolute/source [OTHER...]` replaces the list; bare `--set` clears it. Directories must exist, be readable/writable and not overlap the Wax runtime (especially receive-only `dropoff/`). Paths and saved directory identities are checked again on every intake pass; a replaced directory needs operator review and another `--set`.

**Automatic close handoff:** waxd's existing intake pass acquires a Linux **read lease** on each media source before hashing/copying. An open writable descriptor or mapping prevents the fence; a new writer breaks it and blocks until release, and publication checks the fence again. This is a kernel lifecycle boundary, not stat/size stability, another watcher or another clock. Ordinary closed recordings and atomic final-name renames import automatically; files closed while waxd was down recover on the next pass. Sources are never changed, moved or deleted and `dropoff/` is untouched. Filesystems without read-lease support fail closed with a journal diagnostic; select a local lease-capable source directory.

Verified completion/consumption receipts live in the existing ledger. Unchanged receipts/source fingerprints with a matching full ledger digest skip audio hashing on no-op passes, including restart. New/changed content is fully verified. Interrupted copies remain hidden `.watch-*.part`; retries verify and recover an already-published inbox copy without duplicate registration. Folder failures do not block existing inbox selection, and neither does an unreadable `watch-publishing:*` intent (it is parked as `watch-publishing-invalid:*` with an error log). While an intent covers a published inode, waxd's 1 Hz `reconcile_inbox` leaves that file alone, so the item is minted only by intake's own registration (origin `watch-folder`) and a crash or lease rejection that hides the copy leaves no stranded row. The older optional `wax watch-folders --accept /absolute/source/clip.wav` digest-receipt interface remains for explicit producer integration, not a required per-recording user action. It takes precedence for that filename and modified explicit receipts require reacceptance. Review gates remain in repository `docs/evidence/heyma-32-candidate.md`.

## State and inspection

| Command | What it does |
|---|---|
| `wax state [stream\|inbox\|both] [--cold]` | Derive a machine's state from disk. `--cold` ignores the live mirror. Exit 2 on `error` or `error-partial`. It reads disk only, never the ledger, so an inbox holding only failed items reads `error (stranded_work)` here while `wax status` (which adds the ledger) says `failed_items`: trust `wax status` |
| `wax status` | Both machines, queue, pass and diarization health. The queue line reads `N in inbox · N waiting for the worker · N FAILED (need you)`, and each failed or suspect item gets one line: id, name, cause, first line of evidence, `-> wax retry <id> \| wax skip <id>` (top 5, then `+N more`; an item with no verified S3 backup, cause `archive_failed` or `s3_reverify_failed`, is offered only `wax retry <id>`, which re-archives, and never `wax skip`, here, in `wax queue`, `wax items --id`, `wax doctor` and the failure notification). Exit 2 when unhealthy, including whenever any failed item sits in the inbox. A `silent` line lists recordings parked as measured-silent in the last 24 h (`N silent recording(s) parked (not transcribed): names -> check the mic/input`) and a `SOURCE SILENT` line when one source produced two in a row. `--json` carries `silent {count, recent, more, sources}`, plus `queue {total, waiting, failed, parked}` (`actionable` is a deprecated alias of `waiting`), `failed` (top 5 rows) and `failed_more` |
| `wax history [-n 20] [--machine stream\|inbox\|item]` | Append-only transition log. Rows that went to `failed`, `suspect` or `error` print the first line of their evidence beneath them |
| `wax items [--all] [--missing]` | Item states for audio still on disk, then separate lines for rows whose file is gone: `safe in S3`, `SOURCE_MISSING` (the sweep wrote them), rows with NO verified S3 copy that waxd has not swept yet, losses already acknowledged with `wax skip`, and rows with no backup in a state the sweep does not track. `--all` counts every row ever minted, including `source_missing` rows. `--missing` lists every lost item (`item_id name cause size since`, plus the not-yet-swept ones), uncapped where `wax doctor` names ten; `--json` gives `{source_missing: [...], unswept: [...]}` with each row's `item_id`, `path`, `bytes`, `cause_code`, `evidence`, `previous_state`, `at`. The `wax status` items line carries `source_missing N`, and a `SOURCE MISSING` line (unhealthy for 72 h) when a loss has no verified S3 copy |
| `wax --json items --id <item_id>` | One item's enrichment status, read-only: `{item_id, state, enrichment_complete, completion: {plan_id, event_id, created_at}\|null, plan_id, exhausted: [ep_slug], passes: [{ep_slug, state, version, attempt, updated_at, reason_code}]}`. `enrichment_complete` is true when a `completions` row exists (finalize wrote it: every planned pass completed or skipped at the plan version) or `items.state` is `complete`. `exhausted` lists passes the retry sweep gave up on (`exhausted_at` set), which will not finish without a human. For a `failed` or `suspect` item `error` is `{cause_code, evidence, at}` (its newest transition), else `null`. Without `--json` the command prints a human summary (state, why, `wax retry`/`wax skip`, passes). Unknown item: exit 1 with `{"error": "unknown_item"}`. Hosted read for the pilot harvest worker (`px harvest worker`), which polls it before running `px harvest` |
| `wax queue [--all] [--clear-completed]` | Inbox work in three groups: NEEDS ATTENTION (failed or suspect: cause, evidence, next command), WAITING, ACTIVE. Finished rows are hidden (`N finished item(s) hidden`) unless `--all`. `--clear-completed` only dismisses finished rows from the tray list; nothing is deleted. `--json` is the raw array of rows the tray menu renders |
| `wax doctor [--quiet]` | Verdict line first, then every non-pass row, resolved config and a probe of every dependency AND of the output: `failed items` (WARN on any failed/suspect item in the inbox, FAIL past 1 h or on a lost backup; one line per cause, then each item by id and name with its next command, ten at most), `transcription.degraded (contract A)` (newest three recordings all failed), `input audio silent` (per source), `status snapshot` (re-runs `wax status`'s exit predicate: doctor is never greener than status), `waxd open fds` (WARN above 2000 on `wax.db`), and one `inference chain` row instead of a WARN per fallback. Exit 2 fail, 1 warn, 0 clean. Warnings are informational, not a gate. Includes `source missing` (FAIL on a loss with no verified S3 copy under 72 h old; WARN for older losses, restorable ones, or work rows the sweep has not written yet), `every item past pending has a verified backup` (FAIL), and `transcript notes intact`: a WARN naming published notes whose body or frontmatter was destroyed outside Wax, with the restore sources ([doctor](../subskills/doctor/SUBSKILL.md)) |

## What each directory and each word means

| Word | Means |
|---|---|
| `dropoff/` | Where Syncthing delivers recordings from other devices. It is receive-only and keeps every file it received, by design: the policy service mirrors accepted names into `.stignore` so a deleted file is never re-downloaded. A file still sitting in `dropoff/` after it was processed is expected, not stuck. waxd copies out of it and never writes to it |
| `inbox/` | The one work queue. Everything here is an item waiting for the worker, or an item that failed and needs you. Any depth, any intake source |
| queue | What `wax queue` and the tray menu list: the items in `inbox/` plus recently finished ones. A view, not a place |
| waiting | In `inbox/` and the worker will pick it up (`pending`, `archived`, `transcribed`; also a file the ledger has not minted a row for yet). The old name was `actionable` |
| failed | State `failed` or `suspect`, audio still in `inbox/`. The worker never retries it on its own and never skips past it silently: a human runs `wax retry <id>` or `wax skip <id>`. `wax status` exits 2 while any exist |
| parked | In `inbox/` but already handled (a completed duplicate about to be moved out); in `queue.parked` |
| `skipped/` | Audio moved out of the inbox by `wax skip` or the junk gate. Preserved, never deleted |

## Inbox control

| Command | What it does |
|---|---|
| `wax skip <item_id>` | Park a waiting, failed or suspect inbox item without processing it: the audio is moved to `skipped/` (never deleted), reason `operator_skip`, and a failed item's `previous_cause=` is kept in the transition evidence. Warns on stderr when the ledger holds no verified S3 backup for it (the `skipped/` copy is then the only one). On a `source_missing` item it acknowledges the loss instead: the row becomes `skipped` (`source_missing_acknowledged`), nothing is moved, and it takes one id at a time (for many: `wax --json items --missing`, then one `wax skip` per `item_id`). `wax retry` on such an item refuses and says to restore the file. Refusals say what to do instead (`wax retry`, `wax queue`) |
| `wax retry <item_id>` \| `wax retry --all` | Requeue a failed or suspect inbox item (`--all`: every one). A bare `wax retry` is an error that lists the failed items; it never retries everything by accident. It prints the previous cause and first evidence line, and that the item is re-archived and re-transcribed from scratch. The level is measured first, so silent audio (the 2026-11-18 Voice Memos, which failed before level measurement existed) is parked in `skipped/silent/` as `junk_silent` instead of failing again; any other problem with the audio itself (a corrupt file) fails the same way, so read `wax queue` first. On a junk-gate reject (`skipped`, cause `junk_*`, including `junk_silent`) `wax retry <item>` moves the audio back from `skipped/junk/` or `skipped/silent/` and exempts it from the gate (see [transcription](transcription.md)) |
| `wax drain [-n 1] [--dry-run]` | Process up to N (default 1) waiting inbox items now. It first pulls anything received in `dropoff/` into `inbox/`, so it is not read-only (`--dry-run` is: it pulls nothing and processes nothing). It never touches failed or suspect items; when idle it names them: `nothing to process` plus one line per failed item. Prints one line per processed item (id, name, outcome) |
| `wax reconcile --rebuild` | Rebuild the ledger from durable sources. Without `--rebuild` it prints "pass --rebuild" and exits 2. Never run it before the cause is known |
| `wax migrate --plan\|--dry-run\|--apply` | Fold legacy directories into the one inbox. Refuses with none of the three flags |
| `wax archive <file> [--audit]` | Upload to S3 and verify. See [archive](archive.md) |
| `wax transcribe <file>` | Transcribe one file with the sanity gate. See [transcription](transcription.md) |

## Enrichment passes (`wax ep`)

| Command | What it does |
|---|---|
| `wax ep list` | The registry: every pass and its switches |
| `wax ep status [item]` | Per-pass state for one item, or all |
| `wax ep run <slug> <item> [--attempt N] [--live]` | Run one pass. `--live` uses the live registry definition and is for finished items only. Ignores the operator switch |
| `wax ep run-all <item>` | Run every planned pass for an item |
| `wax ep run-selected <item> <slug>...` | Rerun the named failed passes (what the tray's retry row calls) |
| `wax ep replan <item> [--apply]` | Move ONE unfinished item's frozen plan onto the current pipeline. Dry run by default. Refused when the item completed, the authority is ambiguous, the pass set would change, or a completed or skipped pass would change definition |
| `wax ep enable <slug>` | Operator switch on: removes the slug from the `var/settings.json` overlay |
| `wax ep disable <slug>` | Operator switch off: the pass is `skipped` with `operator_disabled` |
| `wax ep sweep [--max-attempts 3] [--slug S] [--dry-run] [--limit N]` | Retry passes whose latest attempt failed, on audio items and unbound documents (re-run through their pipeline; bound ones retry on their binding's scan). Exit 2 if anything failed (a skip is not a failure) |

## Pipelines and catalog

| Command | What it does |
|---|---|
| `wax catalog` | Safe discovery snapshot (passes plus pipelines; no env, bodies or stderr). Holocene's only read |
| `wax pipeline list` | Compiled pipelines with version and enablement |
| `wax pipeline show <name>` | One frozen definition, with registry drift |
| `wax pipeline bindings [name]` | Folder bindings and their last scan |
| `wax pipeline compile [name...]` | Compile authored YAML into an immutable version. No names compiles ALL YAML, replacing n8n-sourced pipelines. Exit 2 on failure |
| `wax pipeline import <export.json> [--name N]` | Compile an authored n8n export. Identical inputs are a no-op |
| `wax pipeline enable` | Historical worker toggle: touches `var/pipeline.enabled` |
| `wax pipeline disable` | Removes `var/pipeline.enabled` (worker stops claiming) |
| `wax pipeline status` | Reports the worker toggle |

Detail: [pipelines](pipelines.md).

## Documents

| Command | What it does |
|---|---|
| `wax documents list [--binding B] [--state S]` | States: pending, processing, processed, failed, seeded, trashed, gone |
| `wax documents scan [pipeline]` | Scan bindings now. Naming a pipeline runs it even when it is `enabled: false` |
| `wax documents backfill <pipeline> [--limit N]` | Explicit history tool for seeded documents |
| `wax documents run <pipeline> <file> [--binding B]` | Enrich one Markdown file now |
| `wax documents retry [pipeline] [--doc doc-<16hex>]` | Re-arm exhausted receipts |
| `wax documents sweep-empty [--dry-run]` | Trash empty notes now; records nothing |
| `wax documents sweep-untitled [--dry-run]` | Title or trash `Untitled*.md` now; records nothing |

Detail: [documents](documents.md).

## Vault sweep

| Command | What it does |
|---|---|
| `wax vault sweep [--apply] [--only ACTION]... [--min-age S] [--limit N] [-v]` | The vault-wide tidy (the vault holding `WAX_VAULT`). Dry run by default. `--limit` must be at least 1. Actions: `prune-empty`, `prune-temp`, `untitled`, `consolidate`, `organize`. `--apply` moves files to `.trash`, a new name or `Inbox/`, and removes empty dirs, journaling each change to `var/vault-sweep.jsonl` before it happens. Exit 2 on errors or refusals |
| `wax vault unsweep --run ID [--dry-run]` | Undo one apply run, newest change first. Exit 2 if anything was skipped or nothing was restored |

Detail: [vault-sweep](vault-sweep.md).

## Transcript retrieval (`wax tx`)

| Command | What it does |
|---|---|
| `wax tx [PROJECT...] [--project P] [--today\|--yesterday\|--week\|--list] [-n N] [--raw] [--include-hermes]` | Latest transcript content overall or for a project; date selectors and `--list` return metadata lists. `-n`/`--limit` implies a list. Project names, canonical IDs and aliases resolve against project-extraction metadata and registry hints; an unknown or ambiguous name never falls back to overall. `--raw` is latest-only. See [transcript-retrieval](transcript-retrieval.md) |

`--json` works before or after `tx`; latest JSON includes content, and list JSON contains `rows` and `truncated`. Latest with no match exits 2; an empty list exits 0. Lists include stable `#id` references usable with `wax transcripts show '#ID'`.

## Transcript store

| Command | What it does |
|---|---|
| `wax transcripts sync [--dry-run] [--check] [--embed] [--limit N]` | Project queued snapshots and reconcile the vault into Postgres. `--check` exits 2 on drift |
| `wax transcripts search <query>... [-n 10] [--since D] [--until D] [--classification C] [--tag T] [--project P] [--origin O] [--min-duration S] [--max-duration S] [--min-words N] [--lexical]` | Hybrid search over latest versions. Classification: monolog, meeting, phone_call, other. Origin: wax, hermes-stt, legacy |
| `wax transcripts show <ref> [--version N] [--raw]` | One transcript, latest or a version |
| `wax transcripts history <ref>` | Every version of one transcript |
| `wax transcripts migrate [--dry-run]` | Apply schema migrations |
| `wax transcripts embed [--limit N]` | Embed pending chunks |
| `wax transcripts link-harvest [PATH...] [--report] [--dry-run]` | Load px harvest artifacts into `tx.harvest_*`. Default `$WAX_HARVEST_DIR` |
| `wax transcripts prune [--apply] [--reason R]... [--keep R]... [--min-words 4] [--min-age 1800] [--limit N] [-v]` | Find junk notes in `~/d/Transcripts` and, with `--apply`, move them to the vault `.trash` (never unlink, never touch audio). Dry run by default. Reasons: `empty`, `voicemail`, `no-content`, `too-short`, `call-noise`, `duplicate-call` (default set), and `body-lost` (reported only, unless named). `duplicate-call` is a ledger check, not text: a Telnyx twin recording (`calls.twin_of`: legless session, exactly one other trunk recording within 2 s and 1 s of length whose session has legs) whose other recording keeps a published note; the note with the call record is kept. Believes the title and summary, fenced by word counts. Exit 2 on errors |
| `wax transcripts unprune [NOTE...] [--run ID] [--dry-run]` | Put pruned notes back from the trash, by note name or a whole run (`var/prune.jsonl`) |
| `wax transcripts browse [--view K] [--include-hermes] [--limit N] [--since D] [--until D] [--project P] [--id N]` | Holocene's read-only feed (ro role, no bodies). `--view` is a classification, `unsorted` or `all`; limit defaults to 1000, max 2000 |

Detail: [transcriptions-store](transcriptions-store.md).

## Failures, events, calls, dictionary

| Command | What it does |
|---|---|
| `wax failures list [--since 7d] [--grace 1h]` | Recent failures grouped by (kind, slug, reason). Read-only; `wax failures` alone does this |
| `wax failures sweep [--since 7d] [--grace 1h] [--max 5] [--dry-run]` | File one urgent HEYMA ticket per signature via `px`. Deduped in `var/wax.db`; not scheduled. Exit 2 on px or collector errors |
| `wax events [backlog\|drain]` | Outbox backlog (default) or publish it now |
| `wax calls sync [--since 2d] [--no-fetch]` | Reconcile CDRs, recordings and webhook deliveries from the Telnyx API |
| `wax calls event [--file F] [--no-fetch]` | Ingest one webhook event (JSON on stdin) |
| `wax calls backfill [--dry-run] [--min-seconds 3]` | Recover call rows from history |
| `wax calls list [--limit 30] [--outcome O]` | Outcome: answered, voicemail, missed, declined, no_answer, failed |
| `wax calls show <ref>` | One call with legs, recordings and events |
| `wax calls relabel [--apply] [--item ID]` | Put contact names on call notes transcribed with a number (or `Channel A/B`): turn heads, `call-remote-name`, asr.json labels. Dry run unless `--apply` |
| `wax contacts sync` | Re-read the phone contact directory (DeLoSecrets Identity items) now |
| `wax contacts list` | Names in the directory, numbers masked to the last four digits |
| `wax contacts status` | Directory size, age, vault and last error |
| `wax contacts who <number>` | The contact name for one number (exit 1 when unknown) |
| `wax calls telephony [--limit N]` | Local read-only call/screening/processing snapshot for the Telephony page; disabled/shadow only, no Telnyx refresh or live control. See [telephony](telephony.md) |
| `wax telephony alert --targets GLOB --state-dir ABSOLUTE_PATH status\|enable UUID_OR_ALIAS\|disable UUID_OR_ALIAS\|alias add UUID SLUG\|alias remove UUID SLUG\|tone UUID_OR_ALIAS RINGTONE_ID\|preview KIND HANDLE [--projection-cache ABSOLUTE_PATH]` | Canonical offline target-watch facade; `--json` at any position, no live gating or ringtone playback. See [telephony](telephony.md) |
| `wax calls alert-mode --targets GLOB --state-dir ABSOLUTE_PATH ...` | Legacy compatibility alias for `wax telephony alert`; not the preferred operator surface |
| `wax dict add <term> [--about T] [--heard FORM]... [--section S] [--update] [--force] [--dry-run] [--no-scan] [--no-commit]` | Add a term to `Dictionary.yaml` |
| `wax dict heard <term> <form>...` | Add mis-hearings to a term |
| `wax dict remove <term> [--heard]` | Remove a term, or only its heard forms |
| `wax dict list [filter]` | List terms |
| `wax dict show <term> [--no-scan]` | One term and how it fares against the vault |
| `wax dict fix <term> [--dry-run] [--limit N]` | Rewrite existing notes for a term |
| `wax voices list [--json]` | Every registered voice, most heard first, and how many wait for a name |
| `wax voices show <voice>` | One voice (id, id prefix or name) and every sighting |
| `wax voices name <voice> <name> [--no-sync]` | Name a voice (its note and the cache), merge namesakes, relabel its transcripts |
| `wax voices enroll <name> <item> <label>` | Register a named voice from one speaker of a processed recording; no quote, no clip |
| `wax voices private [<voice> [none\|deepinfra\|normal]]` | Set which outside AI may see recordings with this voice; no arguments lists the rules |
| `wax voices merge <keep> <drop>` | Fold a voice registered twice into the other; dropped note is marked merged before the registry commits, and a note-write failure rolls back sightings/exemplars. If a commit acknowledgement is uncertain, inspect the reported registry and note before retrying; TUI reloads rather than claiming rollback. Nothing is deleted |
| `wax voices tui [--no-sync] [--no-play]` | Full-screen naming: highlight an unnamed voice and its ~5 s clips loop while the NAME field waits; the first fallback may be under 2 s, but later tails under 2 s are omitted. Enter names it, Alt+M picks a merge target. Keys: [passes/voice-id](passes/voice-id.md#naming-in-the-tui) |
| `wax voices sync [--dry-run]` | Merge namesakes, then rerun `voice-id` on transcripts with stale turns or links (including links to merged-away IDs even when their displayed name matches the survivor) |

Detail: [failures](failures.md), [events](events.md), [calls](calls.md), [passes/dictionary](passes/dictionary.md), [passes/voice-id](passes/voice-id.md).

## mise wrappers (`mise.toml` at the repo root)

Run as `mise run <task>`, or in a headless session `mise exec -- ./bin/wax ...`.

| Task | Runs |
|---|---|
| `wax:doctor` | `wax doctor` |
| `wax:status` | `wax status` |
| `wax:sweep` | `wax ep sweep` |
| `wax:retry` (alias `retry`) | `wax retry` (pass an item id or `--all`: `mise run retry -- --all`) |
| `wax:dict` | `wax dict` |
| `wax:failures` | `wax failures` |
| `wax:test` | `python3 -m pytest tests` in `components/wax` |
| `wax:test:pg` | `/usr/bin/python3 -m pytest tests/transcriptions_pg_test.py -q` (real Postgres; skips without Docker) |
| `wax:logs` | `journalctl --user -u waxd.service -n 200 -f` |
| `wax:transcripts:sync` | `wax transcripts sync` |
| `wax:transcripts:search` | `wax transcripts search` |
| `wax:transcripts:migrate` | `wax transcripts migrate` |
| `wax:diarization:install` | `components/wax/deploy/install-diarization` (rebuild the CUDA Sortformer venv) |

AGENTS.md omits `wax:dict`, `wax:failures` and `wax:diarization:install`; this list reflects `mise.toml` on 2026-11-05.
