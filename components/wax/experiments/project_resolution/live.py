"""Real-transcript plumbing, borrowed from the live pass rather than copied.

The live `project-extraction` script is loaded as a module, so the Jev
question wording, alias hints, existing-id rule and key resolution are the
exact ones Wax runs. If the pass changes, this experiment changes with it.
"""

from __future__ import annotations

import functools
import importlib.machinery
import importlib.util
import os
from pathlib import Path
from typing import Any, Optional

import config
from wax import frontmatter, pjregistry, provider  # noqa: F401  (config put wax on sys.path)


@functools.cache
def live_pass():
    loader = importlib.machinery.SourceFileLoader("wax_project_extraction_live", str(config.LIVE_PASS))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def registry_candidates() -> list[dict[str, Any]]:
    """{project_id, name, aliases, about} for every live registry project, with Wax's alias hints."""
    projects = pjregistry.candidates(pjregistry.fetch_registry())
    if not projects:
        raise pjregistry.RegistryError("registry_invalid", "the registry lists no candidate projects")
    hints = pjregistry.load_aliases()
    return [pjregistry.hinted(p, hints) for p in projects]


def api_key() -> str:
    """WAX_JEV_API_KEY if set, else `op read` of the pass's op:// ref. Never printed or written."""
    lp = live_pass()
    return provider.resolve_key(env_var=lp.KEY_ENV,
                                op_ref=os.environ.get("WAX_JEV_API_KEY_OP", lp.DEFAULT_KEY_OP).strip())


def read_document(path: Path, *, rescore: bool = False) -> dict[str, Any]:
    """A transcript as a graph case: id, judged text, and any human-supplied project-ids.

    rescore=True ignores the note's project-ids (they stay as `hint_project_ids`)
    so the matcher actually runs; the live pass would short-circuit on them.
    """
    fm, body = frontmatter.read(path)
    text = provider.document_text(body)
    existing: Optional[list[str]] = None if rescore else live_pass().existing_ids(fm)
    doc_id = str(fm.get(frontmatter.ITEM_KEY) or path.stem)
    return {"id": doc_id, "text": text, "existing_ids": existing, "path": str(path),
            "hint_project_ids": fm.get("project-ids") or []}
