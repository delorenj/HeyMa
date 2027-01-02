"""Private voices: recordings of a person whose words must not reach our usual outside AI.

A voice in the registry can carry a rule in its vault note, `outside-ai:`

- `none`       nothing said in the recording goes to any outside AI service
- `deepinfra`  the passes that need an outside model use DeepInfra, and nothing else
- absent       no rule (the usual routes)

`passes.run` asks `gate` before it starts a pass that can send words out. The first such
pass of a recording settles whether a private voice is on it: the recording's own
fingerprints are compared, on this machine, with the private voices' fingerprints only.
The answer is kept in `item_privacy`, so a recording is checked once. With no private voice
registered nothing is checked and nothing changes.

It fails closed. A pass missing from `OUTSIDE` counts as one that sends words out, and a
check that cannot run fails the pass (`privacy_check_failed`, retried by the sweep) instead
of letting it through. Two private voices on one recording get the stricter rule.

Calibration (2027-01-02, one real voice on two recordings three weeks apart, 88 recordings
of other people): the mean of the three best windows was 0.82 on both of that voice's
recordings and at most 0.44 on the others, 0.29 on phone calls. A voice known only from
the other channel scores lower, hence `BAR_CROSS`. No phone recording of a voice known
only from a room was available, so that bar is reasoned, not measured.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np

from . import component, frontmatter, gpu, ledger, paths, sanity, voiceprint, voices

NOTE_KEY = "outside-ai"      # in a voice note (the rule) and stamped on a private recording's note
NONE, DEEPINFRA = "none", "deepinfra"
RULES = (NONE, DEEPINFRA)    # strictest first
CHECK_FAILED = "privacy_check_failed"
SKIPPED = "private_voice"

# What each pass sends to an outside AI. A pass not listed is treated as UNKNOWN: it does not
# run on a private recording until someone says here what it does.
LOCAL, JEV, CHAT, CONTEXT, UNKNOWN = "local", "jev", "chat", "context", "unknown"
OUTSIDE = {
    "call-metadata": LOCAL,        # asks Telnyx for its own call log; sends no words
    "clipboard-copy": LOCAL,
    "diarization": LOCAL,
    "frontmatter-stamp": LOCAL,
    "classification": JEV,
    "dictionary-correction": JEV,
    "project-extraction": JEV,
    "domain-extraction": JEV,
    "voice-id": CONTEXT,           # local fingerprints, plus an optional question to Jev
    "title-slug": CHAT,
    "summarize": CHAT,
    "ticketable": CHAT,
}
CHAT_PREFIX = {"title-slug": "WAX_TITLE", "summarize": "WAX_SUMMARY", "ticketable": "WAX_TICKETS"}

ROUTE_FILE = component.ROOT / "config" / "private-route.json"
LITERAL_KEY = re.compile(r"^WAX_[A-Z_]*API_KEY$")

WINDOWS = 120                # embedded per channel, spread through the recording
TOP = 3
BAR, BAR_CROSS = 0.50, 0.38
CPU_BELOW_MIB = 1500         # less free VRAM than this: fingerprint on the CPU instead
CHECK_TIMEOUT_S = 1800
DEEPINFRA_TIMEOUT_S = 900

SCHEMA = """
CREATE TABLE IF NOT EXISTS item_privacy (
    item_id  TEXT PRIMARY KEY,
    voices   TEXT NOT NULL,      -- JSON list of the private voices found ([] = checked, none)
    against  TEXT NOT NULL,      -- which private fingerprints it was checked against
    how      TEXT NOT NULL,
    at       TEXT NOT NULL
);
"""


class CheckFailed(RuntimeError):
    """Nobody can say whether a private voice is on this recording."""


@dataclass(frozen=True)
class Gate:
    """What the runner does with one pass: run it (with `env` on top), skip it, or fail it."""
    action: str = "run"                       # run | skip | fail
    detail: str = ""
    env: dict[str, str] = field(default_factory=dict)
    drop: tuple[str, ...] = ()                # variables the pass must not inherit
    min_timeout_s: float = 0                  # a chat model answers slower than the usual route


RUN = Gate()


def connect():
    conn = voices.connect()
    conn.executescript(SCHEMA)
    return conn


# ---- the rule on a voice ----------------------------------------------------------

def rule_of(note: Path) -> Optional[str]:
    """The rule in a voice note. An unreadable value is the strictest rule, never no rule."""
    value = frontmatter.read(Path(note))[0].get(NOTE_KEY)
    if value in (None, "", "normal"):
        return None
    value = str(value).strip().lower()
    return value if value in RULES else NONE


def strictest(rules) -> Optional[str]:
    found = set(rules) - {None}
    return next((rule for rule in RULES if rule in found), None)


def set_rule(conn, voice_id: str, rule: Optional[str]) -> None:
    row = conn.execute("SELECT note_path FROM voices WHERE voice_id=?", (voice_id,)).fetchone()
    note = Path(row["note_path"]) if row else None
    if note is None or not note.is_file():
        raise ValueError(f"voice {voice_id} has no note to put the rule in")
    if rule == DEEPINFRA:
        route()  # refuse a rule that could not be followed
    frontmatter.merge(note, {NOTE_KEY: rule or "normal"})


def private_voices(conn) -> dict[str, tuple[voices.Voice, str]]:
    """{voice id: (voice, rule)} for every live voice with a rule."""
    out = {}
    for row in conn.execute("SELECT voice_id, name, status, note_path FROM voices WHERE merged_into IS NULL"):
        rule = rule_of(row["note_path"])
        if rule:
            out[row["voice_id"]] = (voices.Voice(row["voice_id"], row["name"], row["status"],
                                                 Path(row["note_path"])), rule)
    if out:
        for row in conn.execute("SELECT voice_id, domain, vec FROM voice_exemplars ORDER BY added_at, item_id, label"):
            if row["voice_id"] in out:
                out[row["voice_id"]][0].exemplars.append((row["domain"], voices.from_blob(row["vec"])))
    return out


# ---- is a private voice on this recording? ------------------------------------------

def _named(private: dict, names: list[str]) -> list[str]:
    folded = {n.strip().casefold() for n in names if n and n.strip()}
    return [vid for vid, (voice, _) in private.items() if voice.name and voice.name.casefold() in folded]


def _linked(private: dict, fm: dict[str, Any]) -> list[str]:
    """Private voices a note already lists (`voices:` links), for a note run as a document."""
    text = json.dumps(fm.get("voices") or [], default=str)
    return [vid for vid in private if vid in text]


def scores(windows: dict[str, np.ndarray], domain: str, exemplars: list[tuple[str, np.ndarray]]) -> dict[bool, float]:
    """{cross channel?: best score over the recording's channels}: mean of the TOP best windows."""
    out: dict[bool, float] = {}
    for cross in (False, True):
        pool = [voiceprint.center(v, d) for d, v in exemplars if (d == domain) != cross]
        if not pool:
            continue
        stack = np.stack(pool)
        for emb in windows.values():
            if len(emb):
                # One window counts once: its best exemplar, then the TOP windows.
                sims = np.stack([voiceprint.center(e, domain) for e in emb]) @ stack.T
                per_window = np.sort(sims.max(axis=1))
                out[cross] = max(out.get(cross, -1.0), float(per_window[-TOP:].mean()))
    return out


def heard(windows: dict[str, np.ndarray], domain: str, private: dict) -> dict[str, float]:
    """{voice id: score} for each private voice over its bar."""
    found = {}
    for vid, (voice, _) in private.items():
        for cross, value in scores(windows, domain, voice.exemplars).items():
            if value >= (BAR_CROSS if cross else BAR):
                found[vid] = max(value, found.get(vid, -1.0))
    return found


def _embed(audio: str, regions: dict) -> dict[str, np.ndarray]:
    python = Path(os.environ.get("DIARIZATION_PYTHON") or (component.ROOT.parents[1] / ".venv-diarization/bin/python"))
    free = gpu.free_mib()
    first = "cuda" if free is not None and free >= CPU_BELOW_MIB else "cpu"
    code = ("import sys,json; sys.path.insert(0,sys.argv[1]); from wax.voiceprint import window_embeddings; "
            "print('WINDOWS ' + json.dumps(window_embeddings(json.loads(sys.stdin.read()))))")
    error = ""
    for device in dict.fromkeys((first, "cpu")):  # a card that filled up meanwhile: once more on the CPU
        try:
            r = subprocess.run([str(python), "-c", code, str(component.ROOT / "src")], text=True, capture_output=True,
                               input=json.dumps({"audio": audio, "regions": regions, "device": device,
                                                 "limit": WINDOWS}),
                               timeout=CHECK_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError) as exc:
            error = f"{type(exc).__name__}: {exc}"
            continue
        line = next((ln for ln in reversed(r.stdout.splitlines()) if ln.startswith("WINDOWS ")), None)
        if r.returncode == 0 and line:
            return {label: np.asarray(rows, dtype=np.float32).reshape(-1, voiceprint.DIM)
                    for label, rows in json.loads(line[len("WINDOWS "):]).items()}
        error = (r.stderr or "no result").strip()[-400:]
    raise CheckFailed(f"could not fingerprint the recording: {error}")


def _listen(conn, item_id: str, private: dict) -> tuple[dict[str, float], str]:
    """Compare the recording itself (or, with its audio gone, its stored fingerprints)."""
    from .voice_id_pass import WHOLE, telephone

    private = {vid: v for vid, v in private.items() if v[0].exemplars}
    if not private:
        return {}, "no fingerprints to compare"
    row = conn.execute("SELECT i.path, t.asr_path, t.audio_duration FROM items i LEFT JOIN transcripts t "
                       "USING(item_id) WHERE item_id=?", (item_id,)).fetchone()
    audio = Path(row["path"]) if row and row["path"] else None
    asr: dict[str, Any] = {}
    if row and row["asr_path"] and Path(row["asr_path"]).exists():
        asr = json.loads(Path(row["asr_path"]).read_text()).get("result") or {}
    channels = bool(asr.get("channel_separated"))
    domain = "call" if channels or telephone(str(audio) if audio else None) else "room"
    if audio is None or not audio.exists():
        stored = [r["vec"] for r in voices.sighting_rows(conn, item_id) if r["vec"] is not None]
        if not stored:
            raise CheckFailed("the recording is not on this disk and no fingerprint of it was kept")
        return heard({str(i): v[None, :] for i, v in enumerate(stored)}, domain, private), "stored fingerprints"
    if channels:
        regions = {str(ch): {"channel": ch, "spans": spans}
                   for ch, spans in voiceprint.segment_regions(asr.get("segments") or []).items()}
    else:
        spans = [(s["start"], s["end"]) for s in asr.get("segments") or []
                 if s.get("start") is not None and s.get("end") is not None]
        regions = {WHOLE: {"channel": None, "spans": spans or [(0.0, float(row["audio_duration"] or 1e9))]}}
    with sanity.gained_audio(audio, ledger.audio_gain(item_id), paths.LOGS / item_id / "gain") as gained:
        windows = _embed(str(gained or audio), regions)
    return heard(windows, domain, private), "voice"


def _against(private: dict) -> str:
    """Changes when a private voice, one of its fingerprints or its name changes: then check again."""
    import hashlib

    digest = hashlib.sha256()
    for vid in sorted(private):
        voice = private[vid][0]
        digest.update(f"{vid}|{voice.name}|".encode())
        for _, vec in voice.exemplars:
            digest.update(voices.to_blob(vec))
    return digest.hexdigest()[:16]


def voices_on(conn, item_id: str, fm: dict[str, Any], private: dict, *, document: bool) -> list[str]:
    """The private voices on this recording; raises CheckFailed when nobody can say."""
    linked = _linked(private, fm)
    if document:
        return linked
    sighted = [r["voice_id"] for r in conn.execute(
        "SELECT DISTINCT voice_id FROM voice_sightings WHERE item_id=?", (item_id,)) if r["voice_id"] in private]
    caller = _named(private, [str(fm.get("call-remote-name") or "")])
    known = sorted({*linked, *sighted, *caller})
    against = _against(private)
    row = conn.execute("SELECT * FROM item_privacy WHERE item_id=?", (item_id,)).fetchone()
    if row:
        known = sorted({*known, *(v for v in json.loads(row["voices"]) if v in private)})
    # Settled once the strictest rule applies or nobody is left to look for.
    if strictest(private[vid][1] for vid in known) == NONE or len(known) == len(private):
        how = "already named"
    elif row and row["against"] == against:
        return known
    else:
        found, how = _listen(conn, item_id, private)
        known = sorted({*known, *found})
        if found:
            how += " " + ", ".join(f"{vid} {score:.2f}" for vid, score in sorted(found.items()))
    if not row or row["against"] != against or json.loads(row["voices"]) != known:
        conn.execute("INSERT OR REPLACE INTO item_privacy VALUES (?,?,?,?,?)",
                     (item_id, json.dumps(known), against, how, voices.now()))
    return known


# ---- the gate ----------------------------------------------------------------------

def route() -> dict[str, str]:
    """The DeepInfra route: api_base, model and the op:// reference of its key."""
    try:
        value = json.loads(ROUTE_FILE.read_text())[DEEPINFRA]
        out = {k: str(value[k]).strip() for k in ("api_base", "model", "key_op")}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"no DeepInfra route in {ROUTE_FILE}: {exc}") from None
    if not all(out.values()):
        raise ValueError(f"the DeepInfra route has no {', '.join(k for k, v in out.items() if not v)} ({ROUTE_FILE})")
    return out


