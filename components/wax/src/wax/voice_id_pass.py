"""voice-id pass: fingerprint each speaker, match the voice registry, register strangers.

For every speaker in a transcript (the diarizer's `Speaker N`, a call's two
channels, or the whole recording when nobody was diarized) the pass:

1. fingerprints the speaker's speech with TitaNet in the diarization venv
   (`voiceprint.fingerprint_item`); a rerun reuses the fingerprints it stored;
2. matches the fingerprint against every registered voice (`voices`);
3. **matched** a known voice: records the sighting, keeps the recording as a new
   exemplar when the match is strong and adds something, and relabels a generic
   `**Speaker N (mm:ss):**` turn with the voice's name once the voice has one;
   **new** (nothing close, and enough clean speech): registers a voice, writes its
   note and clip in `~/d/Voices/`, and notifies you to name it;
   **uncertain** or **too short**: records the sighting and changes nothing.

What is known for certain comes before any matching (`voiceprint.decide`):
channel A of a call is our own leg in both directions (verified 2026-11-11),
so it is the owner (`WAX_VOICE_OWNER`); a call's far channel labelled with a
contact name is that contact (registered named, no notification); a recording
with a single voice (a voice memo) is the owner when it sounds enough like him.
That is also how the owner's desk-mic voice is learned from his phone voice.

Thresholds were measured on this vault's own recordings (2026-11-11); see
`skills/heyma/references/passes/voice-id.md`.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import component, frontmatter, ledger, paths, privacy, provider, sanity, voice_context, voiceprint, voices

WHOLE = "(whole recording)"


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def thresholds() -> voiceprint.Thresholds:
    """The measured defaults, each overridable as WAX_VOICE_<FIELD> (e.g. WAX_VOICE_MATCH=0.65)."""
    base = voiceprint.Thresholds()
    return voiceprint.Thresholds(**{f: _env_float(f"WAX_VOICE_{f.upper()}", getattr(base, f))
                                    for f in base.__dataclass_fields__})


# ---- where each speaker talks ------------------------------------------------

def regions_for(body: str, asr: dict | None, duration: float) -> tuple[str, dict]:
    """(mode, {label: {"channel", "spans"}}) for the speakers in this note."""
    result = (asr or {}).get("result") or {}
    if result.get("channel_separated"):
        labels = list(result.get("channel_labels") or [])
        per_channel = voiceprint.segment_regions(result.get("segments") or [])
        regions = {}
        for channel, spans in sorted(per_channel.items()):
            label = labels[channel] if channel < len(labels) else f"Channel {channel}"
            regions[label] = {"channel": channel, "spans": spans}
        return "channels", regions
    turns = voiceprint.parse_turns(body)
    if turns:
        return "turns", {label: {"channel": None, "spans": spans}
                         for label, spans in voiceprint.turn_regions(turns, duration).items()}
    spans = [(s["start"], s["end"]) for s in result.get("segments") or []
             if s.get("start") is not None and s.get("end") is not None]
    if not spans and body.strip() and duration > 0:
        # No timed ASR kept (most notes before October): the whole recording is the voice. The
        # fingerprint child cuts it to the signal's real length and drops the windows that disagree.
        spans = [(0.0, float(duration))]
    return ("whole", {WHOLE: {"channel": None, "spans": spans}}) if spans else ("none", {})


def quotes_for(body: str, label: str, limit: int = 3) -> list[str]:
    """A few of the speaker's own lines, for the voice note."""
    out = []
    pattern = re.compile(rf"^\*\*{re.escape(label)} \([0-9:]+\):\*\* (.+)$", re.M)
    for m in pattern.finditer(body):
        text = m.group(1).strip()
        if len(text.split()) >= 6:
            out.append(text if len(text) <= 240 else text[:237] + "…")
        if len(out) >= limit:
            break
    return out


def first_at(body: str, label: str) -> str:
    m = re.search(rf"^\*\*{re.escape(label)} \(([0-9:]+)\):\*\*", body, re.M)
    return m.group(1) if m else "00:00"


