"""JevScorer: the live pass's Jev question set, one request per graph window.

- Questions come from the live pass's `question()` so wording matches production.
- Too-large windows are halved once, exactly as the live pass does.
- Jev returns probabilities, not spans. The evidence span is LOCATED afterwards
  by searching the window for the project's name/aliases (rule suffix
  `+located`); `None` when nothing is found. That span is a pointer for the
  reviewer, not something Jev claimed.
- `CachingScorer` memoizes by (text hash, offset) so baseline and graph see the
  same answers (Jev jitters ~±0.06 between identical requests) and a document
  costs one Jev pass, not three.
"""

from __future__ import annotations

import hashlib
import os
import threading
from typing import Any, Callable, Optional

import live
from scorer import Hit, StubScorer
from wax import jev, provider


class JevScorer:
    name = "jev"

    def __init__(self, *, key: Optional[str] = None, post: Optional[Callable[..., dict]] = None,
                 model: Optional[str] = None, url: Optional[str] = None):
        self._key = key
        self._post = post
        self.model = model or os.environ.get("WAX_JEV_MODEL", "").strip() or jev.DEFAULT_MODEL
        self.url = url or os.environ.get("WAX_JEV_URL", "").strip() or jev.DEFAULT_URL
        self._locator = StubScorer()
        self._lock = threading.Lock()
        self.calls: list[dict[str, Any]] = []   # provenance: model, cost, tokens, request id per call

    def _key_once(self) -> str:
        with self._lock:
            if self._key is None:
                self._key = live.api_key()
            return self._key

    def _decide(self, text: str, questions: dict[str, Any]) -> list[jev.Decision]:
        kw = dict(key=self._key_once(), model=self.model, url=self.url, post=self._post)
        try:
            return [jev.decide({"transcript": text}, questions, **kw)]
        except provider.ProviderError as exc:
            if exc.reason_code != "jev_too_large":
                raise
            lp = live.live_pass()
            size = len(text) // 2 + lp.WINDOW_OVERLAP
            return [jev.decide({"transcript": part}, questions, **kw)
                    for part in provider.windows(text, size, lp.WINDOW_OVERLAP)]

    def score(self, window: str, offset: int, candidates: list[dict[str, Any]]) -> list[Hit]:
        lp = live.live_pass()
        questions = {c["project_id"]: lp.question({"aliases": [], "about": "", **c}) for c in candidates}
        decisions = self._decide(window, questions)
        with self._lock:
            self.calls += [{"model": d.model, "cost": d.cost, "input_tokens": d.input_tokens,
                            "request_id": d.request_id} for d in decisions]
        located = {h.project_id: h for h in self._locator.score(window, offset, candidates)}
        hits = []
        for c in candidates:
            pid = c["project_id"]
            p = max(d.noul(pid) for d in decisions)
            loc = located.get(pid)
            span = loc.span if loc and loc.span else None
            hits.append(Hit(pid, p, span, loc.matched if span else None,
                            "jev+located" if span else "jev"))
        return hits


class CachingScorer:
    def __init__(self, inner):
        self.inner = inner
        self.name = getattr(inner, "name", type(inner).__name__)
        self._cache: dict[tuple[str, int, int], list[Hit]] = {}
        self._lock = threading.Lock()

    def score(self, window: str, offset: int, candidates: list[dict[str, Any]]) -> list[Hit]:
        key = (hashlib.sha256(window.encode()).hexdigest(), offset, len(candidates))
        with self._lock:
            if key in self._cache:
                return list(self._cache[key])
        hits = self.inner.score(window, offset, candidates)
        with self._lock:
            self._cache[key] = hits
        return list(hits)


def make(name: str):
    if name == "stub":
        return StubScorer()
    if name == "jev":
        return CachingScorer(JevScorer())
    raise ValueError(f"unknown scorer {name!r} (stub|jev)")

