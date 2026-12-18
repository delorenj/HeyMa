# Transcription: Whisper, the sanity gate, channel split and diarization

Transcription is two separate steps. **ASR** (faster-whisper, GPU) runs inside
the worker and writes the transcript note plus durable timed ASR. **Diarization**
(Sortformer, CUDA) is a *pass* that runs afterwards and never repeats Whisper.
Verified against `bin/transcribe`, `scripts/transcribe.py` and
`components/wax/src/wax/{transcribe_adapter,sanity,channels,diarization_pass}.py`
on 2026-11-05.

## The ASR step

```
worker.process -> transcribe_adapter.transcribe -> nice -n 15 <transcribe> <audio> --no-diarization --asr-output <logs>/asr.json --output <logs>/<item>/output-*/transcript.md
```

| Fact | Value |
|---|---|
| Entry point | `~/HeyMa/bin/transcribe`, a self-locating shim. `waxd.service` pins `WAX_TRANSCRIBE` absolutely, so PATH never decides which code runs. `~/.local/bin/transcribe` has been a symlink to the repo shim since 2026-10-18 (an older doc calls it a modified copy; that was true only on 2026-10-17). |
| Engine | `scripts/transcribe.py`, faster-whisper, default model `large-v3`, `beam_size=5`, `vad_filter=True` |
| Device | `--device auto`: CUDA float16 when there is enough free VRAM, else CPU int8. The floor is `TRANSCRIBE_MIN_FREE_VRAM_MB` (default 5000 MB for large-v3, smaller for smaller models), waiting `TRANSCRIBE_VRAM_WAIT_SECS` (30 s) for a transient spike to clear. cuDNN is loaded in-process because `LD_LIBRARY_PATH` is dropped by n8n, mise and uv. |
| Output | Exactly one stdout line (the markdown path); logs go to stderr. The adapter supplies `--output` in a unique private `logs/<item>/output-*/` directory and pins the child's `TRANSCRIPTS`/`WAX_VAULT` there. Only the parent publishes into the vault after the fence, sanity and [junk gate](#the-junk-gate) checks. Custom `WAX_TRANSCRIBE` executables must honor this output destination; stdout outside the private directory is refused. Caller-supplied `-o`/`--output` is refused before spawning the child. Per-item logs remain `logs/<item>/transcription.<attempt>.log`. |
| Landing place | Accepted notes land in `~/d/Transcripts/` (`WAX_VAULT`, really `~/code/DeLoDocs/Transcripts`), named `YYYYMMDD-HHMMSS-<slug>.md`. Rejected text is kept at `var/logs/<item>/rejected.md`; sanity failures stay in their private directory as `transcript.suspect.md`, never in the vault. |
| Scratch audio never reaches the vault | An ad-hoc `bin/transcribe` run on audio under `/tmp`, `/var/tmp`, `$TMPDIR`, `~/.claude/tmp`, `~/.cache` or a `~/.hermes/**/cache` or `audio_cache` dir is treated as `--ephemeral` for **output placement**: the shim passes `--output ${TRANSCRIBE_EPHEMERAL_DIR:-/tmp/ephemeral_transcripts}/<stem>-<pid>.md` and says `[scratch] ...` on stderr (the file is `.json` under `--json`, as `transcribe.py` names it). The remote branch does the same on both hosts: it tells the remote `transcribe.py` to write into `/tmp/transcribe-staging/` (removed on exit) instead of that host's `~/d/Transcripts`, and copies the transcript back to the ephemeral dir instead of `$TRANSCRIPTS`. `scripts/transcribe.py` itself never reads `$TRANSCRIPTS`: with no `--output` it writes `~/d/Transcripts/<stem>.md`, which is how `tmp*.md` and `proof.md` reached the vault in 2026-11. An explicit `-o/--output` always wins; `--archive-s3`, the fast lane and diarization are unchanged (only `--ephemeral` skips S3). Audio under `$WAX_ROOT` (else the legacy `$WAX_AUDIO_ROOT`, else `~/HeyMa`: `wax/paths.py`'s order; `inbox/`, `stream/`), where waxd works, is never scratch, and waxd's command (`--no-diarization --asr-output`) carries no flag the guard keys on. Paths are resolved by one `resolve_path` in the shim (GNU `realpath -m` when the machine's `realpath` proves it does `-m` with a one-time probe, else a pure-bash walker that follows symlinks with plain `readlink`, no python; a one-operand `realpath` script that ignores options would otherwise answer `$PWD/-m` with exit 0), so the guard also works on a Mac, where `/bin/realpath` (13+) has no `-m` and older macOS has none: `/tmp`, `/var/tmp` and a `$TMPDIR` such as `/var/folders/xx/yyyy/T/` are compared in both their `/private/...` spellings. If a symlink cannot be followed at all (no `readlink`, or a loop) the path is judged by its spelling and a `[warn]` says so when that verdict is "not scratch"; a resolver failure never switches the guard off silently. A missing audio file now stops the shim at once (`[error] audio file not found`, exit 1) instead of at the later `stat`/`scp`. `bin/transcribe` ships in none of the Mac packages (the `heyma` cask is the UI, `vinyl-client` and the direct installer carry only `bin/vinyl`); it reaches a Mac only from a HeyMa checkout, in its remote mode, and the rest of the script still wants GNU `stat` and `date` and bash 4 there (so this fix is necessary, not sufficient, for a stock Mac). Pinned by `tests/test_transcribe_scratch_output.py` and `tests/test_transcribe_portable_paths.py` (root suite; the second simulates a Mac with `realpath` shims and a `/private` symlink farm) and `components/wax/tests/transcribe_scratch_guard_test.py`. |
| Limits | `MAX_AUDIO_FILE_SIZE_FOR_TRANSCRIPTION` = 300MB and `MAX_AUDIO_DURATION_FOR_TRANSCRIPTION` = 3h, both exclusive; over either the item is archived then skipped ([archive](archive.md)). The adapter repeats the check so a direct call cannot bypass it. |
| Timeout | 24 h for the child process. The child is registered per item (`item_children`) so `wax split` can stop exactly that item's transcriber; a transcript that finishes after a split is moved to `recovered/split-late/`, not published |
| Concurrency | One item at a time (`worker.process` is serialized) |
| Archive mode of the shim | `bin/transcribe --archive-s3` is a legacy standalone mode whose header says transcription "still proceeds" after a failed upload. That is **not** the daemon's path: `worker.process` archives first and stops on failure. |

