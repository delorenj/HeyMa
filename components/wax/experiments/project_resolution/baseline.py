"""The live pass's decision rule, run on the same scorer the graph uses.

Mirrors `decide_windows` + `build_result` in config/passes.d/bin/project-extraction:
best probability per project over windows, one threshold (short vs long
document), rank, cap. No review band: anything >= threshold is accepted.
"""

from __future__ import annotations

from typing import Any, Optional

import config
from scorer import Scorer


def decide(text: str, candidates: list[dict[str, Any]], scorer: Scorer,
           sizing: config.Sizing, existing_ids: Optional[list[str]] = None) -> dict[str, Any]:
    if existing_ids:
        return {"project-ids": list(existing_ids), "source": "existing", "evidence": {}}
    best: dict[str, Any] = {}
    for start, end in config.window_spans(text, sizing):
        for hit in scorer.score(text[start:end], start, candidates):
            if hit.project_id not in best or hit.p > best[hit.project_id].p:
                best[hit.project_id] = hit
    threshold = (config.DEFAULT_MIN_P if len(text) <= sizing.short_document_chars
                 else config.DEFAULT_MIN_P_LONG)
    ranked = sorted(best.values(), key=lambda h: (-h.p, h.project_id))
    accepted = [h for h in ranked if h.p >= threshold][:config.MAX_PROJECTS]
    return {
        "project-ids": [h.project_id for h in accepted],
        "source": "baseline",
        "evidence": {h.project_id: {"p": h.p, "span": h.span, "rule": h.rule} for h in accepted},
        "threshold": threshold,
    }