def relabel(body: str, renames: dict[str, str]) -> str:
    """Rename speaker turn labels; only `**Label (ts):**` turn heads change."""
    for old, new in renames.items():
        if old != new:
            body = re.sub(rf"^\*\*{re.escape(old)} \((?=[0-9:]+\):\*\*)", f"**{new} (", body, flags=re.M)
    return body


# ---- the GPU half ----------------------------------------------------------------

def fingerprint(audio: str, regions: dict, clip_dir: str | None) -> dict:
    """Run voiceprint.fingerprint_item in the diarization venv."""
    python = Path(os.environ.get("DIARIZATION_PYTHON") or (component.ROOT.parents[1] / ".venv-diarization/bin/python"))
    spec = {"audio": audio, "regions": regions, "clip_dir": clip_dir}
    code = ("import sys,json; sys.path.insert(0,sys.argv[1]); from wax.voiceprint import fingerprint_item; "
            "print('VOICEPRINT ' + json.dumps(fingerprint_item(json.loads(sys.stdin.read()))))")
    result = subprocess.run([str(python), "-c", code, str(component.ROOT / "src")], input=json.dumps(spec),
                            text=True, capture_output=True, timeout=3600)
    if result.returncode:
        raise RuntimeError((result.stderr or "voiceprint child failed")[-800:])
    lines = [line for line in result.stdout.splitlines() if line.startswith("VOICEPRINT ")]
    if not lines:
        raise RuntimeError("voiceprint child printed no result")
    return json.loads(lines[-1][len("VOICEPRINT "):])


# ---- the pass ----------------------------------------------------------------------

class AudioMissing(RuntimeError):
    pass


