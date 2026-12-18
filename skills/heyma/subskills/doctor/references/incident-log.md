# Incident log: every outage, its signature, and what actually caused it

Read this early. This pipeline breaks in **repeating shapes** (see the three
shapes at the bottom, and [the doctor procedure](../SUBSKILL.md)), and matching
the signature has repeatedly been faster than reasoning from first principles.

Newest first. Add to the top when you resolve something; a troubleshooting
sub-skill that does not learn is just documentation. Entries below 2026-10 were
ported from the retired `heyma-pipeline-doctor` skill and kept verbatim where
the code still matches; where the code has since moved, the entry says so.

---

## 2026-10-14 (found 2026-11-05, closed 2026-12-18) · 212 items stuck pending for two months · *shape 3: the disk drove the queue and nothing watched the ledger*

**Signature.** `wax items` showed 214 `pending` rows beside an empty `wax queue`
and `wax status` green. `doctor.sh` warned "ledger rows point at missing audio"
and the 2026-11-05 note called them history. They were not.

**Cause.** An opencode session (`ses_ec48c0960ffe8TrwDthsXcs2Qj`) ran `rm -rf`
over `inbox/`, `archive/` and `recovered/` at 17:45:14Z on 2026-10-14, on the
operator's instruction and under the false premise that the files were in S3.
212 of the rows had never been backed up, so deleting the files deleted the only
copies, and the ledger rows stayed `pending`. `worker.next_item` walks the inbox,
so a row without a file is invisible: nothing retried it, nothing marked it, and
nothing told anyone. This is the one case where "the source is never deleted"
was broken by something other than Wax.

**Recovery.** Most of the audio survives elsewhere: `gdrive:ObsidianVault/.transcription-queue`,
`~/fireflies-archive`, `~/archive/carries-macbook-air` and 12 legacy MinIO keys.
18 files were not found, among them six waxd stream captures named
`20261014-*-rec.ogg`. Restoring a file into `inbox/` revives its row.

**Fix (HEYMA-54).** New item state `source_missing`. waxd's sweep
(`worker.sweep_missing_sources`) writes it once the file is provably gone (ENOENT
on an absolute path under a runtime root, on two sweeps at least
`WAX_SOURCE_MISSING_GRACE_S` apart, not claimed, not fenced), with cause
`source_missing` (no verified backup) or `source_in_s3_only`. One desktop
notification per sweep. `wax doctor` has a `source missing` probe (FAIL for 72 h
on a loss with no verified copy) and an invariant that every item past `pending`
has a verified backup; `wax status` shows the count and goes unhealthy on a fresh
loss. The same bytes back in `inbox/` revive the row (`source_restored`);
`wax skip <id>` acknowledges a loss. Nothing is moved or deleted.

**Check next time.** `wax doctor`'s `source missing` row, then `wax items --missing` for every id (doctor names ten).

## 2026-12-17 · diarization and voice-id OOMed for an afternoon · *the shared 3090 was full of ComfyUI*

**Signature.** `diarization_failed` and `voice_id_failed` whose detail starts
mid-message: `has 52.78 MiB memory in use ... PYTORCH_CUDA_ALLOC_CONF`. The OOM
text names `Process 1538198 has 10.02 GiB`. The waxd journal only reaches back to
this one (7 lines, 16:00-17:00 EST), but the outbox's `task.failed` stderr tails
hold the history: 37 OOM failures on 23 passes since 2026-10-03 (diarization on
eight days in October, voice-id on 2026-11-21, then this). A third variant reads
`torch.AcceleratorError: CUDA error: out of memory` under `module._apply(convert)`:
the model OOMing on its way to the card, which HEYMA-40 first took for a model
bug. Every one has since completed, but seven only after their 3-attempt budget
ran out and someone re-ran them by hand.

**Cause.** PID 1538198 had gone by the 17:38 reboot, but the ComfyUI container's
log has the episode. A queue of 18 Qwen-Image-Edit renders ran from 14:47 to
16:39 EST, one every 5-6 minutes (the 17:40 log lines are the post-reboot
restart). They were TOLT-530, Tower of Lost Things cast art (Controllerina,
Mr. Coolplate, Monsignor Fronty), drawn locally by `lost-things-forge`'s
`skills/ltf-art/scripts/make_asset.py` into `ComfyUI/output/ltf/`; the PNGs'
embedded `prompt` names the inputs. Each loaded about 8 GB (`loaded partially;
8202 MB usable, 8022 MB loaded`) on top of buffers, and ComfyUI sizes each load
to whatever VRAM is free. Ollama (5.3 GiB embedder), Vinyl (2x ~740 MiB) and the
TTS engine took the rest, so Sortformer (~3 GB) and TitaNet couldn't load. The
3-attempt budget nearly ran out: voice-id got through on its last attempt, and
diarization's retry fell into the `human_edits` bug below.

