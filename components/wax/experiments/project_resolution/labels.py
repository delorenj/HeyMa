"""Draft a labels file for real transcripts.

    uv run python labels.py draft ~/code/DeLoDocs/Transcripts/2026121*.md > "$XDG_STATE_HOME/wax/pr-labels.yaml"
    uv run python labels.py draft --recent 15 > ~/.local/state/wax/pr-labels.yaml

Every case starts as `gold: null` (skipped by eval). Read each transcript and
write the projects it really discusses: `[]` means genuinely none. The note's
existing `project-ids` appear as a comment: a HINT that is often machine-made,
not ground truth. Keep the file outside the repo: it describes private notes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import live

TRANSCRIPTS = Path.home() / "code" / "DeLoDocs" / "Transcripts"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft")
    d.add_argument("paths", nargs="*", type=Path)
    d.add_argument("--recent", type=int, help=f"the N newest notes in {TRANSCRIPTS}")
    args = ap.parse_args(argv)
    paths = list(args.paths)
    if args.recent:
        paths += sorted(TRANSCRIPTS.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)[:args.recent]
    if not paths:
        ap.error("no transcripts given")
    ids = sorted(c["project_id"] for c in live.registry_candidates())
    print("# Project-resolution labels. gold: null = unlabelled (skipped); [] = no project.")
    print(f"# Registry ids ({len(ids)}): {', '.join(ids)}")
    print("cases:")
    for path in paths:
        try:
            case = live.read_document(path.expanduser().resolve(), rescore=True)
        except Exception as exc:  # unreadable or invalid project-ids: say so, keep going
            print(f"# skipped {path}: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        hint = case.get("hint_project_ids") or []
        print(f"  - path: {case['path']}")
        print(f"    gold: null   # note says: {hint or '-'}; {len(case['text'])} chars")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