def main(md: Path, item_id: str) -> dict:
    fm, body = frontmatter.read(md)
    digest = hashlib.sha256(body.encode()).hexdigest()
    row = ledger.connect().execute(
        "SELECT i.path, t.asr_path, t.audio_duration FROM items i LEFT JOIN transcripts t USING(item_id) "
        "WHERE item_id=?", (item_id,)).fetchone()
    if not row or not row["path"] or not Path(row["path"]).exists():
        raise AudioMissing(f"no local audio for {item_id}")
    asr = None
    if row["asr_path"] and Path(row["asr_path"]).exists():
        asr = json.loads(Path(row["asr_path"]).read_text())
    duration = float(row["audio_duration"] or fm.get("audio-duration-seconds") or 0) or 1e9
    conn = voices.connect()
    rows = voices.sighting_rows(conn, item_id)
    # Work on the diarizer's own labels: names this pass wrote earlier come back off their turns,
    # so every speaker is judged again on its own and a name it no longer believes is withdrawn.
    work, unfolded = unfold(body, rows)
    mode, regions = regions_for(work, asr, duration)
    if not regions:
        return {"wax_ep_version": 1, "frontmatter": {}, "state": "skipped", "reason_code": "no_speech"}

    t = thresholds()
    domain = "call" if mode == "channels" or telephone(row["path"]) else "room"
    owner = os.environ.get("WAX_VOICE_OWNER", "").strip() or None
    cached = {(r["label"] if r["label"] in unfolded else r["rendered"]): r for r in rows}
    folded = _folded(rows, unfolded)
    refresh = os.environ.get("WAX_VOICE_REFINGERPRINT", "0") in ("1", "true", "yes")
    prints: dict[str, dict] = {}
    original: dict[str, str] = {}
    for label in regions:
        hit = cached.get(label)
        if hit and hit["vec"] is not None and not refresh:
            prints[label] = {"vec": hit["vec"], "seconds": hit["seconds"], "consistency": None, "clip": None,
                             "cached": True}
            original[label] = hit["label"]
    missing = {label: regions[label] for label in regions if label not in prints}
    with tempfile.TemporaryDirectory(prefix="wax-voice-") as clip_dir:
        if missing:
            # Quiet speech (items.audio_gain_db) is fingerprinted, and its naming clips cut,
            # from the same gained copy ASR heard, so a clip in ~/d/Voices is audible.
            with sanity.gained_audio(Path(row["path"]), ledger.audio_gain(item_id),
                                     paths.LOGS / item_id / "gain") as heard:
                found_prints = fingerprint(str(heard or row["path"]), missing, clip_dir)
            for label, fp in found_prints.items():
                fp["vec"] = np.asarray(fp["vec"], dtype=np.float32) if fp.get("vec") is not None else None
                prints[label] = fp
        evidence, found, renames, heard = {}, [], {}, []
        heads: dict[str, list[str]] = {}
        for who, at in TURN_HEAD_RE.findall(work):
            heads.setdefault(who.strip(), []).append(at)
        title = fm.get("title") or md.stem
        settings = voice_context.Settings.from_env()
        order = sorted(prints, key=lambda lb: -prints[lb]["seconds"])
        voices.merge_namesakes(conn)  # a voice you named the same as another is that person
        with voices.locked():
            registry = voices.load(conn)

            def decide(label: str) -> voiceprint.Decision:
                fp = prints[label]
                return voiceprint.decide(
                    label=original.get(label, label), mode=mode, channel=regions[label]["channel"], vec=fp["vec"],
                    seconds=float(fp["seconds"]), consistency=fp.get("consistency"), domain=domain,
                    voices={vid: v.exemplars for vid, v in registry.items()},
                    names={vid: v.name for vid, v in registry.items()}, owner=owner, t=t,
                    cached=bool(fp.get("cached")))

            # The voice alone first; then, outside any ledger transaction, the context for the
            # speakers it could not settle (`voice_context`).
            context, context_info = _context(fm, work, order, prints, regions, decide, registry, conn, item_id,
                                             domain, owner, t, settings, skip=folded)
            conn.execute("BEGIN IMMEDIATE")
            try:
                for label in order:
                    fp = prints[label]
                    vec, seconds = fp["vec"], float(fp["seconds"])
                    first = original.get(label, label)
                    d = decide(label)  # again, live: a voice registered for an earlier speaker counts
                    named_by = context.get(label)
                    if named_by is not None and d.verdict in ("uncertain", "new") and named_by.voice_id in registry:
                        d = voiceprint.Decision("context", named_by.voice_id, None, False, d.match)
                    m, verdict = d.match, d.verdict
                    voice = registry.get(d.voice_id) if d.voice_id else None
                    if d.register_as is not None:
                        voice_id = voices.new_voice_id(conn)
                        name = d.register_as or None
                        clip = voices.write_clip(Path(fp["clip"]), voice_id) if fp.get("clip") else None
                        voice = voices.register(conn, item_id=item_id, label=first, domain=domain, seconds=seconds,
                                                vec=vec, name=name, voice_id=voice_id,
                                                note=_note(voice_id, md, title, label, work, clip, name=name,
                                                           how=verdict))
                        registry[voice.voice_id] = voice
                        if not name:
                            found.append({"voice_id": voice.voice_id, "label": label, "title": title})
                    elif d.learn and voice is not None:
                        voices.add_exemplar(conn, voice, item_id, first, domain, seconds, vec)
                    rendered = label
                    if (voice is not None and voice.name and voice.status != voices.STATUS_IGNORE
                            and mode == "turns" and _ours(label, cached)):
                        rendered = voice.name
                        renames[label] = rendered
                    if voice is not None and voice.status != voices.STATUS_IGNORE:
                        heard.append(voice)
                    score = named_by.score if verdict == "context" else m.score
                    voices.record_sighting(conn, item_id=item_id, label=first, rendered=rendered,
                                           voice_id=voice.voice_id if voice else None, verdict=verdict,
                                           score=score, runner_up=m.runner_up, domain=domain, seconds=seconds,
                                           vec=vec, turns=heads.get(label) if mode == "turns" and label not in folded else None)
                    evidence[label] = {"verdict": verdict, "voice": voice.voice_id if voice else None,
                                       "name": voice.name if voice else None,
                                       "score": round(score, 3) if score is not None else None,
                                       "runner_up": round(m.runner_up, 3) if m.runner_up is not None else None,
                                       "cross_channel": named_by.cross if verdict == "context" else m.cross,
                                       "seconds": round(seconds, 1),
                                       "consistency": (round(fp["consistency"], 3)
                                                       if fp.get("consistency") is not None else None),
                                       "cached": bool(fp.get("cached"))}
                    if label in context_info.get("speakers", {}):
                        evidence[label]["context"] = context_info["speakers"][label]
                conn.execute("COMMIT")
            except BaseException:
                conn.execute("ROLLBACK")
                raise
    voices.notify_new(found)
    seen, links = set(), []
    for voice in heard:
        if voice.voice_id not in seen:
            seen.add(voice.voice_id)
            links.append(voice.link)
    result = {"wax_ep_version": 1, "frontmatter": {"voices": links},
              "evidence": {"mode": mode, "speakers": evidence, "registered": [f["voice_id"] for f in found],
                           "domain": domain, "thresholds": dataclasses.asdict(t),
                           "model": voiceprint.MODEL_NAME}}
    if context_info:
        result["evidence"]["context"] = {k: v for k, v in context_info.items() if k != "speakers"}
    new_body = relabel(work, renames)
    if unfolded:
        result["evidence"]["unfolded"] = sorted(unfolded)
    if new_body != body:
        result["body_replace"] = {"sha256": digest, "text": new_body}
    return result