**Fix.** `wax.gpu`. A CUDA OOM in any pass's stderr is now `gpu_busy`. So is a
CUDA pass started with less than its `gpu_min_free_mib` free (diarization 3500,
voice-id 1500); that pass is recorded without loading anything, so it never
squeezes a render. `gpu_busy` retries for about a day (96 attempts at the
sweep's 15-minute spacing) before it dead-letters, and its desktop notice is
`normal`. Wax does not manage ComfyUI: the card is shared on purpose, and the
pass waits.

## 2026-12-17 · a 40-minute interview came out undiarized · *shape 3: a retry misread Wax's own edit as a human's and skipped*

**Signature.** `diarized: false` on a `meeting`, and `wax.passes.diarization` reads
`state: skipped`, `reason_code: human_edits`, `attempt: 2`. The journal says
`diarization completed ... (attempt 2, 0 field(s) changed)`. `wax status` shows
diarization `ok`, because health leaves skips out.

**Cause.** Attempt 1 hit CUDA OOM: another process held 10 GiB of the 3090.
`after:` orders passes but does not gate them, so `dictionary-correction` ran
anyway and corrected the raw Whisper body. The sweep's attempt 2 compared the
body to the ASR render (`body_sha256`), found a difference and called it a human
edit. Nobody had touched the note. Transcript snapshots showed that the only
body change was `dictionary-correction`'s. The ledger had 27 such skips; two were live
meetings, 24 were pruned junk and one (`bf9cc45a`, October) can't be proven
to be Wax's own edit, so it was left alone.

**Fix.** `transcripts.wax_body_sha256` records each body Wax writes over a body
it already vouched for (`ledger.wax_body_digests`), so a pass editing around a
human's paragraph never launders it. Diarization skips only a body that is neither
the ASR render nor Wax's last write. A re-render over Wax edits returns
`body_rebuilt`. The runner marks every other completed body pass
`failed`/`body_rebuilt` and then re-runs it (dictionary-correction, voice-id), so
an interrupted cascade is picked up by the sweep. `run_auto` reads each row
fresh, so a cascade can't reuse an attempt's command_id. The two recoveries
below used the first cut, which also trusted the newest body-changing snapshot
for older rows. That was dropped, because snapshots don't record the body a
pass started from. `62aee421`'s snapshot chain shows nothing but pass edits. `bc81421c` was judged from its snapshots alone, and its earlier versions are still in the transcriptions store if a hand edit turns up missing. The log line now
says `skipped (reason)` and never `completed`. To recover an item:
`wax ep run diarization <item>`. A plan that predates the cascade's ordering
may also need `wax ep run dictionary-correction|voice-id <item>`.

## 2026-11-19 · the interview was never recorded · *shape 1: a ghost capture the next toggle press stopped*

**Signature.** The operator pressed record at 09:27 for an interview and Wax did not start. A Linux capture from
2026-11-18 17:18 (Yeti mic, muted or too quiet) had been `recording` for 58,147 s; the toggle hotkey saw
`recording` and STOPPED it. The finalize died (tray restart, fixed in `df7b26a`), the stream sat in `error-partial`
until 09:33, and the salvaged ogg parked as `audio_too_long_for_transcription`. waxd's `capture_silent` had only
logged, and flapped warn/cleared all night (630 `silence_start` lines in the encoder log).

**Cause.** Nothing ever ended a capture nobody was using, and the one signal that knew (a "silent now" bit) was
unusable because noise blips reset it.

**Fix.** waxd stops a capture whose encoder was silent at least 97% of the trailing hour, by the ordinary
`rec stop` path, with cause `abandoned_silent` and a desktop notification
([capture](../../../references/capture.md#an-abandoned-capture-is-stopped-by-waxd)). `WAX_ABANDON_WINDOW_S=0` turns it off.

**Lesson.** A toggle is only safe if "recording" means a human is recording. Judge liveness by a fraction over a
window on the encoder's own clock, not by an edge.

---

## 2026-11-18 · three Voice Memos failed and the doctor said nothing · *shape 3: a sub-stage degraded to empty, and doctor had no item-state probe*

**Signature.** `wax status` exits 2 with failed items; `wax doctor` reports 0
failures. The memos' audio was silent (mean -77..-87 dB; healthy speech is -23..-35),
so ASR returned nothing and the items parked `failed` with the audio intact. Nothing
retries a failed item, and no probe, board check or `wax failures` schedule looked at
item state. `doctor.sh` was blind too: its stage checks read only the `transcripts`
table, which a failed item never reaches.

**Fix.** One predicate (`ledger.failed_inbox_items()`) for status, tray, doctor and
`wax failures`. `wax doctor` gained `failed items`, `transcription.degraded (contract A)`,
`input audio silent` and `status snapshot` (doctor's exit is at least status's, by
construction); the board gained `no-failed-items-in-inbox` and
`recent-recordings-transcribed`. Silent audio itself is now measured before ASR and
parked ([transcription](../../../references/transcription.md#the-junk-gate)).

**Same night, same blindness: waxd leaked ~15k SQLite connections.** The board's
`ledger-live` check false-FAILed (`ls -l /proc/<pid>/fd | grep -q` on a 2.7 MB listing,
SIGPIPE under pipefail) while its own message named the file. Root cause: the
telephony projection (`telephony.snapshot`, read every 5 s from a fresh thread) used
`with sqlite3.connect(...)`, which commits but never closes, and `ledger.connect()`
kept one connection per thread in `threading.local`, which a short-lived thread never
released (a connection sits in a reference cycle, so only the cyclic GC ever closed
it). Fixed by `contextlib.closing`, `ledger.close()` in one-shot threads' `finally`, and a
thread guard in `ledger.connect()` that closes at thread exit; `wax doctor` now has
`waxd open fds`. A restart of waxd reclaims the leaked descriptors.

---

## 2026-11-11 · 29 notes "missing on disk", one of them a real conversation · *a note and its ASR both gone, audio only in S3*

**Signature.** `transcript notes intact` passes but reports `(29 missing on
disk)`. Most of these are deliberate, so triage before restoring anything.

**Triage.** 16 were moved to `~/code/DeLoDocs/.trash/Transcripts` by the
2026-11-03 duplicate clean-up. `c8c5a3c55e8bf5b6` was moved by hand to
`Projects/33GOD/Holocene/`, so its ledger `md_path` is stale. The rest were July
test artefacts, junk or voicemails, and should stay gone. One was a real loss:
`798731fdd81e97a7`, a 21-minute household conversation from 2026-09-03. Its note
was gone, it had no `asr.json` and no store version, `transcripts.asr_path` and
`body_sha256` were NULL, and `archive/2026/09/` no longer existed locally.

**Fix (the recipe when nothing but S3 is left).**

1. Download `s3://recordings/<date>/<id12>-<name>.ogg` and check its sha256
   against `items.sha256`. Copy it back to `items.path`; diarization reads the
   audio from there.
2. Run `heavy bin/transcribe <ogg> --no-diarization --asr-output <ABS>/asr.json`.
   Use absolute paths, because relative ones land in the repo root. Then copy
   the result to `var/logs/<item>/asr.json`.
3. Render the note with `scripts/transcribe.py` `to_markdown(result, items.path, False)`
   at the ledger `md_path`, opening it with `x` mode so nothing is overwritten.
4. If `transcripts.asr_path`/`body_sha256` are NULL, set them, guarded by
   `IS NULL`: `asr_path` to the file, `body_sha256` to the sha256 of the
   rendered body. Without them diarization fails with "timed ASR is unavailable".
5. Run `wax ep run diarization <item>`, then
   `wax ep run dictionary-correction <item> --live` and `wax ep run title-slug <item> --live`
   (title-slug renames the note), and finally `wax transcripts sync`.

The missing count dropped to 28. Backups of the restored note and its ASR are in
`~/backups/heyma-transcripts/restored-798731fdd81e97a7-20261111/`.

## 2026-11-11 · Inbound call notes had Me and the caller swapped · *a documented channel order that was never verified*

**Signature.** On answered **inbound** calls the `Me` turns said what the caller
would say: GoodLeap's "This is Ravon with GoodLeap" was labelled `Me`, Damian's
"Hey, Jarad" was `Me`, and the ankle call had the injured caller as `Me`.
Outbound calls were right. `wax doctor` cannot see this; nothing failed.

**Cause.** `calls.channel_parties` mapped inbound as (caller, Me) from Telnyx's
"first leg on channel A" docs. The code comment said it was unverified. In fact
channel A is our SIP leg in **both** directions: in `asr.json` for item
`3e3edb7f252bf6a2` the GoodLeap self-introduction is speaker 1 (channel B) and
the answering "Hello?" is speaker 0.

**Fix.** `channel_parties` returns (Me, other) for every call (pinned by
`calls_test`). Existing data, after a backup verified locally, in MinIO
(`delodrive/backups/heyma-transcripts/inbound-relabel/`) and in R2
(`delonet-backups`, same path), `pre-relabel-20261111T175043Z.tgz`:

- 40 `var/logs/<item>/asr.json`: `channel_labels` and every segment's
  `speaker_label` swapped (channel indices unchanged).
- The 23 live notes: `channel-speakers` and every `**Label (mm:ss):**` turn
  swapped. 17 more were already pruned; their `.trash` copies were left as is.
- Five `summary` fields that named the wrong person (115509, 131830, 165831,
  172114, 180016) were regenerated by title-slug run read-only on a copy with the
  old summary removed (title kept); the other 18 summaries did not attribute
  turns and were kept. Titles and filenames are unchanged.

**Lesson.** A channel→party mapping is a fact about the carrier, not a guess
from docs: check it against a call whose content proves who is speaking.

## 2026-11-09 · Transcript 1878 speaker blocks wrong · *segment-level attribution over a mis-fed Sortformer loop*

**Signature.** An 83-minute three-person meeting (`#1878`, item
`74853e78bac48801`) rendered four speakers, blocks where two people alternate,
and blocks that begin mid-sentence ("…two versions of the admin" / "**Speaker
2:** page which is our space state let's say that your booking…"). The pass
completed; `wax doctor` was green. Shape 3: a quality failure no probe measures.

**Cause.** Three stacked defects, measured on the same audio:

1. `to_markdown` gave each Whisper segment (median 5 s, lowercase, no
   punctuation) to the single speaker overlapping it most. Segments do not end at
   turns, so a turn change inside one went whole to one person. 151 of 744
   segments had at least 1 s of a second speaker.
2. `diarize_local` hand-rolled Sortformer streaming one second at a time: it
   prepended ~1 s of the previous chunk but passed `left_offset=8` (one encoder
   frame), a phantom `right_offset=8`, and `subsampling_factor=10` against the
   encoder's 8. Timing smeared and the speaker cache drifted.
3. Turns came from `argmax`, so 878 s of silence went to a speaker (Speaker 1
   owned 2506 s against 1119 s once thresholded).

**Fix.** Sortformer runs through NeMo's own `forward_streaming` with the model
card's batch setting and CPU featurization (16 s instead of 123 s for 83 min,
0.97 GB peak VRAM); frames below 0.5 are silence;
the pass force-aligns words (torchaudio MMS_FA, 739 of 744 segments aligned)
and splits segments at speaker changes. Whisper `word_timestamps` was tried
first and rejected: it OOMs on the shared GPU where plain decoding fits. The
fourth voice that remains in 1878 is real: the Spanish translation demo
(~77–81 min).

**Not changed.** Already-diarized notes. `#1878` was hand-edited (v9, v10 by
reconcile), so the pass would skip it with `human_edits`; a re-render sits at
`var/logs/74853e78bac48801/diarization-preview-20261109.md`.

**Check.** The `diarization` pass evidence now records `speakers`, `speaker_turns` and `segments_word_aligned`/`segments`.

## 2026-11-09 · No call transcripts for two days · *the intake job was paused from Holocene*

**Signature.** Phone calls settled, announced and showed in `wax calls list`
with `[1 audio]`, but no `telnyx-*` item reached the ledger after
2026-11-07T17:20Z. Holocene Transcripts → Phone calls showed only one entry for
the day: a 0.56 s voicemail titled "Insufficient Transcript Content".
Voicemails kept working because they use the webhook/sync fetch, not S3
intake. `wax doctor` reported 46 pass, 0 fail.

**Cause.** Candybar job `telnyx-s3-intake` was paused at 2026-11-07 13:07:37
EST by a `POST /api/modules/candybar/01a17952…/enabled` from the Holocene
Candybar page. Holocene does not record who clicked. In the same two minutes the
same page paused `telephony-damian-call-watch` and archived
`honda-hunt-daily-check`. The service's last run was 13:07:31. 25 trunk
recordings (77 MB) waited in MinIO.

**Fix.** `candybar resume telnyx-s3-intake`. The first run at
2026-11-10T00:02Z delivered all 25, and waxd processed them in order.

**Prevention.** New doctor probe **"call recordings delivered"**
(`calls.recordings_undelivered()`). It FAILs when a trunk recording of 3 s or
more that ended 15+ minutes ago, inside a 30-day window, has no `telnyx-*` item
and no backfill `file_name`. `wax status` turns the calls line to `error` for
the same reason. Trunk audio does not expire the way the 7-day voicemail link
does, hence the longer window. The adversarial review of the probe found a
second gap the first draft missed: four answered calls on 2026-11-04/05 whose
recordings never got an S3 object and were never backfilled (Groundwire-era
double recordings, A-leg plus the SIP-forward B-leg). The probe now covers
those as `<leg> (no S3 object)`, and `wax calls backfill` fetched all eight.
The B-leg halves have no CDR, so `call-metadata` reports `call_not_found` on
them. They are duplicates of the A-leg transcripts, not lost calls.

**Lesson.** Shape 3. The intake had no path from "stopped" to "a human is
told". Candybar shows paused jobs as hidden rather than failed, and every
downstream check was green because it only checked what had arrived.

---

## 2026-11-05 · HEYMA-12 call-metadata `call_not_found` · *an observer picked the wrong leg*

**Signature.** `wax failures` filed `[wax] pass call-metadata: call_not_found
(1 affected)`. A `telnyx-*` recording had no resolvable call even though the
call log held the call.

**Cause.** The pass resolved the Telnyx CDR session by a precedence that
preferred a broader session over the exact leg that produced the recording.
Fixed in commit `fa0abb7` ("prefer exact-leg CDR session for call metadata").

**Lesson.** Shape 1 (guessing at a thing it does not own). The failure surfaced
only because `wax failures sweep` files one ticket per signature; the pass
itself returns a classified `skipped`/`failed` quietly. See
[failures](../../../references/failures.md).

---

## 2026-11-04 · dictionary-correction false positives · *thresholds were not the cause*

**Signature.** Wrong respellings in transcripts ("Dami and" became Damian, "in
Telephoria", "jangler" turned into "P pjangler"/"project pjangler", spelled-out
addresses mangled) right after the pass shipped.

**Cause.** Not Jev. The false positives came from scan runs that swallowed a
neighbouring function word, `heard:` forms that were fragments of a term, and
spelled addresses. All three became scan rules. The full backfill that day made
3,847 replacements with about 10 false positives, all reverted.

**Lesson.** Check a run's edges and the term's `heard:` list before touching a
threshold. Calibration and the look-alike trick (Skrillex became Skillex at p
0.87 until `Skrillex` was added as its own term) are in
[passes/dictionary](../../../references/passes/dictionary.md).

---

## 2026-11-02 · the chat chain's GLM and DeepSeek members went dead · *a funding decision, not a bug*

**Signature.** `title-slug` evidence shows `automaticai/personal/glm-5.3-flash`,
`personal/glm-5.3`, `deepseek/deepseek-flash` and `deepseek/deepseek-v4-pro` as
`missing_model, skipped`; a direct call returns 503 `model_not_found` ("No
available channel ... under group aai-personal"). Titles still land, served by
`auto/fast` or `automaticai/free`, so nothing looks broken.

**Cause.** Gateway channels 9 (zai-personal) and 25 (deepseek) were disabled on
2026-11-02 14:13 UTC: the z.ai account answered 429 code 1113 (recharge) and
DeepSeek answered 402 (balance -0.01). Both accounts are unfunded.

**Fix.** None in Wax, deliberately. Do not re-scope the token or drop the
members. After the operator funds an account:
`cd ~/code/client-portal/gateway && python3 ops/reconcile-routes.py --account zai-personal|deepseek --apply`,
then re-probe. Still true on 2026-11-05 (verified in the ledger and by
`/v1/models`). `doctor.sh` now warns on it (`title-chain-offered`). See
[passes/model-chain](../../../references/passes/model-chain.md).

---

## 2026-10-22 · transcripts landed with no titles · *a dead OpenRouter account behind a 429*

**Signature.** Recording `9916aa1c9450-20261022-050452-rec.ogg` reached S3 but
produced no usable transcript note. Transcription had succeeded; `title-slug`
and `classification` failed with HTTP 429 from the AutomaticAI gateway, and Wax
only showed "stage failed".

**Cause.** The gateway's OpenRouter account was dead; the passes were riding it.

**Fix.** Passes were re-routed to `automaticai/auto/fast` on the scoped
`heyma-wax-inference` token (commit `61b934f`), the OpenRouter fallbacks and
`OPENROUTER_API_KEY` were removed. No pass is configured for OpenRouter today.
A follow-up trap: changing the
token scope does not move saved pipelines or minted plans. Re-import the n8n
release exports and run `wax ep replan <item> --apply`.

**Lesson.** Shape 3 (a sub-stage degrading with no path to a human), plus the
frozen-plan trap in [pipelines](../../../references/pipelines.md).

---

## 2026-10-18 · HEYMA-10, three items stuck at diarization · *a retry that ran the wrong plan*

**Signature.** Three items (bc81421c7b194b2b, e5a727403046d70c,
ab8f6337e387119c) had `diarization` failed three times (CUDA out of memory at
Sortformer load) and exhausted. Retrying with `wax ep run` or the tray still
left them stuck.

**Cause.** The OOM was a free-VRAM problem. The "retried but still stuck" part
was a runner bug: `wax ep run` and the tray retry ran under the live registry,
not the item's frozen plan, so `finalize` refused the result
(`passes_incomplete`). Fixed in `b40825d`; the review failed that commit
because the helper insertion moved `@serialized` off `run()` (no per-item
lock), fixed in `be84af0` with a lock test.

**Recovery.** One bounded attempt per item, sequentially, only with at least
3000 MiB free VRAM on two samples and no competing transcription job. Two of
the three had no local audio and were restored from S3 after the sha256
matched the ledger. All three completed and published `transcription.completed`.

**Notes.** Manual runs now follow the frozen plan, like the sweep, so a
disabled or quarantined live pass can be run by hand on a planned item.
`wax ep sweep --dry-run` reports nothing for exhausted passes; exhausted items
need `wax ep run <slug> <item>`. The full record is
`_bmad-output/implementation-artifacts/heyma-10/README.md`.

**Lesson.** Shape 2 (the code that ran was not the plan that was minted).

---

## 2026-10-17 · doctor board's same-checkout false positive · *the check resolved PATH, not the daemon's pin*

**Signature.** `doctor.sh` reported `same-checkout` FAIL ("daemon runs from
/home/delorenj/HeyMa but transcribe resolves to /home/delorenj/.local — two
checkouts") while `wax doctor` (the CLI) reported the transcriber probe PASS
and the pipeline was healthy.

**Cause.** `~/.local/bin/transcribe` stopped being a symlink into the repo and
became a modified **copy** of the shim (it has been a symlink to
`~/HeyMa/bin/transcribe` again since 2026-10-18; the check still resolves the
daemon's pin first, so it cannot regress) (with its own hard-coded
`_TRANSCRIBE_DEFAULT_DIR` and an `--ephemeral` fork, 2026-10-12). The board's
`resolved_transcribe()` ran `readlink -f "$(command -v transcribe)"` — pure
PATH resolution — so the "transcriber root" computed as `~/.local` no matter
what the daemon actually runs. The daemon itself was pinned all along
(`Environment=WAX_TRANSCRIBE=/home/delorenj/HeyMa/bin/transcribe` in
`waxd.service`) and never consults PATH. The same wrong root also poisoned
`diarization-imports` and `diarization-cuda`, which look for the venv beside
the resolved transcriber.

**Fix.** Resolution now mirrors `wax doctor`'s `_resolve_transcriber`: the
daemon's `WAX_TRANSCRIBE` pin (read from `/proc/<pid>/environ`) first, then
the canonical repo shim, then PATH — with the root derived explicitly from the
resolved shim (`<shim>/../..`). A pin genuinely outside the repo still fails:
the check keeps its teeth. Regression coverage:
`scripts/tests/test_transcriber_resolution.sh` beside `scripts/doctor.sh`
(fixtures only; never touches the real daemon).

**Lesson.** *A health check that resolves a path differently from the thing it
checks reports fiction.* The 2026-08-12 incident was the code drifting from
the check; this one was the check drifting from the code. Both directions
produce the same false confidence.

**Checks that now catch it:** `same-checkout` (fixed resolution order),
`diarization-imports`, `diarization-cuda`.

**Also recorded:** the doctor board checks the **audio** pipeline only. It has
no visibility into document pipelines (bindings, receipts, scan cadence) or
pipeline compilation — those live in `wax catalog --json` / `wax documents
list`. A green board is not end-to-end proof.

---

## 2026-09-06 · configured recording hotkey did nothing · *dispatcher absent behind a live target*

**Signature.** `Ctrl+\` did nothing even though `custom3` had a non-empty
`<Control>backslash` binding, its command worked from a terminal, the Wax tray
was registered, and the doctor's static `hotkey-bound` check passed after seeing
the expected command. Other GNOME custom shortcuts were inert too.

**Cause.** `org.gnome.SettingsDaemon.MediaKeys.service` had exited cleanly on
2026-08-24 alongside the other GNOME Settings Daemon plugins and had no D-Bus
owner. Its owning `org.gnome.SettingsDaemon.MediaKeys.target` remained active,
so checking the target or the dconf values produced false confidence. The
journal containing the original stop event had already rotated; the surviving
unit timestamps prove the shared exit but not what initiated it.

**Recovery.** Restart the owning target, not the service (the packaged service
sets `RefuseManualStart=true`):

```bash
systemctl --user restart org.gnome.SettingsDaemon.MediaKeys.target
```

**Fix.** The doctor now requires both an active MediaKeys service and its live
D-Bus owner. The binding check separately accepts either the notification
wrapper or a direct `wax rec toggle` command, because command preference is not
evidence that GNOME can dispatch it.

**Checks that now catch it:** `hotkey-dispatcher`, `hotkey-bound`.

## August 22, 2026 · GDM restart stranded a 23-hour capture · *audio graph teardown*

**Signature.** The tray returned yellow after the graphical session restarted.
`wax state` and `wax status` exited 2, and the stream reported
`error-partial (uninstructed_exit)`. The inbox and all pipeline stages were
healthy, but the doctor mislabeled the nonzero state result as `wax-cli`, which
made a capture fault look like a broken control plane.

**Cause.** A privileged `systemctl restart gdm` stopped the graphical user
session. The encoder's transient scope correctly outlived `waxd` by about 12
seconds, but D-Bus, PipeWire, and WirePlumber then stopped. FFmpeg exited when
its Pulse source graph disappeared. This was not a machine reboot: the boot ID
before and after the failure was identical.

**Recovery.** All 1,381 Ogg segments were independently valid: 273,860,321
bytes and 82,851.326 seconds. Wax remuxed them into a 273,651,230-byte recording,
verified its S3 object by size and multipart ETag, and parked the local copy
under `skipped/overduration/`. The original segment set remains under
`recovered/orphans/`, with a matching aggregate SHA-256 fingerprint.

**Fix.** Salvage now moves every original segment and sentinel into
`recovered/orphans/` instead of deleting the segment directory. A dedicated
systemd capture guard runs `wax rec quiesce` before an orderly graphical-session
teardown removes D-Bus or PipeWire. The doctor now separates CLI validity from
stream health and routes `error-partial` directly to the capture playbook.

**Checks that now catch it:** `stream-healthy`, `capture-guard-active`.

## 2026-08-21 · CUDA available, diarization on CPU · *execution overrode its own model loader*

**Signature.** Torch reported CUDA 13.0 and an RTX 3090, and importing the old
backend even allocated ~918 MiB on `cuda:0`, but every production log said
`Running diarization (cpu)`. Long recordings spent tens of minutes diarizing on
CPU despite a healthy GPU runtime.

**Cause.** The backend automatically loaded Sortformer onto CUDA, including one
hidden model at module import. `scripts/transcribe.py` then loaded a second copy
and explicitly moved that model and preprocessor to CPU under a stale
"partial CUDA runtime" workaround. No setting controlled this, and metadata did
not record the actual device.

**Fix.** Replaced the ignored WhisperLiveKit dependency with the tracked,
side-effect-free `wax.diarization_sortformer` adapter; made
`WAX_DIARIZATION_DEVICE=cuda` the strict default; kept ASR and diarization device
policies independent; pinned the rebuild manifest; and added requested/actual
device evidence to logs, transcript frontmatter, and adapter provenance. Both
the installer and doctor now load Sortformer and execute a real streaming CUDA
forward pass.

**Checks that now catch it:** `diarization-device`, `diarization-cuda`, plus the
primary `wax doctor` probes `diarization device policy` and
`diarization cuda runtime`.

---

## 2026-08-15 → 2026-08-19 · title-slug 404 · *dependency deleted off the host*

**Signature.** Transcripts land correctly but keep bare timestamp filenames
(`20260819-103057-rec.md`). Frontmatter shows
`wax.passes.title-slug: {state: failed}` with **no reason**, timestamped ~50 ms
after the pass started. Tray green. `wax status`: "no errors". Journal: empty.

**Cause.** The Ollama model `qwen3.6:latest` pinned by `title-slug.yaml` was
deleted from `/usr/share/ollama/.ollama/models` on 2026-08-15 09:47:53. Every run
POSTed `/api/chat` and got HTTP 404 in ~1 ms.

**Why it took five days.** Three independent failures of disclosure:
`urllib.error.HTTPError` is a subclass of `URLError`, so the body naming the
missing model was swallowed and rendered as the bare string
`HTTP Error 404: Not Found`; `reason_code` could not distinguish a missing model
from a timeout (both exit 1 ⇒ `nonzero_exit`); and no surface read the `passes`
table at all.

**Blast radius beyond titles.** `passes.py` gated `archive.link_transcript` on the
EP returning a slug, so the entire audio↔transcript linkage in S3 stopped too. And
`frontmatter_schema` was applied inside `_apply_result`, reached only on `rc == 0`,
so a remote LLM outage also blocked a purely local, deterministic vault-taxonomy
stamp. **Lesson: never gate a deterministic local step on a remote call's exit code.**

**Fix.** Retired local inference for this pass. The provider is now pure config
(`WAX_TITLE_API_BASE` / `WAX_TITLE_MODEL` / `WAX_TITLE_API_KEY_OP`) against any
OpenAI-compatible endpoint, with a `/models` preflight, `reason_code=missing_model`,
and the provider's own error body preserved.

**Check that now catches it:** `title-model-present`, `no-recent-pass-failures`.

---

## 2026-08-12 → 2026-08-19 · no diarization · *`git reset --hard` in the other checkout*

**Signature.** Every transcript has `diarized: false`. No speaker labels. No error
anywhere the user would look. Ledger: last `diarized=1` at 2026-08-12T13:35:18Z,
then 128 consecutive zeros.

**Cause.** `~/.local/bin/transcribe` pointed at a **second checkout**
(`~/code/HeyMa`), 9 commits behind the tree everyone was editing (`~/HeyMa`). A
`git reset --hard origin/main` there fast-forwarded past commit `1d21e8b`, which
had deleted 63 files under `whisperlivekit/`. The editable install still mapped
`whisperlivekit` → that directory, which now held **0 `.py` files and 18 orphan
`.pyc`**. `diarize_local()` caught the `ImportError` and returned `[]`, so
`diarized: bool([])` was written as an honest `false`.

**Why the preflight did not catch it.** `missing_diarization_dependencies()`
probed `librosa` and `nemo` — both fine. Execution imported a **third** module,
`whisperlivekit.diarization.sortformer_backend_offline`, which was never checked.
The guard passed, up to 3 h of GPU ASR ran to completion, and the import died
afterwards. Measured waste on one job: **29 min 24 s of ASR**.

**Fix at the time.** Restored the subtree from history, moved the runtime into
the deployed tree, pinned `WAX_TRANSCRIBE` in the unit so PATH can never again
choose which code runs, and made the preflight import the real entry point. On
2026-08-21 the private backend was replaced entirely by the tracked owned Wax
adapter, removing this deletion class rather than merely detecting it.

**Lesson.** *A preflight that tests different modules than execution imports is
worse than no preflight* — it converts a hard failure into a silent downgrade and
buys false confidence. Test the actual entry point.

**Checks that now catch it:** `diarization-imports`, `same-checkout`,
`recent-diarized`, `no-diarization-error-in-log`.

---

## 2026-07-01 → 2026-07-14 · nothing transcribed for two weeks · *hardcoded path*

**Signature.** Recordings archived to S3 fine; no transcripts appeared. n8n showed
green executions.

**Cause.** The repo moved from `~/code/33GOD/HeyMa` to `~/code/HeyMa`, but
`bin/transcribe` had `TRANSCRIBE_DIR` hardcoded to the old path, so `cd
$TRANSCRIBE_DIR` failed and `transcribe.py` never ran.

**No audio lost** — the backup-first policy did its job, which is the entire reason
it exists. Everything was re-runnable from S3.

**Lesson.** This is the *same bug* as the 2026-08-12 incident wearing different
clothes: **the pipeline resolving its own code through a path that can drift.**
Both were "the code that ran was not the code that was edited." When something
inexplicably stopped working after a move, a reset, or a rename, check
`same-checkout` first.

---

## 2026-06-29 · a recording was destroyed · *wrote into a receive-only Syncthing folder*

**Cause.** A local writer dropped a file into a Syncthing `receiveonly` folder.
Files added locally to a receive-only folder are treated as divergent and get
reverted/deleted on any reconcile or folder-marker reset.

**Rule that came out of it.** Local writers never write into a receive-only
folder. `dropoff/` is Syncthing's; **`waxd` copies out of it and never writes into
it.** Recordings go to `inbox/`.

---

## Standing traps (not incidents: things that can mislead you)

Re-verified 2026-11-05. Items marked "gone" no longer exist on this machine;
the board still checks them (`no-stale-mirror`, `no-root-passes-d`,
`legacy-dirs-quiet`, `no-stale-design-doc`) so they cannot silently come back.

| Trap | State on 2026-11-05 | Why it matters |
|---|---|---|
| `~/audio/var/state.json` | gone | A 2026-07-30 mirror asserting inbox error and a dead PID, formatted exactly like a live one. `~/audio/*` is a retired runtime root nothing reads. |
| Repo-root `passes.d/` | gone | A registry the runner never loaded. The real one is `components/wax/config/passes.d/`. |
| Repo-root `WAX-DESIGN.md` | gone | Named the retired `~/audio` layout. The only copy is `components/wax/docs/WAX-DESIGN.md`. |
| n8n workflow `r2TUca8smk5HDNZx` | archived 2026-08-19 (not re-checked live) | Was `active: true` with a `localFileTrigger` on `~/audio/inbox`. Any write there triggered an out-of-band transcribe with no ledger row and a duplicate S3 object. n8n owns no pipeline stage; see [n8n](../../../references/n8n.md). |
| `~/.local/bin/transcribe` | symlink to `~/HeyMa/bin/transcribe` since 2026-10-18 | Was a modified copy on 2026-10-17. `waxd.service` pins `WAX_TRANSCRIBE` absolutely, so PATH never decides which code runs. |
| `/usr/bin/wax` to `/opt/wax` | stale 2026-09-03 copy | Never use a PATH lookup for `wax`. Use `~/HeyMa/bin/wax` or `mise run wax:*`. |
| `wax.db` mtime | always misleading | WAL mode leaves it untouched for hours while writes land in `wax.db-wal`. |
| `systemctl status` memory | misleading | Counts reclaimable page cache from transcription children. Use `/proc/<pid>/status`. |
| Green tray | not evidence | See "Wax fails silently by construction" in [the doctor procedure](../SUBSKILL.md). On 2026-11-05 the board itself caught it: `tray-colour-honest` failed with the tray GREEN while two `title-slug` failures sat in the 7-day window. |
| MinIO is one drive | true | `s3.delo.sh` is MinIO on the same NVMe partition as the original audio. It protects against deletion and corruption, not against losing that disk. Offsite is the R2 bucket `delonet-backups`; see [archive](../../../references/archive.md). |
| Ledger rows pointing at missing audio | 214 on 2026-11-05; now `source_missing` rows (HEYMA-54) | Not history: 212 were never backed up (see the 2026-10-14 entry). Local `archive/2026/02-09` is missing for about 284 items whose S3 copies verified (2026-10-18 note, unexplained); those are `source_in_s3_only`. |

## The pattern behind all of it

Every verified defect in this pipeline's history is one of three shapes:

1. **An outside observer guessing the state of something it does not own**
   (a size-settle timer guessing at the recorder, `stat()` guessing at ffmpeg).
2. **The code that ran was not the code that was edited** (a drifted path, a
   second checkout, a stale symlink).
3. **A sub-stage degrading to an empty value with no path from "degraded" to
   "a human is told."**

When you find a new failure, name which of the three it is. If it is a fourth,
that is genuinely new: write it down here.