def gate(item_id: str, slug: str, md: Path, *, document: bool) -> Gate:
    """May this pass run on this recording, and by which route?"""
    kind = OUTSIDE.get(slug, UNKNOWN)
    if kind == LOCAL:
        return RUN
    conn = connect()
    private = private_voices(conn)
    fm, _ = frontmatter.read(md)
    stamped = fm.get(NOTE_KEY)
    if not private and not stamped:
        return RUN
    try:
        found = voices_on(conn, item_id, fm, private, document=document) if private else []
    except (CheckFailed, OSError, ValueError, KeyError, TypeError) as exc:
        return Gate("fail", f"cannot tell whether a private voice is on this recording: {exc}")
    rule = strictest(private[vid][1] for vid in found)
    if not rule and stamped and (document or not found):
        # Stamped by an earlier check, or by hand. With the voice on record the live rule wins.
        rule = str(stamped).strip().lower() if str(stamped).strip().lower() in RULES else None
    if not rule:
        return RUN
    if stamped != rule:
        frontmatter.merge(md, {NOTE_KEY: rule})
    who = ", ".join(private[vid][0].display for vid in found) or "this note"
    chosen = None
    if rule == DEEPINFRA:
        try:
            chosen = route()
        except ValueError as exc:
            who += f" ({exc}, so nothing is sent)"
    drop = tuple(k for k in os.environ if LITERAL_KEY.match(k))
    if chosen is None:
        if kind == CONTEXT:
            return Gate(env={"WAX_VOICE_CONTEXT": "0"}, drop=drop)
        return Gate("skip", f"private voice: {who}; no outside AI for this recording")
    if kind == CHAT:
        prefix = CHAT_PREFIX[slug]
        return Gate(env={f"{prefix}_API_BASE": chosen["api_base"], f"{prefix}_MODEL": chosen["model"],
                         f"{prefix}_MODEL_FALLBACKS": "", f"{prefix}_API_KEY_OP": chosen["key_op"]},
                    drop=drop, min_timeout_s=DEEPINFRA_TIMEOUT_S)
    if kind in (JEV, CONTEXT):
        return Gate(env={"WAX_JEV_URL": f"chat+{chosen['api_base']}", "WAX_JEV_MODEL": chosen["model"],
                         "WAX_JEV_API_KEY_OP": chosen["key_op"], "WAX_VOICE_JEV_API_KEY_OP": chosen["key_op"]},
                    drop=drop, min_timeout_s=DEEPINFRA_TIMEOUT_S)
    return Gate("skip", f"private voice: {who}; nobody has said what the {slug} pass sends out")
