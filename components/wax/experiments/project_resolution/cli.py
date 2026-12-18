"""CLI: start a case, exit at the review pause, resume it later from a NEW process.

Fixtures (offline stub scorer):
    uv run python cli.py start t02-asr-mangled
Real transcripts (live pjangler registry + Jev; cost unreported by the ingress, tokens + request ids printed):
    uv run python cli.py start --file ~/code/DeLoDocs/Transcripts/<note>.md --scorer jev
Then:
    uv run python cli.py show   <thread-id>
    uv run python cli.py resume <thread-id> --accept quillmark --reject pebble-ledger
    uv run python cli.py resume <thread-id> --abstain     # decide nothing
    uv run python cli.py retry  <thread-id>               # after a Jev/registry failure: re-runs only
                                                          # the windows that did not finish

Read-only: prints a proposal, never edits the note. The SQLite checkpoint lives in
runtime state: $WAX_PR_DB, else $XDG_STATE_HOME/wax/project-resolution.sqlite.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

import config
import fixtures
import graph
import jev_scorer


def db_path() -> Path:
    if os.environ.get("WAX_PR_DB"):
        return Path(os.environ["WAX_PR_DB"])
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return state / "wax" / "project-resolution.sqlite"


def open_graph(path: Path, scorer_name: str = "stub"):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    scorer = jev_scorer.make(scorer_name)
    return graph.build(scorer, checkpointer=SqliteSaver(conn)), conn, scorer


def report(app, tid: str, scorer=None) -> dict:
    snap = app.get_state({"configurable": {"thread_id": tid}})
    out: dict = {"thread_id": tid}
    calls = getattr(getattr(scorer, "inner", None), "calls", None)
    if calls:
        costs = [c["cost"] for c in calls]
        out["jev"] = {"calls": len(calls), "models": sorted({c["model"] for c in calls}),
                      "input_tokens": sum(c["input_tokens"] for c in calls),
                      "cost": round(sum(costs), 8) if all(c is not None for c in costs) else None,
                      "request_ids": [c["request_id"] for c in calls if c["request_id"]]}
    best = snap.values.get("best") or {}
    if best:  # near misses too, like the live pass's evidence (p >= EVIDENCE_MIN_P)
        out["scores"] = {pid: round(b["p"], 3) for pid, b in sorted(best.items(), key=lambda kv: -kv[1]["p"])
                         if b["p"] >= config.EVIDENCE_MIN_P}
        out["routing"] = snap.values.get("routing")
    pending = [i.value for t in snap.tasks for i in (t.interrupts or ())]
    if pending:
        return out | {"status": "paused", "scorer": snap.values.get("scorer"), "review": pending}
    if snap.values.get("proposal"):
        return out | {"status": "done", "scorer": snap.values.get("scorer"), "proposal": snap.values["proposal"]}
    if snap.next:
        return out | {"status": "incomplete", "next": list(snap.next),
                      "hint": "a step failed; fix the cause and run `retry`"}
    return out | {"status": "empty"}


def scorer_of(path: Path, tid: str) -> str:
    """Rebuild a thread with the scorer it started with (a retry may still need to score)."""
    app, conn, _ = open_graph(path)
    try:
        return app.get_state({"configurable": {"thread_id": tid}}).values.get("scorer") or "stub"
    finally:
        conn.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("fixture", nargs="?")
    s.add_argument("--file", type=Path, help="a Wax transcript/note (.md)")
    s.add_argument("--scorer", choices=["stub", "jev"])
    s.add_argument("--rescore", action="store_true",
                   help="--file: ignore the note's project-ids and run the matcher anyway")
    s.add_argument("--auto-accept", type=float); s.add_argument("--review-floor", type=float)
    s.add_argument("--live-sizing", action="store_true", help="fixtures: use the live pass's 60K windows")
    for name in ("show", "retry"):
        sub.add_parser(name).add_argument("thread_id")
    r = sub.add_parser("resume"); r.add_argument("thread_id")
    r.add_argument("--accept", default=""); r.add_argument("--reject", default="")
    r.add_argument("--abstain", action="store_true")
    args = ap.parse_args(argv)
    db = db_path()

    if args.cmd == "start":
        if bool(args.fixture) == bool(args.file):
            ap.error("give a fixture id or --file, not both")
        if args.file:
            import live
            name = args.scorer or "jev"
            case = live.read_document(args.file.expanduser().resolve(), rescore=args.rescore)
            candidates, sizing = live.registry_candidates(), config.LIVE
        else:
            name = args.scorer or "stub"
            candidates, case = fixtures.by_id(args.fixture)
            sizing = config.LIVE if args.live_sizing else config.FIXTURE
        routing = dict(config.ROUTING[name])
        if args.auto_accept is not None: routing["auto_accept"] = args.auto_accept
        if args.review_floor is not None: routing["review_floor"] = args.review_floor
        tid = graph.thread_id(case["id"], case["text"]) + f"-{name}" + ("-rescore" if args.rescore else "")
        app, conn, scorer = open_graph(db, name)
        cfg = {"configurable": {"thread_id": tid}}
        try:
            if app.get_state(cfg).values:
                print(f"note: {tid} already has a checkpoint; showing it", file=sys.stderr)
            else:
                try:
                    app.invoke(graph.initial_state(case, candidates, sizing, name, routing), cfg)
                except Exception as exc:  # the checkpoint keeps finished windows; `retry` resumes
                    print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
            out = report(app, tid, scorer)
            if case.get("hint_project_ids") and not case.get("existing_ids"):  # compare with the note
                out["note_project_ids"] = case["hint_project_ids"]
        finally:
            conn.close()
    else:
        app, conn, scorer = open_graph(db, scorer_of(db, args.thread_id))
        cfg = {"configurable": {"thread_id": args.thread_id}}
        try:
            status = report(app, args.thread_id)["status"]
            if args.cmd == "retry":
                if status != "incomplete":
                    print(f"{args.thread_id} is {status}, nothing to retry", file=sys.stderr)
                    return 2
                app.invoke(None, cfg)
            elif args.cmd == "resume":
                if status != "paused":
                    print(f"{args.thread_id} is not paused at a review ({status})", file=sys.stderr)
                    return 2
                split = lambda v: [x for x in v.split(",") if x]  # noqa: E731
                # Never resume with {}: it is read as an empty interrupt-id map and re-interrupts.
                verdict = ({"abstain": True} if args.abstain
                           else {"accept": split(args.accept), "reject": split(args.reject)})
                app.invoke(Command(resume=verdict), cfg)
            out = report(app, args.thread_id, scorer)
        finally:
            conn.close()
    print(json.dumps(out, indent=2, default=list))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