def _context(fm: dict, body: str, order: list[str], prints: dict, regions: dict, decide, registry: dict, conn,
             item_id: str, domain: str, owner: str | None, t: voiceprint.Thresholds,
             settings: voice_context.Settings, skip: frozenset = frozenset()
             ) -> tuple[dict[str, voice_context.Candidate], dict]:
    """Ask Jev about every speaker the voice left uncertain (or would register) that a named voice
    could be. ({label: the candidate context names}, evidence). A failed Jev call names nobody,
    and says so in the evidence: the voice's own verdict stands."""
    if not settings.enabled:
        return {}, {}
    # A private voice is never put to the context either: the question would carry its name and the
    # titles of its recordings. Its own recordings are settled by the voice alone.
    private = privacy.private_voices(conn)
    names = {vid: (v.name if v.status != voices.STATUS_IGNORE and vid not in private else None)
             for vid, v in registry.items()}
    exemplars = {vid: v.exemplars for vid, v in registry.items()}
    pending: dict[str, list[voice_context.Candidate]] = {}
    shown: dict[str, str] = {}
    for label in order:
        fp = prints[label]
        d = decide(label)
        voice = registry.get(d.voice_id) if d.voice_id else None
        if voice is not None and voice.name and voice.status != voices.STATUS_IGNORE:
            shown[label] = voice.name
        if d.verdict in ("uncertain", "new") and fp["vec"] is not None and label not in skip:
            cands = voice_context.candidates(fp["vec"], domain, exemplars, names, t)
            if cands:
                pending[label] = cands
    if not pending:
        return {}, {}
    people = {c.voice_id: voice_context.profile(conn, c.voice_id, c.name, registry[c.voice_id].note_path, item_id)
              for cands in pending.values() for c in cands}
    state = voice_context.state(fm, body, pending, shown, people, owner)
    info: dict = {"asked": sorted(pending), "min_posterior": settings.min_posterior,
                  "min_context": settings.min_context, "speakers": {}}
    try:
        answers, decision = voice_context.ask(state, pending, people)
    except provider.ProviderError as exc:
        info["error"] = f"{exc.reason_code}: {str(exc)[:300]}"
        print(f"voice-id: context not consulted ({info['error']})", file=sys.stderr)
        return {}, info
    info.update({"model": decision.model, "request_id": decision.request_id})
    named: dict[str, voice_context.Candidate] = {}
    for label, cands in pending.items():
        v = voice_context.combine(answers.get(label, {}), cands, settings)
        info["speakers"][label] = {"named": registry[v.voice_id].name if v.voice_id else None,
                                   "posterior": v.posterior, "context": v.context,
                                   "candidates": {c.name: {"score": round(c.score, 3), "lr": round(c.lr, 2),
                                                           "context": round(answers.get(label, {}).get(c.voice_id, 0.0), 3)}
                                                  for c in cands},
                                   "someone_else": round(answers.get(label, {}).get(voice_context.SOMEONE_ELSE, 0.0), 3)}
        if v.voice_id:
            named[label] = next(c for c in cands if c.voice_id == v.voice_id)
    return named, info


