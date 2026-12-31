# Capture: recording, the hotkey, sentinels, salvage and the guard

Recording is owned by `waxd`. It starts one `ffmpeg` in its own transient
systemd scope, writes 60-second Opus segments into `stream/`, and on stop
finalizes them into one `.ogg` in `inbox/`. State is recomputable from disk by a
cold process after a SIGKILL. Verified against `components/wax/src/wax/{capture,
sentinel,state}.py` on 2026-11-05. Design of record:
`components/wax/docs/WAX-DESIGN.md`.

## Commands

```
wax rec start [--label L] [--bitrate 32k]   # begin a capture (hotkey trigger when run by wax-toggle)
wax rec stop [rid]                          # orderly stop + finalize into inbox/
wax rec toggle                              # under a lock: recording -> stop; ready -> start; else refused (exit 2)
wax rec cancel [rid]                        # stop and discard: segments go to recovered/canceled/<rid>
wax rec salvage [rid]                       # rescue an error-partial capture into inbox/
wax rec quiesce                             # idempotent session-shutdown hook; idle is success
wax rec list                                # rid, segment count and bytes for each capture still on disk
wax state [stream|inbox|both] [--cold]      # derive the state machines from disk (cold is the default)
wax split [run] [TARGET] [--dry-run]        # cut a recording left running at the end of the meeting (below)
wax split submit SPLIT_ID SEG...            # release held parts into inbox/
wax split list [SPLIT_ID]                   # held splits
```

There is **no `wax reset` command**; older notes that mention one are wrong.
`wax state` and `wax status` exit 2 when the stream is `error` or
`error-partial`, which is a capture fault and not a broken CLI.

## Live tap

`wax live [--follow] [--since SECONDS]` reads the active capture without changing it and emits state and transcribed speech as JSON lines. `--follow` waits for captures; without it the command processes the requested lookback and exits. The default lookback is zero. It sends speech to the local server at `WAX_LIVE_ASR_URL` (default `http://127.0.0.1:8766/v1/audio/transcriptions`); results are ephemeral, not the transcript of record. The segment muxer flushes packets during recording, so complete pages of the active segment are readable before it closes. A partial trailing page may not yet decode.

## The stream state machine

`wax state stream --json` returns `state`, `clause`, `cause_code` and
`evidence`. Five states:

| State | Meaning | `cause_code` examples |
|---|---|---|
| `ready` | No sentinels, no partials, preflight ok. | none |
| `recording` | `rec.json` present, no `.stop`, encoder alive. | none |
| `not-ready`, clause `a` | A stop was requested and the finalizer is alive within its deadline. Wait. | `finalizing` |
| `not-ready`, clause `b` | The stream is clean but the preflight failed. The cause is the first problem. | `no_default_source`, `default_source_absent`, `disk_unreadable`, `disk_low`, `not_writable:stream`, `not_writable:inbox` |
| `error-partial` | A capture exists but ended wrongly. | `uninstructed_exit`, `finalizer_died`, `finalize_deadline_expired`, or the `fin.json` reason (default `finalize_failed`) |
| `error` | Capture artifacts with no `rec.json`, older than 10 s. A human must adjudicate. | `orphan_partial` |

The clause values are `"a"` and `"b"`; older docs spelled them `a-finalizing`
and `b-incapable`, and the cause codes `inbox_unwritable` and
`stream_unwritable`. Those names are stale.

**`wax rec start` refuses unless the stream is `ready`**: it raises "stream is
'<state>' (<cause>), refusing to start". An older claim that start "never
refuses because of residue" is wrong (2026-11-05). So a leftover partial
blocks recording until you clear it with `salvage` or `cancel`.