The adapter always passes `--no-diarization`; the transcript is published without
speaker labels, and the `diarization` pass adds them later. The WAX_DIARIZATION
knob is three-state: unset is "default", a truthy value (the unit ships `1`) is
"required" (a degraded run is logged as an error but the transcript still
publishes), a falsy value (`0|false|no|off`) is "disabled" and the pass records
`explicitly_disabled`.

For an accidental overrun, use `wax split <item> --dry-run` before splitting
([capture](capture.md#splitting-a-recording-left-running-wax-split)). A successful
in-processing split fences only that item, settles its worker, and leaves the
original `skipped`; submit chosen held parts through `wax split submit` for the
normal verified-backup-before-transcription path. Interrupted part submission is
serialized and reconciled by handoff identity; if the consumed file cannot be
proven from its inode and ledger, retry refuses instead of making another copy.
A transcript arriving after
the fence is parked in `recovered/split-late/output-*/`, including a partial
note written before the child is killed without stdout or with a nonzero exit.
Cleanup addresses only that attempt's private directory, never a vault sweep.
Final publication and the fence INSERT serialize through a short SQLite write
transaction. The parent creates the configured vault (including missing
parents) at this publication point, after the fence/sanity checks; the child
still writes only privately. A transcript published before the fence is not retracted.
Fresh command, halt/late-result, and pass-in-flight
evidence: `components/wax/docs/evidence/heyma-18/acceptance-2026-11-14/README.md`.

## The sanity gate

After the child exits, `sanity.check` compares an independent `ffprobe` duration
of the audio with the duration faster-whisper says it decoded. It fails closed.
On failure the note is moved to `<stem>.suspect.md` in its private output
directory, the item becomes `suspect`, and the audio stays in the inbox.

| `reason_code` | Meaning |
|---|---|
| `duration_mismatch` | ASR covered less than 95% of the container (tolerance `max(30 s, 5%)`). Born of a 16-second transcript of a 16.5-hour file. |
| `empty_transcript` | Nothing was transcribed. |
| `audio_unprobeable`, `asr_duration_missing`, `asr_duration_unparseable` | Cannot prove coverage, so do not publish. |
| `source_changed` | The audio changed size or mtime while it ran. |

The gate is on container durations, deliberately not on words per minute or the
last segment's end: with VAD on, a three-hour recording that goes quiet after 25
minutes is legitimate. Retry a preserved item with `wax retry <item>` (or `wax retry --all`); park it with `wax skip <item>`.

## The junk gate

A voicemail, a "Hello?" call, a one-word misfire or a recording whose input was
silent is never worth a vault note, a `transcripts` row, a store version or an enrichment pass.
`src/wax/junk.py` stops them with deterministic rules (no model, zero LLM
tokens), for every intake source. The 30 days to 2026-11-17 spent about 117
items and 840k input tokens enriching audio that `wax transcripts prune` then
trashed.

| Stage | Rule | `reason` |
|---|---|---|
| Before ASR (audio archived to S3 first, never transcribed) | A `telnyx-vm-*` file name, or a local `calls` row (`call_for_audio`, no Telnyx GET) with `outcome = voicemail` | `voicemail` |
| Before ASR, after the S3 backup is verified (no GPU run) | **Silent audio, by measurement.** `sanity.audio_levels` (ffmpeg `volumedetect` over the whole file, all channels as one mix, about 2 s for 79 minutes) says mean <= -60 dB **and** max <= -35 dB. Speech is about -25 dB mean with peaks above -11 dB; the 2026-11-18 broken input measured mean -77..-87, max -40..-53. A `telnyx-*` call is judged as one mix, so one dead channel is normal and not silent. The level check runs after the `before ASR` voicemail rule. It fails open: if ffmpeg cannot measure, nothing is parked. **Quiet speech is not silence** (next paragraph): a level-silent recording whose half-second windows move like speech is transcribed from a gained copy instead | `silent` |
| After ASR, after the sanity gate, before the note is published | `prune.classify` on the fresh note. It has no title or summary yet, so only the structural rules fire: no spoken words (`empty`), a voicemail greeting opening a call (`voicemail`), a test utterance that opens a short note (`no-content`), fewer than 4 words (`too-short`), a phone call of 20 words or fewer (`call-noise`) | as listed |

**Quiet speech under a silent level (HEYMA-38, 2026-11-19).** The ten Mac Voice
Memos of 2026-11-18 measured mean -70..-82 dB and parked as `junk_silent`, yet a
+40 dB copy of each transcribed to 72..4830 coherent words: the input level was
35-50 dB too low and faster-whisper's VAD threw the speech away. An eleventh,
`20261118 110240.m4a` (mean -79.5, max -47), had reached ASR and parked as
`junk_empty` (0 words), so a sweep of `junk_silent` alone missed it until
2026-11-19 (`wax retry` -> +50 dB, 163 words). **When a source turns out quiet,
re-measure its `junk_empty` parks too, not only `junk_silent`.** The cause was the
MacBook's lid, not its gain: a closed lid cuts the built-in mic, and a lid-open
memo at the same 27/100 input measured mean -29 dB with no gain (2026-11-19). Check
`ssh mac 'ioreg -r -k AppleClamshellState -d 4 | grep Clamshell'` before asking for a
gain change. So before a
level-silent **recording** is parked, `sanity.speech_profile` measures half-second
RMS windows (ffmpeg `astats`, mono 16 kHz). If the p99 window clears the p10 floor
by >= 10 dB and at least 3 s (and 2% of the file) sits >= 8 dB above the floor,
the worker (`worker._quiet_speech`) transcribes a private gained copy instead
(`sanity.gained_audio`: FLAC, mono, 16 kHz, s16, about 68 MB for 79 minutes, in
`var/logs/<item>/gain/`, removed when the run ends whatever happens; a copy a
killed waxd left behind is swept before the next ASR run). The gain
lifts p99 to -24 dB, capped at +50 dB, peak-limited. The source audio is never
touched: the note's `source-audio` and its `# Transcription:` heading name it, and
`asr.json`'s `source_sha256` is rebound to `items.sha256` so the diarization pass
accepts it. `items.audio_gain_db` is written provisionally when the gained ASR run
starts (so a waxd killed right after publishing still leaves later passes the
gain) and cleared again if that run fails or is rejected. A **published**
transcript keeps it, carries `wax.input_gain_db` in the note and `input_gain_db`
in `asr.json`, and raises one `Wax: recording input is very quiet` notification
per source; a failed or rejected run leaves no gain and no notification. The
diarization pass and voice-id hear the same gained copy (from
`items.audio_gain_db`), so speaker turns and `~/d/Voices` clips are audible. Flat
input (digital silence, hum, hiss, a muted mic's room tone) is still parked with no
GPU run. The profile only nominates: a gained copy that transcribes to no words is
parked as `junk_silent` (gained noise tested at 0 words), and 1-3 hallucinated
words park as `junk_too_short`; neither publishes a note or records a gain.
(After `wax retry`, the `junk_override` skips the post-ASR rules, as for any
retried item.) **Calls are never re-levelled**: a `telnyx-*` item or any name
`calls.audio_identity` recognises (Telnyx trunk, `telnyx-vm-*`, Groundwire
`rec_*`); their channels are judged by `channels.py`. Quiet input is reported,
not hidden: `--json` `silent.quiet {count, recent, sources}`, and a quiet item ends
a `source_silent` run because it held speech. `wax retry <id>` on a memo parked
before this probe goes through it.

A rejected item is `skipped` with cause `junk_<reason>` (`junk_voicemail`,
`junk_empty`, `junk_too_short`, `junk_call_noise`, `junk_no_content`,
`junk_silent`). The audio moves to `skipped/junk/` (never deleted; `items.path`
follows it); silent audio goes to `skipped/silent/` instead, because silence
usually means a mic or input to fix at the source, not worthless content. The ASR text
is kept out of the vault at `var/logs/<item>/rejected.md`. No `transcripts` row,
store version or pass plan is written, so no pass ever runs, and the item is not
a failure (no ticket, no tray alarm). A copy of the same bytes dropped into the
inbox again is parked in `skipped/junk/duplicates/` (cause `junk_redropped`),
never reprocessed (`skipped/silent/duplicates/` for a silent one).

- `wax retry <item>` releases a false positive: the audio moves from
  `skipped/junk/` (or `skipped/silent/`) back to the inbox and a `junk_override`
  transition makes every stage skip that item from then on, silence included. A
  very quiet recording is normally lifted by the quiet-speech probe (above), and a
  retry goes through that probe too; no `--force`.
- **An empty transcript is decided by the measured level, not by length.**
  Silent audio is `junk_silent` (normally caught before ASR; the adapter
  re-measures if it was not). An empty transcript from audible audio is an ASR
  problem: the item fails as `asr_empty_output` (`failed`, audio stays in the
  inbox, `wax retry <item>` is the right verb) whatever its length. Duration (120 s)
  only decides when the level cannot be measured, and a short audible empty phone
  call (line noise, a hang-up) stays `junk_empty`. CJK text is counted per
  character, not per space.
- Silence is a source problem, so it is loud in the right places: `wax status`
  prints `silent  N silent recording(s) parked (not transcribed): <names> -> check
  the mic/input` for the last 24 h (and `--json` carries `silent {count, recent,
  more, sources}`); one desktop notification, `Wax: recording is silent` (normal
  urgency, once per intake source until an audible item from it re-arms it); and
  waxd's `source_silent` condition when two silent recordings in a row came from
  one source with nothing audible since (cleared by the next audible item). The
  measured levels are stored on the item (`items.audio_mean_db`, `audio_max_db`).
- A failed move into the vault fails the item (`transcribe_failed`, staged note
  kept in `var/logs/<item>/`); it never records a note outside the vault.
- `WAX_JUNK_GATE=0` (also `false|no|off`) turns both stages off for new work in
  that process. Rule changes live in `prune.classify`,
  one definition shared with the nightly prune.
- The gate fails open: a missing call row, a failing calls lookup or an
  unreadable note means "not junk" and the item carries on.
- `wax transcripts prune` stays as the backstop for what only a title or summary
  reveals ([transcriptions-store](transcriptions-store.md#pruning-junk-notes)).
- To find rejections: `sqlite3 "file:$HOME/HeyMa/var/wax.db?mode=ro" "SELECT
  subject, cause_code, evidence FROM transitions WHERE machine='item' AND
  cause_code LIKE 'junk_%'"`, or `ls ~/HeyMa/skipped/junk`.

## Diarization

`diarization` is a normal pass (see [passes/catalog](passes/catalog.md)): kind
`diarization`, `after: [classification]`, `when: classification not_equals
monolog`, timeout 86400 s, `body_mutation: compare-and-replace`. A transcript
classified `monolog` skips with `condition_unmet` (operator order 2026-10-27);
`meeting`, `phone_call`, `other` or a missing classification (a failed pass or a
v2 abstain) still diarizes, so a classifier outage never costs speaker
attribution.

| Fact | Value |
|---|---|
| Model | NVIDIA Sortformer, through the tracked, side-effect-free `wax.diarization_sortformer` adapter (the vendored `whisperlivekit` is gone) |
| Inference | NeMo's own `forward_streaming` over the whole file (it owns chunking, context and the speaker cache) with the model card's high-latency batch setting (`chunk_len 340`, right context 40). Mel features are computed on the CPU, because NeMo's GPU STFT costs about 1 GB of VRAM per audio hour; the 83-minute 1878 peaked at 0.97 GB. About 10 s per hour of audio. Never hand-roll `forward_streaming_step` again: the old one-second loop mis-stated its context and overrode `subsampling_factor`, which smeared turns and invented speakers (2026-11-09) |
| Turns | A frame is speech only when a speaker's probability clears 0.5 (`wax.speaker_attribution.turns_from_frames`); silence belongs to nobody |
| Attribution | **Per word, not per segment.** The pass force-aligns the stored ASR text to the audio (`wax.word_alignment`, torchaudio MMS_FA, ~1.2 GB, cached as `~/.cache/torch/hub/checkpoints/mms_fa_ctc_alignment_mling_uroman.pt`), gives each word the speaker it overlaps, absorbs one-word flickers and splits a Whisper segment where the speaker changes. Speakers are numbered by first word, so labels have no gaps. Without the aligner it interpolates word times by length (worse, never fatal); evidence `segments_word_aligned` of `segments` shows which |
| Whisper word timestamps | **Off on purpose.** With 5.2 GB free (above the 5 GB floor) large-v3 decoded fine and OOMed with `word_timestamps=True`; alignment runs after Whisper exits instead |
| Runtime | `~/HeyMa/.venv-diarization` (`DIARIZATION_PYTHON` overrides). Rebuild a deleted or damaged one with `mise run wax:diarization:install` (`components/wax/deploy/install-diarization`) |
| Device | **Required and GPU-strict by default**: `WAX_DIARIZATION=1`, `WAX_DIARIZATION_DEVICE=cuda`. Independent of Whisper's device, so an ASR CPU retry cannot move Sortformer off CUDA |
| Input | The durable timed ASR (`logs/<item>/asr.json`, checked against the item's `source_sha256`). It never repeats Whisper |
| Output | `diarized: true`, `diarization-requested`, `diarization-device-requested`, `diarization-device` (the proven device, with GPU name) and a replaced body. Requested and actual device are recorded |
| Human edits | If the body hashes to neither the ASR render (`body_sha256`) nor the body Wax last wrote (`wax_body_sha256`, advanced by a pass `body_replace` only over a body Wax already vouched for; rows older than 2026-12-17 vouch only for the ASR render), the pass records `skipped`/`human_edits` and leaves the human text |
| Late retry | A retry after an earlier failure (CUDA OOM) usually finds the body already edited by `dictionary-correction` and `voice-id`. That is Wax's text, so the pass re-renders from `asr.json` and returns `body_rebuilt`; the runner marks every other completed body pass `failed`/`body_rebuilt` and re-runs them (dictionary-correction, voice-id, a summary) in plan order, because a rebuild erases them all. Before 2026-12-17 this skipped as `human_edits` and the note stayed undiarized |
| GPU busy | The 3090 is shared (ComfyUI renders, Ollama, Vinyl, TTS). With under `gpu_min_free_mib` (3500) free the pass records `gpu_busy` without loading Sortformer, and a CUDA OOM at load is recorded `gpu_busy` too. The sweep re-drives it on a 96-attempt budget (about a day), not 3. Find the holder with `nvidia-smi` and, for ComfyUI, `docker logs -t comfyui` (`loaded partially; N MB usable`) |
| Failure | Raises `diarization_failed` for anything else (a CUDA OOM is `gpu_busy`, above). Needs about 3000 MiB free VRAM for Sortformer plus ~1.3 GB for the aligner (an aligner OOM only degrades to interpolation); on 2026-11-05 the 3090 had 7.6 GB free |
| Doctor proof | `wax doctor` and `doctor.sh` run a **real Sortformer CUDA forward pass**, not an import-only check |

Body edits by passes other than speaker labelling no longer mark a transcript as
diarized (2026-11-04). A recurring trap: with a stale `diarized: false` do not
re-run ASR; run `wax ep run diarization <item>` (a frozen plan, per
[passes/index](passes/index.md)).

Transcripts diarized before 2026-11-09 carry the old loop's turns and
segment-level blocks (two people in one block, the next block starting
mid-sentence). Re-running `diarization` re-renders from `asr.json`, so it
drops dictionary corrections (run `dictionary-correction` after it) and it
skips a hand-edited body (`human_edits`). To compare without touching the
note, load `scripts/transcribe.py` in `.venv-diarization` and call
`diarize_local`, `align_words`, `to_markdown`, as the pass does.

## Dual-channel phone calls

A Telnyx dual-channel recording puts our side (Groundwire's SIP leg, labelled `Me`) on
channel A and the other party on channel B, in both directions (inbound verified
2026-11-11, see [calls](calls.md)), so the carrier already knows who spoke. `scripts/transcribe.py` then
transcribes each channel separately and interleaves by time, which cannot flip a
speaker mid-sentence the way Sortformer over a mono mixdown can
(`components/wax/src/wax/channels.py`).

| Rule | Detail |
|---|---|
| Detect | File name starts `telnyx-` and **not** `telnyx-vm-` (voicemails are mono); exactly two audio channels; **both** channels above -60 dB RMS (old one-sided recordings have ~-90 dB digital silence on channel 1, so they take the mono path) |
| Labels | The call's two parties (`wax.calls.channel_parties`), else `Channel A`/`Channel B` |
| Stamps | `channel-attributed: true` and `diarized: true` on the note (mirrored to `wax.channel_attributed`) |
| Downstream | The `diarization` pass reports `skipped`/`channel_separated` instead of running Sortformer, before it spawns the GPU venv |
| Language | One call is one language: the second channel is pinned to the first's language when its probability is at least 0.6 |
| Rollback | `WAX_CHANNEL_SPLIT=0` |

Call identity and the call log are in [calls](calls.md); Telnyx audio intake is
in [intake](intake.md).

## Failure signatures

| You see | It is | Go to |
|---|---|---|
| Every transcript `diarized: false`, no error anywhere | Diarizer runtime broken or deleted (shape 3), or the transcriber is a second checkout (shape 2) | `doctor.sh --layer transcription`; [incident log](../subskills/doctor/references/incident-log.md) 2026-08-12 and 2026-08-21 |
| Item `suspect`, `*.suspect.md` beside the note | Sanity gate | table above |
| Item `failed` with `transcribe_failed` | The child exited non-zero, produced no path, or could not publish; read `logs/<item>/transcription.<n>.log` | `wax retry <item>` after the cause |
| Item `failed` with `asr_empty_output` | The audio is audible but the transcriber returned no words (`EMPTY TRANSCRIPT ... audible audio`): suspect ASR, not the mic | `wax doctor`, then `wax retry <item>` |
| Item `skipped` with `junk_silent`, audio in `skipped/silent/` | The recording's input was silent (mean below -60 dB) and either flat (no speech to lift) or its gained copy transcribed to no words | check the mic/input on the recording device and re-record; for an item parked before 2026-11-19 (no quiet-speech probe yet), `wax retry <item>` runs it through the probe |
| Note has `wax.input_gain_db`; `wax status --json` `silent.quiet.count` > 0 | Quiet input: speech arrived 35-50 dB too low and was transcribed from a gained copy | raise the input level on that device (System Settings → Sound → Input on a Mac); the transcript is fine |
| ASR running on CPU | VRAM floor not met for 30 s (ComfyUI or vexa holding the GPU) | `nvidia-smi`; wait or free the GPU |
| Diarization failed x3, exhausted | CUDA out of memory at Sortformer load | the HEYMA-10 recipe in the incident log: bounded retry only with at least 3000 MiB free |
| Two checkouts reported | The check resolved PATH instead of the daemon's pin | [the doctor procedure](../subskills/doctor/SUBSKILL.md) |

For how the `diarization` pass sits among the others, see
[passes/index](passes/index.md).
