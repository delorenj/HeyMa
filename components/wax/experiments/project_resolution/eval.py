"""Compare the live decision rule (baseline) with the graph on labelled cases.

    uv run python eval.py                                   # synthetic fixtures, stub scorer
    uv run python eval.py --labels labels.yaml --scorer jev # your labelled transcripts, real Jev
    uv run python eval.py ... --json                        # machine-readable

Labels file (keep it in runtime state, not the repo; `labels.py draft` writes one):
    cases:
      - path: /home/.../Transcripts/<note>.md
        gold: [gruvato, bb]       # [] = genuinely no project; null = not labelled yet (skipped)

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
import sys
import time
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

import baseline
import config
import fixtures
import graph
import jev_scorer


def run_graph(app, case, candidates, reviewer: str, sizing=config.FIXTURE, scorer_name="stub",
              routing=None) -> dict[str, Any]:
    cfg = {"configurable": {"thread_id": graph.thread_id(case["id"], case["text"]) + f"-{reviewer}"}}
    app.invoke(graph.initial_state(case, candidates, sizing, scorer_name, routing), cfg)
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
            # Never resume with an empty dict: LangGraph 1.3 reads Command(resume={}) as an
            # empty interrupt-id map, so the node just interrupts again (found the hard way).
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


def labelled_transcripts(path: Path) -> list[dict[str, Any]]:
    import yaml
    import live
    doc = yaml.safe_load(path.read_text()) or {}
    cases, skipped = [], 0
    for entry in doc.get("cases") or []:
        if entry.get("gold") is None:
            skipped += 1
            continue
        # Always re-score: a note's own project-ids would make the matcher trivially "right".
        case = live.read_document(Path(entry["path"]).expanduser(), rescore=True)
        case["gold"] = {pid: None for pid in entry["gold"]}   # no gold spans for real notes
        case["kind"] = "transcript"
        cases.append(case)
    if skipped:
        print(f"note: {skipped} unlabelled case(s) skipped (gold: null)", file=sys.stderr)
    return cases


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--labels", type=Path, help="YAML of labelled real transcripts")
    ap.add_argument("--scorer", choices=["stub", "jev"], default=None)
    args = ap.parse_args(argv)
    if args.labels:
        import live
        name = args.scorer or "jev"
        cases, candidates, sizing = labelled_transcripts(args.labels), live.registry_candidates(), config.LIVE
    else:
        name = args.scorer or "stub"
        (candidates, cases), sizing = fixtures.load(), config.FIXTURE
    # One cached scorer for every system: identical answers (Jev jitters) and one Jev pass per window.
    scorer = jev_scorer.CachingScorer(jev_scorer.make(name)) if name == "stub" else jev_scorer.make(name)
    routing = config.ROUTING[name]
    app = graph.build(scorer, checkpointer=InMemorySaver())
    systems: dict[str, list[dict]] = {"baseline": [], "graph+abstain": [], "graph+oracle": []}
    per_case = []
    for case in cases:
        label = Path(case["path"]).stem[:40] if case.get("path") else case["id"]
        row = {"case": label, "kind": case["kind"], "gold": sorted(case["gold"])}
        t0 = time.perf_counter()
        b = baseline.decide(case["text"], candidates, scorer, sizing, case.get("existing_ids"))
        b_ms = (time.perf_counter() - t0) * 1000
        systems["baseline"].append({"gold": case["gold"], "proposed": b["project-ids"], "abstained": [],
                                    "reviewed": False, "ms": b_ms,
                                    "citations": [citation_ok(case, p, b["evidence"].get(p)) for p in b["project-ids"]]})
        row["baseline"] = b["project-ids"]
        for reviewer in ("abstain", "oracle"):
            t0 = time.perf_counter()
            g = run_graph(app, case, candidates, reviewer, sizing, name, routing)
            ms = (time.perf_counter() - t0) * 1000
            systems[f"graph+{reviewer}"].append({"gold": case["gold"], "proposed": g["project-ids"],
                                                 "abstained": g["abstained"], "reviewed": g["reviewed"], "ms": ms,
                                                 "citations": [citation_ok(case, p, g["evidence"].get(p)) for p in g["project-ids"]]})
            row[f"graph+{reviewer}"] = g["project-ids"] + [f"?{a}" for a in g["abstained"]]
        per_case.append(row)

    calls = getattr(scorer.inner, "calls", [])
    costs = [c["cost"] for c in calls]
    spend = {"scorer": name, "jev_calls": len(calls),
             "jev_input_tokens": sum(c["input_tokens"] for c in calls),
             "jev_cost": (round(sum(costs), 8) if calls and all(c is not None for c in costs)
                          else (0.0 if not calls else None)),
             "routing": routing}
    summary = {n: score(rows) | {"ms_total": round(sum(r["ms"] for r in rows), 1)} for n, rows in systems.items()}
    if args.json:
        print(json.dumps({"summary": summary, "spend": spend, "cases": per_case}, indent=2))
        return 0
    w = max([20] + [len(r["case"]) + 1 for r in per_case])
    print(f"{'case':<{w}} {'gold':<28} {'baseline':<28} {'graph+abstain':<30} graph+oracle")
    for r in per_case:
        f = lambda v: ",".join(v) or "-"  # noqa: E731
        print(f"{r['case']:<{w}} {f(r['gold']):<28} {f(r['baseline']):<28} {f(r['graph+abstain']):<30} {f(r['graph+oracle'])}")
    print("\n?x = abstained (sent to review, nobody answered)\n")
    for n, s in summary.items():
        p = "n/a" if s["precision"] is None else f"{s['precision']:.2f}"
        rc = "n/a" if s["recall"] is None else f"{s['recall']:.2f}"
        print(f"{n:<14} P={p} R={rc} FA={s['false_assignments']} miss={s['misses']} "
              f"abstain={s['abstentions']} reviewed={s['cases_sent_to_review']} "
              f"cites={s['citations_correct']} {s['ms_total']}ms")
    cost = "unreported by ingress (see its spend log)" if spend["jev_cost"] is None else f"${spend['jev_cost']}"
    print(f"\nscorer={name} jev_calls={spend['jev_calls']} tokens={spend['jev_input_tokens']} cost={cost} "
          f"routing={routing}  (baseline pays the scoring latency; the graph rows hit the shared cache)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