The inbox machine is separate (`ready-and-waiting`, `ready-and-active` including
queued work, `error` with `stranded_work` (a dead worker) or `failed_items` (only failed items sit in the inbox; see the [glossary](cli.md#what-each-directory-and-each-word-means)), `stopped`/`scheduler_disabled`). It is
about processing, not capture; see [intake](intake.md) and
[system-map](system-map.md).

## Sentinels: the evidence that outlives the daemon

Two writes bracket every capture, both fsynced with the directory entry:

| File in `stream/` | Written | Means |
|---|---|---|
| `<rid>.rec.json` | before the first audio byte | Identity of the capture (pid, source, codec, bitrate, segment length). A partial can never exist without it. |
| `<rid>.stop` | before any signal is sent | An instructed stop, with `owner_pid` and `deadline_epoch`. Its absence beside a dead encoder is the definition of `error-partial`. |
| `<rid>.fin.json` | when finalization ends | Durable outcome (`ok` or a `reason`). |
| `<rid>.segs/seg-NNNNN.ogg` | continuously | 60-second Opus segments (`WAX_SEGMENT_SECONDS`). |
| `<rid>.ogg.partial` | only while finalizing | The concatenation; it exists only for the length of the finalize. |

`rid` is `YYYYMMDD-HHMMSS-<6 hex>`. The finalizer has `FINALIZE_DEADLINE_S` =
**180 s** (older docs say 45 s). Past the deadline, or with a dead finalizer,
the stream becomes `error-partial`. Transitions come from `Popen.wait()` and
`renameat2()`'s return value, never from `stat()`, which is why `stream/` and
`inbox/` must be one filesystem.

## Recovery

| Situation | Do | What happens |
|---|---|---|
| `error-partial` and the audio matters | `wax rec salvage <rid>` | Segments are concatenated into `inbox/<stem>-salvaged.ogg`; every original segment and sentinel moves to `recovered/orphans/<rid>`. It never deletes evidence. |
| `error-partial` and the audio does not matter | `wax rec cancel <rid>` | Segments move to `recovered/canceled/<rid>`; nothing reaches the inbox. |
| Stream `error`, `orphan_partial` | Read the artifacts named in `evidence`, then salvage or move them by hand | Wax refuses to guess; this needs a human. |
| `not-ready` clause b | Fix the named preflight problem (a PipeWire source, free space, permissions) | Clears on the next state read. |
| A recording ran for hours after the meeting | `wax split --dry-run`, then `wax split` | Cut at the end of the meeting from the waveform; parts are held until `wax split submit`. Exit 3 means no safe boundary |
| Item stuck after salvage | `wax drain`, then [passes/index](passes/index.md) | Salvaged audio is an ordinary inbox item. |

The 2026-08-22 incident (a GDM restart stranded a 23-hour capture; all 1,381
segments were valid) is in
[the incident log](../subskills/doctor/references/incident-log.md). The salvaged
recording was then parked under `skipped/overduration/` by the duration cap; see
[transcription](transcription.md).

## Splitting a recording left running (`wax split`)

You forgot to stop, and the capture ran for hours after the meeting. `wax split`
proposes a sustained trailing-quiet boundary **from the waveform alone** (ffmpeg
to mono PCM, RMS in dBFS, an adaptive noise floor; ASR, transcripts, diarization
and LLMs are never inputs) and cuts there. Quiet is an acoustic observation, not
proof that a meeting ended. It works on three kinds of target:

| Target | What happens |
|---|---|
| The capture still recording | Detect on the completed segments first. No boundary: exit 3 and **the capture keeps recording**. A boundary: under the CLI capture lock (`var/waxd.lock`) it orderly-stops the encoder (`q`, as `wax rec stop`) and finalizes into `skipped/split/<rid>/` instead of `inbox/`, re-detects on the finalized file, then cuts. It never restarts a capture |
| An item in processing (`pending`, `archived`, `transcribed`, `enrichment_pending`) | Detect first (read-only). A boundary: fence **this item only** (`item_fences`), stop its tracked child processes (the transcriber, a pass) as process trees, wait for the item's flock (the worker holds it for the whole item, so getting it proves in-flight work settled; `--halt-timeout-s` bounds the wait, and on timeout the fence is lifted and nothing is cut), then cut and mark the item `skipped` (cause `split`). A late worker result is refused at every commit point; a transcript the child already wrote is moved to `recovered/split-late/`, never into the vault. The queue and other items are untouched |
| A queued, finished or archived item | Same cut. A `complete` item is not fenced and its transcript is untouched |

`wax split --dry-run` reports the proposed boundary and changes nothing. **Run it
before a live split.** On 80 real recordings the defaults found none of 15 likely
overruns and made 1 false cut, and a false cut ends a live capture (limits in
`components/wax/docs/WAX-SPLIT.md`).

**Restart waxd after deploying the fence.** A waxd started before it (check: its
`var/state.json` `daemon` block has no `capabilities`) cannot honour the fence, so
`wax split` refuses to halt an item under it (exit 2, "restart waxd first",
nothing fenced or moved). Live captures, `--dry-run`, `complete` or `skipped`
items and a host with no daemon are unaffected. A new waxd advertises
`daemon.capabilities: ["item-fence/1"]` on its socket and in `state.json`.

What you get back: the selected recording, the parts with their time ranges, the
capture state before and after (live), and the processing disposition (item
state before and after, whether it was fenced, what was halted, where the
original is). Derived parts are **held**: they enter processing only through
`wax split submit` (or `--submit`), which copies them into `inbox/` so the usual
path applies (archive and verify in S3, then transcribe). The source view and every part are kept;
nothing is deleted and no transcript is overwritten. For a live source, the view
can be incomplete if the encoder exit status is unknown; the raw evidence is kept separately.
Each split has `split.json` (source item or capture, source sha256, detection
parameters, each part's start and end seconds, sha256, and where it went) and
`split_segments` ledger rows.

The live split fails closed if shutdown is known abnormal or any stopped segment is unreadable (including an
empty tail): the stopped capture remains `error-partial`, with its segment bytes
and sentinels in `stream/`; no complete original or split is claimed. Use
`wax rec salvage <rid>` to recover the readable portion and preserve all segment
evidence under `recovered/orphans/`; that salvage can be incomplete. When a non-parent
cannot observe exit status, the probeable remux can be split but `encoder_stop=unknown`
and `complete_original=false` explicitly warn it may be incomplete. All raw segments
and sentinels are preserved under the reported `raw_evidence` path even on success.

Submission is serialized per split. A durable intent and private inode anchor
permit a retry to reconcile a handoff even if the worker has moved the file and
registered that same inode in the ledger. If identity cannot be established,
submission refuses and asks for inspection rather than making another copy.

**No boundary is a result, not a failure of nothing**: continuous activity or a
flat hum (`no_contrast`), silent or all-quiet input (`no_activity`), only
ordinary pauses (`no_sustained_quiet`), a long quiet followed by more meeting
(`quiet_not_trailing`), too little before it (`too_little_activity`) or a short
file (`too_short`) all exit 3. Initial detection touches nothing; see the
post-stop exception below. Limits: a loud overrun (TV,
music, a noisy fan) reads as activity and gets exit 3; one cut only; cut edges
are lossless stream copies, so they land on codec pages (up to about a second of
overlap or gap inside the quiet run). The `session ended` event of a held
finalization still names `inbox_path` although the file is in the hold.
Full design, thresholds and policy: `components/wax/docs/WAX-SPLIT.md`;
evidence: `components/wax/docs/evidence/heyma-18/`. Not covered: the unsplit
original is not uploaded to S3 by `wax split` (`wax archive <path>` if it exists
only locally).

Acceptance rerun (2026-11-14):
`components/wax/docs/evidence/heyma-18/acceptance-2026-11-14/README.md` retains
deterministic fixture timelines and actual CLI/capture/processing results.
Those synthetic acoustic labels do not establish recall on human meetings.
The live path detects twice. If the authoritative view has no boundary, exit 3
releases it to `inbox/` only when completeness was proven; an unknown-stop view
stays in `skipped/split/<rid>/` with `capture-recovery.json`. A post-finalize
analysis, cut or manifest failure exits 2 and holds the view there too; stderr
names the view, stop status, completeness, raw evidence and receipt, or says
receipt creation failed. Inspect the receipt, retained raw evidence and any
partial manifest before deciding whether to process; do not blindly submit
leftover parts. The capture has already stopped. Check the returned capture
state and `changes`, not just the exit code.

Quality followup: the transcriber now writes to a unique private per-attempt
output, not directly into the vault. If split kills it after a note write but
before stdout, that private output is still preserved under
`recovered/split-late/output-*/`. No unrelated or preexisting vault note is
searched for, moved or overwritten. See [transcription](transcription.md).

## An abandoned capture is stopped by waxd

The record hotkey is a **toggle**: while a capture is `recording`, the next press is a stop. A capture nobody
is using therefore turns the press that was meant to start an interview into a stop of the ghost. This happened
on 2026-11-18: a muted Yeti recorded 16 h (17:18 to 09:27, 98.4% silent) and the 09:27 press stopped it, so the
interview was missed (the 58,147 s file then parked under `skipped/overduration/`). waxd already logged
`capture_silent`, but that condition is a "silent right now" bit and flapped warn/cleared all night, because
every noise blip prints a `silence_end`. Nothing acted on it.

waxd now stops it (`components/wax/src/wax/abandon.py`, wired in `Daemon._check_silence`):

| Piece | Behaviour |
|---|---|
| Evidence | The encoder's `silencedetect` lines (-50 dB, d=5 s) in `var/logs/<rid>/encoder.log`, replayed from the top every time the monitor starts, so a waxd restarted mid-capture decides exactly as one that never died. |
| Clock | The encoder's own timeline, never waxd's wall clock: `silence_start`/`silence_end` pts, and `Opening '...seg-N.ogg'` lines (segment N opened means at least N x `segment_seconds`). An open silence extends to that "now". A suspended machine stops the clock with the audio. |
| Verdict | The silent **fraction** of the trailing window, not a bit: abandoned when the capture is at least one window long and the fraction is at least the threshold. Blips of audible noise cannot make it flap. |
| Knobs | `WAX_ABANDON_WINDOW_S` (default **3600**; `0` disables), `WAX_ABANDON_SILENT_FRACTION` (default **0.97**). Read at waxd start, so a change needs a waxd restart (not while a transcription runs). |
| Action | The ordinary stop, the same path as `wax rec stop`: capture lock (`var/waxd.lock`), state re-read under it (a capture already stopped or replaced is left alone), then `capture.stop(rid, reason="abandoned_silent")`. Finalize runs, the file lands in `inbox/`, and the junk gate / `wax split` handle the content. Audio is never deleted. |
| Evidence trail | The `stream` transition `recording -> not-ready` in the ledger has cause `abandoned_silent` and the numbers in `evidence`; the `<rid>.stop` sentinel carries `reason` and `detail`, and `wax state stream` shows "stop requested by waxd (...)" while finalizing. The journal has `capture_abandoned` and `abandoned capture <rid> stopped`. `state.json` stream carries `silent_fraction`. |
| Notice | A critical desktop notification "Wax: stopped an abandoned recording" with the percentage, the window and the inbox file name. A failed stop notifies "could not stop" and is retried every 5 minutes, never at 1 Hz. |
| Restart | The stop finalizes on a thread of waxd itself, so `quit()` (SIGTERM, restart) waits up to 60 s for it rather than killing the finalizer. The ledger note is written after the stop sentinel exists, so a stop that fails early leaves no false `not-ready` row. An `encoder.log` that appears after the stream turns `recording` is still picked up. |

Why those defaults: of the 32 real captures at least 60 min long in `var/logs` (2026-11-19), the worst trailing
hour of 28 stayed below 0.33 silent, and the other four (three forgotten-to-stop overruns and the 16 h
incident) reached 0.978 to 1.000; nothing lies between, so the threshold is a margin, not a tuning. A meeting's 5 to
30 s pauses, even a 20 minute break, stay far under it, and four minutes of talk inside a long quiet keeps the
verdict off until it scrolls out of the window. The 16 h incident capture would have been stopped at about 74 min.
The cost of a false stop is bounded: the stopped audio is kept, the trailing hour was at least 97% silent at -50 dB
anyway, and the notification says why. Caveat: a mic set so low that real speech sits below -50 dB reads as
silence (the HEYMA-38 quiet-speech class); fix the input level, or raise the window.

**Prove it live without touching the real recorder:** `components/wax/tools/capture-sandbox [WINDOW_S]`
(default 120). It loads a null sink (a guaranteed-silent source) and runs a second waxd on a throwaway
`WAX_ROOT` with that window. Only the sandbox processes see the null sink as their default source, through a
private `pactl` shim. The sandbox has no tray, no transcripts store and NATS pointed nowhere. The script starts
a capture and waits for the `abandoned_silent` stop, then prints the stream transitions and tears everything
down. It exits 0 on PASS. The sandbox pipeline is paused, so nothing reaches S3, the vault or the live ledger.
The real default source and any live capture are untouched. The silent-intake half (`junk_silent`) is verified
on the live inbox instead, by dropping a synthetic silent file into `inbox/`. That parks it under
`skipped/silent/` and shows `input audio silent` in `wax doctor` for 24 h, so name the file `*selftest*` to make
the warning self-explanatory. Last run: 2026-11-19, PASS at 60 s and 120 s windows.

## The capture guard

`wax-capture-guard.service` (user unit, enabled and active on 2026-11-05) is a
oneshot, `PartOf` `graphical-session.target`, whose `ExecStop` runs
`~/HeyMa/bin/wax rec quiesce --json` with `TimeoutStopSec=10min`. An orderly
graphical-session stop (which removes D-Bus and PipeWire, killing ffmpeg's
Pulse source) therefore finalizes an active capture first. A plain `waxd`
restart does not stop the encoder scope, because the encoder is a transient
scope that outlives the daemon by design.

`quiesce` stops only a `recording` or `not-ready` stream, treats `ready` as
success, and refuses other states. The doctor's `capture-guard-active` check
requires the unit to be active and to invoke this checkout's `rec quiesce`.

## The record hotkey

| Piece | Value (verified 2026-11-05) |
|---|---|
| Binding | GNOME custom keybinding `custom3`, "Wax record toggle", `<Control>backslash` (`Ctrl+\`) |
| Command | `/home/delorenj/.local/bin/wax-toggle`, a symlink to the tracked `components/wax/bin/wax-toggle` |
| What it runs | the `wax` beside its own resolved path, never a PATH lookup (`/usr/bin/wax` is a stale 2026-09-03 root-owned copy) |
| Feedback | a desktop notification for every outcome, including refusals |
| Dispatcher | `org.gnome.SettingsDaemon.MediaKeys.service`; if the shortcut does nothing, restart the owning *target*, not the service |

```bash
dconf read /org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/custom3/binding
systemctl --user restart org.gnome.SettingsDaemon.MediaKeys.target   # the service has RefuseManualStart=true
```

A second binding, `vinyl` (`<Control>BackSpace`, `/usr/bin/vinyl-toggle`,
"Vinyl dictation"), is **not Wax**. "I dictated a lot and there are no
transcripts" means check intake and the vinyl hub skill first
(`components/vinyl/skills/vinyl/SKILL.md`), not the pipeline. The evdev hotkey
design in WAX-DESIGN.md was never built.

## HeyMa window: Telephony is separate from recording

The native window adds a Telephony page beside Settings and Logs (`heyma --page telephony`), described in [telephony](telephony.md). It is a default-off/shadow call-policy view, not the Wax microphone. Local ringing is opt-in and owned by the tray (the HeyMa tray on big-chungus, see [shell](shell.md)); shadow would-block matches are not actually rejected or muted. The Wax red recording indicator keeps its original capture meaning.

## Where the audio goes next

A finalized recording lands in `inbox/`, the one work queue. From there the
worker archives it to S3 first ([archive](archive.md)), transcribes it
([transcription](transcription.md)), runs the passes
([passes/index](passes/index.md)) and parks it under `archive/YYYY/MM`. Other
ways audio reaches `inbox/` (Syncthing `dropoff/`, Telnyx, PDFs) are in
[intake](intake.md). The doctor's capture layer and its playbook pointer are in
[the doctor procedure](../subskills/doctor/SUBSKILL.md).
