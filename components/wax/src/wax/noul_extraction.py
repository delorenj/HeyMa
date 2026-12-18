"""The shared core of the Jev `noul` extraction passes (project-extraction, domain-extraction).

Both passes answer the same question about a document: which of a registry's
candidates does it talk about? They differ only in the candidate list (the
pjangler `projects` or `domains` map), the question wording, and the
frontmatter keys they write. Everything else lives here, once:

  * one `noul` question per candidate, asked in a single request;
  * windowing: up to 80K chars in one call, longer text in overlapping 60K
    windows, each candidate keeping its best window, with one halving retry
    when the question set outgrows Jev's token budget;
  * thresholds: P >= 0.6, or 0.75 above 30K chars where scores saturate
    (measured 2026-10-08 and re-calibrated on the ingress 2026-10-29; see
    project-extraction's docstring and HOLOCENE-TRANSCRIPTS-TAB.md F.11);
  * the pass contract: an existing non-empty id list is kept without a
    decision, an empty document is a skip, any registry or Jev failure exits
    nonzero with a reason code, and an empty list is written only when the
    decision succeeded and accepted nothing.

Passes call these functions through this module's attributes (`jev.decide`,
`provider.resolve_key`), so a test patching those on the shared modules
patches both passes.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from . import frontmatter, jev, pjregistry, provider

SINGLE_CALL_MAX_CHARS = 80_000
WINDOW_CHARS = 60_000
WINDOW_OVERLAP = 2_000
SHORT_DOCUMENT_CHARS = 30_000
DEFAULT_MIN_P = 0.6
DEFAULT_MIN_P_LONG = 0.75
# Candidates below this are noise; above it they show a near miss in evidence.
EVIDENCE_MIN_P = 0.2
KEY_ENV = "WAX_JEV_API_KEY"

# Deliberately free of examples: examples taken from real transcripts leaked
# into the measured scores for exactly the candidates they named.
NAME_NOTE = ("The transcript comes from speech recognition, which mangles names, so match by sound "
             "as well as spelling. A common word that merely resembles a name is not a mention.")


@dataclass(frozen=True)
class Kind:
    """What one extraction pass writes and how it is tuned."""

    ids_key: str                  # frontmatter key holding the ranked ids, e.g. "project-ids"
    names_key: str                # index-aligned display names, e.g. "projects"
    invalid_reason: str           # reason_code when an existing id list is not canonical
    noun: str                     # for messages: "project", "domain"
    default_key_op: str           # op:// reference of the Jev virtual key (WAX_JEV_API_KEY_OP overrides)
    min_p_env: str
    min_p_long_env: str
    max_items: int


def question_text(subject: str, noun: str, name: str, ident: str, aliases: list[str], about: str) -> dict[str, Any]:
    """The measured base wording; strict "real subject" wording lost brief mentions."""
    aka = f" Also known as: {', '.join(aliases)}." if aliases else ""
    desc = f" Description: {about}" if about else ""
    return jev.noul(
        f"Does the speaker in `transcript` talk about, work on, or explicitly refer to {subject} "
        f"\"{name}\" ({noun} id: {ident})?{aka}{desc} {NAME_NOTE}",
        true=f"The transcript discusses or refers to {name} ({ident}), possibly misspelled or misheard.",
        false=f"{name} ({ident}) is not discussed or referred to.",
    )


def existing_ids(fm: dict[str, Any], kind: Kind) -> Optional[list[str]]:
    """The note's own ids, None when absent or empty.

    Anything else that is not a list of canonical ids is refused rather than
    "repaired": a hand-written value is a human decision the pass cannot read.
    """
    value = fm.get(kind.ids_key)
    if value is None or value == "" or value == []:
        return None
    if (not isinstance(value, list) or not value
            or any(not isinstance(v, str) or not pjregistry.ID_RE.match(v) for v in value)
            or len(set(value)) != len(value)):
        raise provider.ProviderError(
            f"existing {kind.ids_key} is not a list of distinct canonical pjangler ids; preserving it",
            kind.invalid_reason)
    return value


def preserved(fm: dict[str, Any], ids: list[str], kind: Kind,
              known_names: Callable[[], dict[str, str]]) -> dict[str, Any]:
    """Reuse the note's ids; fill index-aligned names only if they are missing.

    `known_names` is called only when names are missing, and returns
    {id: display name} from the registry.
    """
    updates: dict[str, Any] = {kind.ids_key: ids}
    evidence: dict[str, Any] = {"source": "existing"}
    if fm.get(kind.names_key) in (None, "", []):
        try:
            known = known_names()
        except pjregistry.RegistryError as exc:
            # Names are a convenience; the ids are what was asked for.
            provider.note(f"note: {kind.noun} names not resolved ({exc.reason_code}): {exc}")
            evidence["registry"] = "unavailable"
        else:
            updates[kind.names_key] = [known.get(i, i) for i in ids]
            evidence["registry"] = "ok"
            unknown = [i for i in ids if i not in known]
            if unknown:
                evidence["unknown"] = unknown
    return {"wax_ep_version": 1, "frontmatter": updates, "evidence": evidence}


def decide_windows(text: str, questions: dict[str, Any], *, key: str, model: str,
                   url: str) -> tuple[dict[str, float], list[jev.Decision]]:
    """Each candidate's best probability over the document's windows."""
    pending = (provider.windows(text, WINDOW_CHARS, WINDOW_OVERLAP)
               if len(text) > SINGLE_CALL_MAX_CHARS else [text])
    best: dict[str, float] = {}
    decisions: list[jev.Decision] = []
    for window in pending:
        try:
            batch = [jev.decide({"transcript": window}, questions, key=key, model=model, url=url)]
        except provider.ProviderError as exc:
            if exc.reason_code != "jev_too_large":
                raise
            # The question set grows with the registry, so the budget left for
            # text shrinks over time. Halve once; never shrink without limit.
            provider.note(f"note: a {len(window)}-char window exceeded Jev's token budget; halving it")
            batch = []
            for part in provider.windows(window, len(window) // 2 + WINDOW_OVERLAP, WINDOW_OVERLAP):
                try:
                    batch.append(jev.decide({"transcript": part}, questions, key=key, model=model, url=url))
                except provider.ProviderError as again:
                    if again.reason_code == "jev_too_large":
                        raise provider.ProviderError(
                            f"a {len(part)}-char window still exceeds Jev's token budget after halving "
                            f"({len(questions)} questions)", "jev_too_large") from None
                    raise
        for decision in batch:
            decisions.append(decision)
            for cid in questions:
                best[cid] = max(best.get(cid, 0.0), decision.noul(cid))
    return best, decisions


def decide(text: str, questions: dict[str, Any], names: dict[str, str], kind: Kind
           ) -> tuple[list[str], dict[str, Any]]:
    """Ask Jev, apply the length-aware threshold, rank and cap.

    Returns (accepted ids most probable first, evidence). The evidence carries
    the keys every extraction pass shares; a pass adds its own on top.
    """
    key = provider.resolve_key(env_var=KEY_ENV,
                               op_ref=os.environ.get("WAX_JEV_API_KEY_OP", kind.default_key_op).strip())
    best, decisions = decide_windows(
        text, questions, key=key,
        model=os.environ.get("WAX_JEV_MODEL", "").strip() or jev.DEFAULT_MODEL,
        url=os.environ.get("WAX_JEV_URL", "").strip() or jev.DEFAULT_URL)

    if len(text) <= SHORT_DOCUMENT_CHARS:
        threshold = provider.env_number(kind.min_p_env, DEFAULT_MIN_P, minimum=0.01, maximum=1.0)
    else:
        threshold = provider.env_number(kind.min_p_long_env, DEFAULT_MIN_P_LONG, minimum=0.01, maximum=1.0)
    ranked = sorted(best.items(), key=lambda item: (-item[1], item[0]))
    accepted = [cid for cid, p in ranked if p >= threshold][:kind.max_items]
    evidence = {
        "model": ", ".join(sorted({d.model for d in decisions})),
        # None when the provider reported no cost (the ingress never does;
        # its spend log has it), rather than a fabricated 0.0.
        "cost": (round(sum(d.cost for d in decisions), 8)
                 if decisions and all(d.cost is not None for d in decisions) else None),
        "input_tokens": sum(d.input_tokens for d in decisions),
        "windows": len(decisions),
        "threshold": threshold,
        "candidates": len(questions),
        "probabilities": {cid: p for cid, p in ranked if p >= EVIDENCE_MIN_P},
        "request_ids": [d.request_id for d in decisions if d.request_id],
    }
    return accepted, evidence


def read_document(md: Path) -> tuple[dict[str, Any], str]:
    """(frontmatter, judged text); empty text means there is nothing to attribute."""
    fm, body = frontmatter.read(md)
    return fm, provider.document_text(body)


def empty_document() -> dict[str, Any]:
    """Nothing was said, so there is nothing to attribute: a skip, never a failure.

    A failing independent pass would keep an empty recording (a silent telnyx
    leg) from ever finalizing.
    """
    return {"wax_ep_version": 1, "state": "skipped", "reason_code": "empty_document"}


def main(prog: str, build_result: Callable[[Path], dict[str, Any]], argv: Optional[list[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(f"usage: {prog} DOCUMENT.md [ITEM_ID]", file=sys.stderr)
        return 2
    md = Path(args[0]).expanduser().resolve()
    if not md.is_file():
        return provider.fail("run_error", f"not a document file: {md}")
    try:
        result = build_result(md)
    except (provider.ProviderError, pjregistry.RegistryError) as exc:
        return provider.fail(exc.reason_code, str(exc))
    except OSError as exc:
        return provider.fail("run_error", f"{type(exc).__name__}: {exc}")
    provider.emit_result(result)
    return 0
