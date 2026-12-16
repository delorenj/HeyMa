"""Compare the live decision rule (baseline) with the graph on the labelled fixtures.

    uv run python eval.py            # table
    uv run python eval.py --json     # machine-readable

Two graph rows, because review is a human, not the graph:
- graph+abstain: nobody answers the review; review items count as abstentions.
- graph+oracle:  a reviewer who always answers per the labels (upper bound).
Any gain that only shows up in graph+oracle is the reviewer's, not LangGraph's.

With StubScorer both paths see identical scores, so this measures routing and
orchestration, not Jev's matching quality. Tiny synthetic set: illustrative.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import baseline
import config
import fixtures
import graph
from scorer import StubScorer


def run_graph(app, case, candidates, reviewer: str) -> dict[str, Any]:
    cfg = {"configurable": {"thread_id": graph.thread_id(case["id"], case["text"]) + f"-{reviewer}"}}
    app.invoke(graph.initial_state(case, candidates, config.FIXTURE), cfg)
    snap = app.get_state(cfg)
    reviewed = False
    while snap.next:
        items = [i.value for t in snap.tasks for i in (t.interrupts or ())]
        if not items:
            break
        reviewed = True
        ids = [it["project_id"] for p in items for it in p["review"]]
        if reviewer == "oracle":
            verdict = {"accept": [i for i in ids if i in case["gold"]],
                       "reject": [i for i in ids if i not in case["gold"]]}
        else:
            # Never resume with a falsy value: LangGraph 1.3 treats Command(resume={})
            # as "no resume" and the node just interrupts again (found the hard way).
            verdict = {"abstain": True}
        before = snap.next
        app.invoke(Command(resume=verdict), cfg)
        snap = app.get_state(cfg)
        if snap.next == before and any(t.interrupts for t in snap.tasks):
            raise RuntimeError(f"{case['id']}: resume made no progress")
    return {**snap.values["proposal"], "reviewed": reviewed}


def citation_ok(case, pid, evidence) -> bool | None:
    gold_text = case["gold"].get(pid)
    span = (evidence or {}).get("span")
    if gold_text is None or span is None:
        return None
    at = case["text"].find(gold_text)
    return at >= 0 and span[0] < at + len(gold_text) and at < span[1]


def score(rows: list[dict]) -> dict[str, Any]:
    tp = fp = fn = abst = reviewed = cites = cites_ok = 0
    for r in rows:
        gold, got = set(r["gold"]), set(r["proposed"])
        # A gold project left abstained is still a miss for recall; abstentions
        # are also reported on their own so "unsure" is visible, not hidden.
        tp += len(gold & got); fp += len(got - gold); fn += len(gold - got)
        abst += len(r["abstained"]); reviewed += r["reviewed"]
        for ok in r["citations"]:
            if ok is not None:
                cites += 1; cites_ok += ok
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    return {"tp": tp, "false_assignments": fp, "misses": fn, "abstentions": abst,
            "precision": prec, "recall": rec, "cases_sent_to_review": reviewed,
            "citations_correct": f"{cites_ok}/{cites}"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    candidates, cases = fixtures.load()
    scorer = StubScorer()
    app = graph.build(scorer, checkpointer=InMemorySaver())
    systems: dict[str, list[dict]] = {"baseline": [], "graph+abstain": [], "graph+oracle": []}
    per_case = []
    for case in cases:
        row = {"case": case["id"], "kind": case["kind"], "gold": sorted(case["gold"])}
        t0 = time.perf_counter()
        b = baseline.decide(case["text"], candidates, scorer, config.FIXTURE, case.get("existing_ids"))
        b_ms = (time.perf_counter() - t0) * 1000
        systems["baseline"].append({"gold": case["gold"], "proposed": b["project-ids"], "abstained": [],
                                    "reviewed": False, "ms": b_ms,
                                    "citations": [citation_ok(case, p, b["evidence"].get(p)) for p in b["project-ids"]]})
        row["baseline"] = b["project-ids"]
        for reviewer in ("abstain", "oracle"):
            t0 = time.perf_counter()
            g = run_graph(app, case, candidates, reviewer)
            ms = (time.perf_counter() - t0) * 1000
            systems[f"graph+{reviewer}"].append({"gold": case["gold"], "proposed": g["project-ids"],
                                                 "abstained": g["abstained"], "reviewed": g["reviewed"], "ms": ms,
                                                 "citations": [citation_ok(case, p, g["evidence"].get(p)) for p in g["project-ids"]]})
            row[f"graph+{reviewer}"] = g["project-ids"] + [f"?{a}" for a in g["abstained"]]
        per_case.append(row)

    summary = {name: score(rows) | {"ms_total": round(sum(r["ms"] for r in rows), 1),
                                    "provider_cost": 0.0, "scorer": "stub (simulated)"}
               for name, rows in systems.items()}
    if args.json:
        print(json.dumps({"summary": summary, "cases": per_case}, indent=2))
        return 0
    print(f"{'case':<20} {'gold':<28} {'baseline':<28} {'graph+abstain':<30} graph+oracle")
    for r in per_case:
        f = lambda v: ",".join(v) or "-"  # noqa: E731
        print(f"{r['case']:<20} {f(r['gold']):<28} {f(r['baseline']):<28} {f(r['graph+abstain']):<30} {f(r['graph+oracle'])}")
    print("\n?x = abstained (sent to review, nobody answered)\n")
    for name, s in summary.items():
        p = "n/a" if s["precision"] is None else f"{s['precision']:.2f}"
        rc = "n/a" if s["recall"] is None else f"{s['recall']:.2f}"
        print(f"{name:<14} P={p} R={rc} FA={s['false_assignments']} miss={s['misses']} "
              f"abstain={s['abstentions']} reviewed={s['cases_sent_to_review']} "
              f"cites={s['citations_correct']} {s['ms_total']}ms cost=$0 (stub)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
