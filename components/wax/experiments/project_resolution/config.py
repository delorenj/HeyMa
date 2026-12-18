"""Shared constants and windowing for the project-resolution experiment.

The decision constants mirror `config/passes.d/bin/project-extraction` (the live
pass). `tests/test_experiment.py::test_constants_mirror_the_live_pass` fails if the live pass changes them, so the
baseline this experiment compares against cannot silently drift from what Wax
actually runs.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

EXPERIMENT_VERSION = 1

HERE = Path(__file__).resolve().parent
COMPONENT_ROOT = next(p for p in HERE.parents if (p / "pyproject.toml").is_file()
                      and (p / "src" / "wax").is_dir())
LIVE_PASS = COMPONENT_ROOT / "config" / "passes.d" / "bin" / "project-extraction"

# Reuse Wax's own windowing rather than a copy (stdlib-only module).
sys.path.insert(0, str(COMPONENT_ROOT / "src"))
from wax import provider as wax_provider  # noqa: E402


@dataclass(frozen=True)
class Sizing:
    """Window and length cut-offs. `LIVE` is what the pass uses on real transcripts;
    `FIXTURE` scales the same shape down so a 3K-char synthetic note fans out."""
    single_call_max_chars: int
    window_chars: int
    window_overlap: int
    short_document_chars: int


LIVE = Sizing(single_call_max_chars=80_000, window_chars=60_000, window_overlap=2_000,
              short_document_chars=30_000)
FIXTURE = Sizing(single_call_max_chars=1_000, window_chars=800, window_overlap=80,
                 short_document_chars=1_200)

# Mirrored from the live pass (checked by test_constants_mirror_the_live_pass).
DEFAULT_MIN_P = 0.6
DEFAULT_MIN_P_LONG = 0.75
MAX_PROJECTS = 8
EVIDENCE_MIN_P = 0.2

# Experiment-only: the graph's three-way routing. Above AUTO_ACCEPT the graph
# links without asking; below REVIEW_FLOOR it rejects; between, a human decides.
# These are hypotheses to tune against the labelled set, not measured values.
AUTO_ACCEPT_P = 0.8
REVIEW_FLOOR_P = 0.5

# Per-scorer routing defaults. Jev's band straddles the live 0.6 threshold by
# more than its documented +-0.06 jitter (the live pass's Oct calibration). Hypotheses: tune on labelled data.
ROUTING = {
    "stub": {"auto_accept": AUTO_ACCEPT_P, "review_floor": REVIEW_FLOOR_P},
    "jev": {"auto_accept": 0.85, "review_floor": 0.45},
}


def window_spans(text: str, sizing: Sizing) -> list[tuple[int, int]]:
    """(start, end) offsets of the windows the live pass would score.

    Same cut points as `wax.provider.windows` (asserted in tests), but with
    offsets, so evidence can point back into the source text.
    """
    if len(text) <= sizing.single_call_max_chars:
        return [(0, len(text))]
    size, overlap = sizing.window_chars, sizing.window_overlap
    if size <= overlap:
        raise ValueError("window size must exceed the overlap")
    spans, start = [], 0
    while True:
        spans.append((start, min(start + size, len(text))))
        if start + size >= len(text):
            return spans
        start += size - overlap
