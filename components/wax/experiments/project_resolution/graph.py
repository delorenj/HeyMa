r"""LangGraph shadow workflow: reviewable project resolution.

    START -> load --(existing ids)--------------------------------> propose -> END
                  \--(Send per window)--> score_window (xN) --> aggregate
                                                                   |-- review needed --> review (interrupt) --> propose
                                                                   \-- clear ----------> propose

Read-only: `propose` builds a proposal dict. Nothing here writes frontmatter,
the pjangler registry or Bloodbank. See docs/LANGGRAPH-PROJECT-RESOLUTION-EXPERIMENT.md.
"""

from __future__ import annotations

import hashlib
from typing import Annotated, Any, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

import config
from scorer import Scorer, StubScorer


def merge_scores(left: list[dict], right: list[dict]) -> list[dict]:
    """Fan-in reducer. Keyed by (window_id, project_id) so a replayed window
    overwrites itself instead of double-counting; sorted for determinism."""
    merged = {(s["window_id"], s["project_id"]): s for s in (left or [])}
    merged.update({(s["window_id"], s["project_id"]): s for s in (right or [])})
    return sorted(merged.values(), key=lambda s: (s["window_id"], s["project_id"]))


class Case(TypedDict, total=False):
    document_id: str
    text: str
    existing_ids: Optional[list[str]]
    candidates: list[dict[str, Any]]
    sizing: dict[str, int]
    routing: dict[str, float]       # auto_accept / review_floor for this case
    scorer: str                     # which scorer produced the scores (stub | jev)
    path: Optional[str]             # source file, for real transcripts
    windows: list[tuple[int, int]]
    window_scores: Annotated[list[dict], merge_scores]
    best: dict[str, dict]
    routed: dict[str, str]          # project_id -> accept | review | reject
    verdict: dict[str, Any]         # the reviewer's answer
    proposal: dict[str, Any]


def thread_id(document_id: str, text: str) -> str:
    """Same document + same content resumes the same case; edited content is a new case."""
    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
    return f"wax-pr-v{config.EXPERIMENT_VERSION}-{document_id}-{digest}"


def build(scorer: Optional[Scorer] = None, checkpointer=None):
    scorer = scorer or StubScorer()

    def load(state: Case) -> dict:
        if state.get("existing_ids"):
            return {"windows": []}
        sizing = config.Sizing(**state["sizing"])
        return {"windows": config.window_spans(state["text"], sizing)}

    def fan_out(state: Case):
        if state.get("existing_ids"):
            return "propose"
        return [Send("score_window", {"window_id": i, "start": s, "end": e,
                                      "text": state["text"][s:e],
                                      "candidates": state["candidates"]})
                for i, (s, e) in enumerate(state["windows"])]

    def score_window(job: dict) -> dict:
        hits = scorer.score(job["text"], job["start"], job["candidates"])
        return {"window_scores": [{"window_id": job["window_id"], "project_id": h.project_id,
                                   "p": h.p, "span": h.span, "matched": h.matched, "rule": h.rule}
                                  for h in hits]}

    def aggregate(state: Case) -> dict:
        best: dict[str, dict] = {}
        for s in state["window_scores"]:
            cur = best.get(s["project_id"])
            if cur is None or s["p"] > cur["p"]:
                best[s["project_id"]] = s
        routing = state.get("routing") or config.ROUTING["stub"]
        routed = {}
        for pid, s in best.items():
            if s["p"] >= routing["auto_accept"]:
                routed[pid] = "accept"
            elif s["p"] >= routing["review_floor"]:
                routed[pid] = "review"
            else:
                routed[pid] = "reject"
        return {"best": best, "routed": routed}

    def needs_review(state: Case) -> str:
        return "review" if "review" in state["routed"].values() else "propose"

    def review(state: Case) -> dict:
        # Re-executes from the top on resume, so nothing above interrupt() may
        # have side effects. The payload is what a reviewer UI would render.
        about = {c["project_id"]: c.get("about") or c.get("description") or "" for c in state["candidates"]}
        items = [{"project_id": pid, "p": state["best"][pid]["p"], "about": about.get(pid, ""),
                  "matched": state["best"][pid]["matched"], "rule": state["best"][pid]["rule"],
                  "excerpt": _excerpt(state["text"], state["best"][pid]["span"])}
                 for pid, r in sorted(state["routed"].items()) if r == "review"]
        verdict = interrupt({"document_id": state["document_id"], "review": items})
        # Resume with a NON-EMPTY value ({"abstain": True} to decide nothing):
        # Command(resume={}) is read as an empty interrupt-id map, resumes nothing,
        # and the node interrupts again ([], 0 and False do resume).
        return {"verdict": verdict}

    def propose(state: Case) -> dict:
        if state.get("existing_ids"):
            return {"proposal": {"project-ids": list(state["existing_ids"]), "source": "existing",
                                 "evidence": {}, "abstained": []}}
        verdict = state.get("verdict") or {}
        accepted_by_human = set(verdict.get("accept", []))
        rejected_by_human = set(verdict.get("reject", []))
        accepted, abstained = [], []
        for pid, route in state["routed"].items():
            if route == "accept" or (route == "review" and pid in accepted_by_human):
                accepted.append(pid)
            elif route == "review" and pid not in rejected_by_human:
                abstained.append(pid)
        accepted.sort(key=lambda pid: (-state["best"][pid]["p"], pid))
        accepted = accepted[:config.MAX_PROJECTS]
        return {"proposal": {
            "project-ids": accepted,
            "source": "graph",
            "abstained": sorted(abstained),
            "evidence": {pid: {k: state["best"][pid][k] for k in ("p", "span", "matched", "rule")}
                         | {"decided_by": "auto" if state["routed"][pid] == "accept" else "human"}
                         for pid in accepted},
            "windows": len(state["windows"]),
        }}

    g = StateGraph(Case)
    g.add_node("load", load)
    g.add_node("score_window", score_window)
    g.add_node("aggregate", aggregate)
    g.add_node("review", review)
    g.add_node("propose", propose)
    g.add_edge(START, "load")
    g.add_conditional_edges("load", fan_out, ["score_window", "propose"])
    g.add_edge("score_window", "aggregate")
    g.add_conditional_edges("aggregate", needs_review, ["review", "propose"])
    g.add_edge("review", "propose")
    g.add_edge("propose", END)
    return g.compile(checkpointer=checkpointer)


def initial_state(case: dict[str, Any], candidates: list[dict], sizing: config.Sizing,
                  scorer: str = "stub", routing: Optional[dict[str, float]] = None) -> Case:
    return {"document_id": case["id"], "text": case["text"],
            "existing_ids": case.get("existing_ids"), "candidates": candidates,
            "sizing": sizing.__dict__, "window_scores": [], "scorer": scorer,
            "routing": routing or config.ROUTING[scorer], "path": case.get("path")}


def _excerpt(text: str, span: Optional[tuple[int, int]], pad: int = 40) -> Optional[str]:
    if not span:
        return None
    s, e = span
    return ("…" if s > pad else "") + text[max(0, s - pad):e + pad] + ("…" if e + pad < len(text) else "")
