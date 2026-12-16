"""CLI: start a case, exit at the review pause, resume it later from a NEW process.

    uv run python cli.py start t02-asr-mangled        # pauses: prints the review payload + thread id
    uv run python cli.py show  <thread-id>            # what the checkpoint holds
    uv run python cli.py resume <thread-id> --accept quillmark
    uv run python cli.py resume <thread-id> --reject pebble-ledger
    uv run python cli.py resume <thread-id> --abstain # decide nothing; review items stay abstained

The SQLite checkpoint lives in runtime state, never in the repo:
$WAX_PR_DB, else $XDG_STATE_HOME/wax/project-resolution.sqlite.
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


def db_path() -> Path:
    if os.environ.get("WAX_PR_DB"):
        return Path(os.environ["WAX_PR_DB"])
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return state / "wax" / "project-resolution.sqlite"


def open_graph(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    return graph.build(checkpointer=SqliteSaver(conn)), conn


def report(app, tid: str) -> dict:
    snap = app.get_state({"configurable": {"thread_id": tid}})
    pending = [i.value for t in snap.tasks for i in (t.interrupts or ())]
    if pending:
        return {"thread_id": tid, "status": "paused", "next": list(snap.next), "review": pending}
    if snap.values.get("proposal"):
        return {"thread_id": tid, "status": "done", "proposal": snap.values["proposal"]}
    return {"thread_id": tid, "status": "empty" if not snap.values else "running", "next": list(snap.next)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("fixture")
    s.add_argument("--live-sizing", action="store_true", help="use the live pass's 60K windows")
    sh = sub.add_parser("show"); sh.add_argument("thread_id")
    r = sub.add_parser("resume"); r.add_argument("thread_id")
    r.add_argument("--accept", default=""); r.add_argument("--reject", default="")
    r.add_argument("--abstain", action="store_true")
    args = ap.parse_args(argv)

    app, conn = open_graph(db_path())
    try:
        if args.cmd == "start":
            candidates, case = fixtures.by_id(args.fixture)
            tid = graph.thread_id(case["id"], case["text"])
            cfg = {"configurable": {"thread_id": tid}}
            if app.get_state(cfg).values:
                print(f"note: {tid} already has a checkpoint; showing it (resume or delete the db)",
                      file=sys.stderr)
            else:
                sizing = config.LIVE if args.live_sizing else config.FIXTURE
                app.invoke(graph.initial_state(case, candidates, sizing), cfg)
            out = report(app, tid)
        elif args.cmd == "show":
            out = report(app, args.thread_id)
        else:
            cfg = {"configurable": {"thread_id": args.thread_id}}
            if report(app, args.thread_id)["status"] != "paused":
                print(f"{args.thread_id} is not paused at a review", file=sys.stderr)
                return 2
            split = lambda v: [x for x in v.split(",") if x]  # noqa: E731
            verdict = {"abstain": True} if args.abstain else {"accept": split(args.accept), "reject": split(args.reject)}
            app.invoke(Command(resume=verdict), cfg)
            out = report(app, args.thread_id)
    finally:
        conn.close()
    print(json.dumps(out, indent=2, default=list))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