TURN_HEAD_RE = re.compile(r"^\*\*(.+?) \(([0-9:]+)\):\*\*", re.M)
TELEPHONE_PREFIXES = ("telnyx-",)


def telephone(path: str | None) -> bool:
    """A telephone recording mixed to one track (a Telnyx call): phone audio, so the `call` domain."""
    return bool(path) and Path(path).name.lower().startswith(TELEPHONE_PREFIXES)


def unfold(body: str, rows: list[dict]) -> tuple[str, set[str]]:
    """Put each diarizer label back on the turns it owned where this pass renamed them.

    A sighting records the turn heads (`mm:ss`) its generic label owned. Where such a turn still
    shows the name this pass rendered (not a hand edit), the generic label returns. Two speakers
    folded into one name come apart again. (body, {labels unfolded}).
    """
    unfolded: set[str] = set()
    for row in rows:
        label, rendered, turns = row["label"], row["rendered"], row.get("turns")
        if not turns or label == rendered or not voices.GENERIC_LABEL.match(label):
            continue
        stamps = set(turns)

        def back(m: re.Match) -> str:
            return f"**{label} ({m.group(1)}):**" if m.group(1) in stamps else m.group(0)

        new = re.sub(rf"^\*\*{re.escape(rendered)} \(([0-9:]+)\):\*\*", back, body, flags=re.M)
        if new != body:
            body = new
            unfolded.add(label)
    return body, unfolded


def _folded(rows: list[dict], unfolded: set[str]) -> frozenset:
    """Names this pass gave to more than one diarizer label, with no turn map to part them: the
    turns under such a name mix speakers, so the context cannot judge whose they are."""
    count: dict[str, int] = {}
    for row in rows:
        if (row["label"] not in unfolded and row["label"] != row["rendered"]
                and voices.GENERIC_LABEL.match(row["label"])):
            count[row["rendered"]] = count.get(row["rendered"], 0) + 1
    return frozenset(name for name, n in count.items() if n > 1)


def _ours(label: str, cached: dict) -> bool:
    """May the pass rename this label? Generic diarizer labels, and names it put there itself."""
    if voices.GENERIC_LABEL.match(label):
        return True
    hit = cached.get(label)
    return bool(hit and voices.GENERIC_LABEL.match(hit["label"]) and hit["rendered"] == label)


def _note(voice_id: str, md: Path, title: str, label: str, body: str, clip: str | None,
          name: str | None = None, how: str = "new") -> str:
    text = voices.note_text(voice_id, transcript=md, title=title, label=label, at=first_at(body, label),
                            quotes=quotes_for(body, label), clip=clip, registered=voices.now())
    if name:
        source = "the owner's side of a call" if how.startswith("owner") else "the caller ID of a call"
        text = text.replace("name: \n", f"name: {_yaml_name(name)}\n", 1).replace("status: unnamed", "status: named", 1)
        text = text.replace(f"# Unnamed voice `{voice_id}`", f"# {name} (`{voice_id}`)", 1)
        text = text.replace("Wax heard a voice it did not know. Fill in `name` above (and",
                            f"Named from {source}. Correct `name` above if it is wrong (and", 1)
    return text


def _yaml_name(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z][A-Za-z .'-]*", name) else voices._yaml_str(name)
