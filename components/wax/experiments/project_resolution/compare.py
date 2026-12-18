"""Before/after on real transcripts, no labels needed: what the live pass did vs what the graph would do.

    uv run python compare.py ~/code/DeLoDocs/Transcripts/2026121*.md > ~/.local/state/wax/pr-compare.json

For each note:
- before: the `project-ids` the live pass already wrote into its frontmatter;
- replay: the live decision rule (baseline.py) re-run on today's Jev scores, so jitter is visible;
- graph:  every candidate's best score routed accept / review / reject, plus the review evidence.

Read-only. One Jev call per window, shared by replay and graph. Without hand labels this shows
WHERE the two systems disagree, not which one is right.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import baseline
import config
import graph
import jev_scorer
import live


def main(paths: list[str]) -> int:
    candidates = live.registry_candidates()
    scorer = jev_scorer.make("jev")
    routing = config.ROUTING["jev"]
    app = graph.build(scorer, checkpointer=InMemorySaver())
    rows = []
    for p in paths:
        path = Path(p).expanduser().resolve()
        case = live.read_document(path, rescore=True)
        try:
            replay = baseline.decide(case["text"], candidates, scorer, config.LIVE)
            cfg = {"configurable": {"thread_id": graph.thread_id(case["id"], case["text"]) + "-compare"}}
            app.invoke(graph.initial_state(case, candidates, config.LIVE, "jev", routing), cfg)
            snap = app.get_state(cfg)
            review = [it for t in snap.tasks for i in (t.interrupts or ()) for it in i.value["review"]]
            if snap.next:
                app.invoke(Command(resume={"abstain": True}), cfg)
            vals = app.get_state(cfg).values
            best = vals.get("best") or {}
            scores = {pid: {"p": round(b["p"], 3), "route": vals["routed"].get(pid, "reject")}
                      for pid, b in sorted(best.items(), key=lambda kv: -kv[1]["p"])
                      if b["p"] >= config.EVIDENCE_MIN_P}
            rows.append({"file": path.name, "chars": len(case["text"]),
                         "before": case["hint_project_ids"], "replay": replay["project-ids"],
                         "replay_threshold": replay["threshold"],
                         "graph_accept": vals["proposal"]["project-ids"],
                         "graph_review": [{"project_id": r["project_id"], "p": r["p"], "rule": r["rule"],
                                           "matched": r.get("matched"), "excerpt": r.get("excerpt")}
                                          for r in review],
                         "scores": scores})
        except Exception as e:  # one bad note must not sink the report
            rows.append({"file": path.name, "error": f"{type(e).__name__}: {e}"})
        print(f"{path.name[:60]}: {rows[-1].get('error') or 'ok'}", file=sys.stderr)
    calls = getattr(scorer.inner, "calls", [])
    names = {c["project_id"]: c.get("name") for c in candidates}
    print(json.dumps({"routing": routing, "live_threshold_short": config.DEFAULT_MIN_P,
                      "live_threshold_long": config.DEFAULT_MIN_P_LONG,
                      "jev_calls": len(calls), "input_tokens": sum(c["input_tokens"] for c in calls),
                      "project_names": names, "rows": rows}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
