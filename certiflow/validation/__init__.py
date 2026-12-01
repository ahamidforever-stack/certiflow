"""Deterministic validation of a translated document (no model calls).

One entry point, ``run``, used by the pipeline, the review API (after every change), approval and release.
It wraps the existing checks (``agents.steps.deterministic_qa`` / ``qa.scan``) without changing their rules.

Deterministic findings are *state*: a finding is open while its check fails on the current text. Each run
replaces the open automated flags of the checked blocks with the current findings, so a fixed problem disappears
and a new one appears at once. A finding a reviewer already resolved (same code and detail) stays resolved and is
not raised again; if the detail changes (e.g. another figure is now missing) it is a new finding.
"""
from __future__ import annotations

from typing import Iterable, Optional

from ..model import Block, Document, Flag, Severity

AUTO_AGENT = "qa_auto"          # the agent name the pipeline already uses for deterministic findings


class ValidationFailed(RuntimeError):
    """The checks could not run. Callers treat this as a blocker (fail closed)."""


def _issues(doc: Document, only: Optional[set[str]]):
    from ..agents.steps import deterministic_qa     # local import: steps imports qa.scan, not this module
    try:
        return deterministic_qa(None, doc, only)
    except Exception as e:  # noqa: BLE001 - any failure must block, never pass silently
        raise ValidationFailed(f"validation could not run: {type(e).__name__}") from e


def findings(doc: Document, blocks: Optional[Iterable[str]] = None) -> dict[str, list[Flag]]:
    """Current deterministic findings per block id, as flags, without changing the document."""
    only = set(blocks) if blocks is not None else None
    out: dict[str, list[Flag]] = {}
    for i in _issues(doc, only):
        if i.id:
            out.setdefault(i.id, []).append(Flag(code=i.code, severity=Severity(i.severity), message=i.message,
                                                 agent=AUTO_AGENT, rule=f"scan.{i.code}"))
    return out


def run(doc: Document, blocks: Optional[Iterable[str]] = None, cause: str = "user") -> list[Flag]:
    """Re-check ``blocks`` (all translatable blocks when None) and update their automated flags in place.

    A finding that no longer fails is closed with evidence: ``fixed`` when a person changed the text (``cause=
    "user"``), ``auto_resolved`` after an automatic change (``cause="auto"``). Returns the findings that are new on
    the checked blocks. Raises ``ValidationFailed`` if the checks crash."""
    from ..agents.steps import translatable
    only = set(blocks) if blocks is not None else None
    new = findings(doc, only)
    checked = [b for b in translatable(doc) if only is None or b.id in only]
    out: list[Flag] = []
    for b in checked:
        out += _replace(b, new.get(b.id, []), "fixed" if cause == "user" else "auto_resolved")
    return out


def _replace(b: Block, current: list[Flag], outcome: str) -> list[Flag]:
    from datetime import datetime, timezone
    still = {(f.code, f.message) for f in current}
    for f in b.flags:
        if f.agent == AUTO_AGENT and not f.resolved and (f.code, f.message) not in still:
            f.resolved, f.outcome, f.resolved_by = True, outcome, "validation"
            f.resolved_at = datetime.now(timezone.utc)
    # a human override (or a pre-7.2 resolution) is not raised again for the same finding; anything closed by a
    # passing check is raised again if it comes back
    decided = {(f.code, f.message) for f in b.flags if f.agent == AUTO_AGENT and f.resolved
               and f.outcome in (None, "not_an_error", "accepted_as_is")}
    open_now = {(f.code, f.message) for f in b.flags if f.agent == AUTO_AGENT and not f.resolved}
    fresh = [f for f in current if (f.code, f.message) not in decided | open_now]
    b.flags = b.flags + fresh
    return fresh


def open_blockers(doc: Document) -> list[str]:
    return [b.id for b in doc.blocks if any(f.severity == Severity.blocker and not f.resolved for f in b.flags)]
