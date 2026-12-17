"""Scorers: P(window mentions project) plus the span that drove the score.

`StubScorer` is deterministic and offline. It stands in for Jev so the
experiment can test ORCHESTRATION (fan-out, review pauses, resume, evidence)
without spend or private data. Its numbers say nothing about Jev's quality.

Scoring shape (a hypothesis, mirrors how sanctions screening treats aliases):
- exact name/alias match           -> 0.95
- fuzzy match, similarity >= 0.92  -> 0.72  (ASR mangling: "quil mark")
- fuzzy match, similarity >= 0.85  -> 0.62  (near miss: "lantern fishing")
- exact match on a *weak* alias    -> 0.65  (alias that is also a common word,
                                              like OFAC's "weak a.k.a.")
- otherwise                        -> 0.03
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Optional, Protocol

_TOKEN = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Hit:
    project_id: str
    p: float
    span: Optional[tuple[int, int]]  # absolute offsets into the document
    matched: Optional[str]           # the term (name or alias) that matched
    rule: str


class Scorer(Protocol):
    def score(self, window: str, offset: int, candidates: list[dict[str, Any]]) -> list[Hit]: ...


def _tokens(text: str) -> list[tuple[str, int, int]]:
    lowered = text.lower()
    return [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(lowered)]


def _norm(term: str) -> str:
    return " ".join(t for t, _, _ in _tokens(term))


class StubScorer:
    """Deterministic fuzzy matcher over word n-grams. No network, no model."""

    name = "stub"

    def score(self, window: str, offset: int, candidates: list[dict[str, Any]]) -> list[Hit]:
        toks = _tokens(window)
        hits = []
        for cand in candidates:
            best = Hit(cand["project_id"], 0.03, None, None, "none")
            terms = [(cand["name"], False)] + [(a, False) for a in cand.get("aliases", [])] \
                + [(a, True) for a in cand.get("weak_aliases", [])]
            for term, weak in terms:
                target = _norm(term)
                n = max(1, len(target.split()))
                for i in range(len(toks) - n + 1):
                    gram = toks[i:i + n]
                    text = " ".join(t for t, _, _ in gram)
                    sim = 1.0 if text == target else SequenceMatcher(None, text, target).ratio()
                    if sim == 1.0:
                        p, rule = (0.65, "weak_alias_exact") if weak else (0.95, "exact")
                    elif weak:
                        continue  # a fuzzy hit on a common word is noise
                    elif sim >= 0.92:
                        p, rule = 0.72, "fuzzy_high"
                    elif sim >= 0.85:
                        p, rule = 0.62, "fuzzy_near"
                    else:
                        continue
                    if p > best.p:
                        span = (offset + gram[0][1], offset + gram[-1][2])
                        best = Hit(cand["project_id"], p, span, term, rule)
            hits.append(best)
        return hits
