"""Load the synthetic labelled fixtures."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures.json"
_FILLER = ("The rest of the drive was traffic, the radio and a long list of errands. "
           "Nothing in this stretch names any piece of work. ")


def filler(n: int) -> str:
    return (_FILLER * (n // len(_FILLER) + 1))[:n]


def load(path: Path = FIXTURES) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    data = json.loads(path.read_text())
    cases = []
    for raw in data["cases"]:
        text = "".join(p if isinstance(p, str) else filler(p["filler"]) for p in raw["parts"])
        cases.append({**raw, "text": text})
    return data["candidates"], cases


def by_id(case_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    candidates, cases = load()
    for case in cases:
        if case["id"] == case_id:
            return candidates, case
    raise KeyError(f"no fixture {case_id!r}; have: {', '.join(c['id'] for c in cases)}")
