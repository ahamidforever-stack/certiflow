"""Exception-based review (Phase 7.2): show the translator only what needs their judgement.

Pure code, no model calls (design: docs/evolution/09-exception-based-review.md).

* ``tier`` / ``group_key`` / ``groups``: every open finding is a blocker, a decision or information, and identical
  findings form one group, so one decision covers them all.
* ``decide_group``: a human decision on a whole group. It is recorded as an *override* ("not_an_error" or
  "accepted_as_is"), never as "fixed": only a passing re-check closes a finding as fixed.
* ``autofix``: deterministic typographic corrections that cannot change meaning (no digit, letter or identifier is
  touched), applied to AI text in the pipeline only.
* ``material_reasons`` / ``auto_accept``: an AI change that touches figures, identifiers, glossary names, negation
  words, a meaning category, or rewrites a large part, stays for review; the others are accepted automatically and stay
  in the history, where they can still be rejected.
* ``FixLoop``: which blockers the pipeline may send back to the translator, and when it must stop and ask a person.
* ``summary``: the quality summary the review screen shows instead of long lists.
* ``workload``: number of required actions before/after this policy (for the lab replay).
"""
from __future__ import annotations

import difflib
import json
import os
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

from ..model import Block, Document, Flag, HistoryEntry

POLICY_FILE = Path(__file__).resolve().parents[2] / "config" / "issue_policy.json"
AGENT_ACTORS = {"translator", "proofreader", "qa", "formatter"}
AUTO = "qa_auto"
OVERRIDES = {"not_an_error", "accepted_as_is"}
POLICY_ACTOR = "policy:low_risk"
_EASTERN = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _now() -> datetime:
    return datetime.now(timezone.utc)


@lru_cache(maxsize=4)
def _load(path: str, _mtime: float) -> dict:
    return json.loads(Path(path).read_text("utf-8"))


def policy() -> dict:
    p = Path(os.environ.get("CERTIFLOW_ISSUE_POLICY") or POLICY_FILE)
    if not p.exists():
        return {"codes": {}, "model_default_tier": {"blocker": "blocker", "major": "decision", "minor": "info",
                                                     "info": "info"}, "model_duplicates_of_automated": [],
                "material_change": {"material_categories": ["accuracy", "omission"], "min_similarity": 0.6,
                                    "min_similarity_without_negation_list": 0.85}}
    return _load(str(p), p.stat().st_mtime)


def _sev(f: Flag) -> str:
    return f.severity.value if hasattr(f.severity, "value") else str(f.severity)


# ------------------------------------------------------------------ classification and grouping

def tier(f: Flag) -> Optional[str]:
    """blocker | decision | info for an open finding, None for a closed one. A blocker severity always wins."""
    if f.resolved:
        return None
    if _sev(f) == "blocker":
        return "blocker"
    rule = policy()["codes"].get(f.code)
    if rule and f.agent not in ("qa",):
        return rule.get("tier", "info")
    return policy()["model_default_tier"].get(_sev(f), "info")


def _detail(msg: str) -> str:
    """The specific part of a finding's message (after the last ': '), normalised for grouping."""
    d = msg.rsplit(": ", 1)[-1] if ": " in msg else msg
    return " ".join(d.split()).casefold()


def group_key(b: Block, f: Flag) -> str:
    rule = policy()["codes"].get(f.code, {})
    if rule.get("group") == "page":
        return f"{f.code}@p{b.source_page or 0}"
    if rule.get("group") == "code" and _sev(f) != "blocker":
        return f.code
    if f.agent == "qa":
        return f"qa:{f.code}"
    return f"{f.code}:{_detail(f.message)}"


def groups(doc: Document) -> list[dict]:
    """Open findings grouped, in document order. Each group: key, tier, code, agent, severity, count, blocks, pages,
    message (of the first member)."""
    out: dict[str, dict] = {}
    for b in doc.blocks:
        for f in b.flags:
            t = tier(f)
            if t is None:
                continue
            k = group_key(b, f)
            g = out.get(k)
            if g is None:
                g = out[k] = {"key": k, "tier": t, "code": f.code, "agent": f.agent, "severity": _sev(f), "count": 0,
                              "blocks": [], "pages": [], "message": f.message}
            if t == "blocker" and g["tier"] != "blocker":
                g["tier"], g["severity"] = "blocker", "blocker"
            g["count"] += 1
            if b.id not in g["blocks"]:
                g["blocks"].append(b.id)
            if b.source_page and b.source_page not in g["pages"]:
                g["pages"].append(b.source_page)
    return list(out.values())


class DecisionError(ValueError):
    pass


def decide_group(doc: Document, key: str, user: str, decision: str, reason: str = "") -> int:
    """Close every open finding of a group by a human decision (an override, never 'fixed'). Returns how many."""
    if decision not in OVERRIDES:
        raise DecisionError("decision must be not_an_error or accepted_as_is")
    members = [(b, f) for b in doc.blocks for f in b.flags if not f.resolved and group_key(b, f) == key]
    if not members:
        raise DecisionError(f"no open findings in group {key}")
    reason = reason.strip()
    if any(_sev(f) == "blocker" for _, f in members) and not reason:
        raise DecisionError("a blocker needs a reason")
    for _, f in members:
        f.resolved, f.outcome, f.resolved_by, f.resolved_at = True, decision, user, _now()
        f.resolution = reason or None
    return len(members)


# ------------------------------------------------------------------ fix-loop policy (Phase 8)

def _blockers(b: Block) -> list[Flag]:
    return [f for f in b.flags if not f.resolved and _sev(f) == "blocker"]


def _ai_fixable(f: Flag) -> bool:
    """Only findings of the code's own checks: a meaning problem reported by the AI reviewer is a human decision."""
    return f.agent != "qa" and bool(policy()["codes"].get(f.code, {}).get("ai_fix"))


class FixLoop:
    """Decides what one document's fix loop may send back to the translator.

    A finding gets one AI attempt. After an attempt, a block stays in the loop only when it made progress: none of its
    earlier findings came back and it has fewer blockers than before. Otherwise it goes to the person, because a
    finding that survives a fix is usually a false alarm, and another attempt rewrites correct text and costs money."""

    def __init__(self) -> None:
        self._seen: dict[str, set[tuple[str, str]]] = {}    # block -> findings already tried
        self._count: dict[str, int] = {}                    # block -> blockers before its last attempt
        self.stopped: list[str] = []                        # blocks handed to the person after a failed attempt

    def next_fixes(self, doc: Document) -> dict[str, list[str]]:
        """Blocks to fix now, with the problems to quote to the translator. Empty = stop. Counts as an attempt."""
        out: dict[str, list[str]] = {}
        for b in doc.blocks:
            if b.id in self.stopped:
                continue
            open_ = _blockers(b)
            fixable = [f for f in open_ if _ai_fixable(f)]
            if b.id in self._seen and open_:
                repeated = any((f.code, _detail(f.message)) in self._seen[b.id] for f in open_)
                if repeated or len(open_) >= self._count[b.id]:
                    self.stopped.append(b.id)
                    continue
            if fixable:
                out[b.id] = [f"{f.code}: {f.message}" for f in fixable]
                self._seen.setdefault(b.id, set()).update((f.code, _detail(f.message)) for f in fixable)
                self._count[b.id] = len(open_)
        return out


# ------------------------------------------------------------------ deterministic corrections (D9)

# Only marks that never take a space before them in the supported languages, never before a digit or an ellipsis.
_SPACE_BEFORE = re.compile(r"(?<=\S)[ \t ]+([,.،؛])(?![\d.])")
_DOUBLED = re.compile(r"([,،؛;])\1+|(?<!\.)\.\.(?!\.)")
_FIXERS = {
    "space_before_punctuation": lambda t: _SPACE_BEFORE.sub(r"\1", t),
    "doubled_punctuation": lambda t: _DOUBLED.sub(lambda m: m.group(1) or ".", t),
}


def _skeleton(t: str) -> str:
    """Everything that carries meaning: letters and digits, in order."""
    return "".join(ch for ch in t if ch.isalnum())


def _fix_text(t: str, codes: set[str]) -> str:
    new = t
    for c in codes:
        new = _FIXERS[c](new)
    return new if _skeleton(new) == _skeleton(t) else t        # safety net: never change a letter or a digit


def autofix(doc: Document) -> list[str]:
    """Apply the allowed typographic corrections to blocks with a matching open automated finding.

    AI text only (called by the pipeline). Every change is a history entry by ``autofix``. Returns the changed
    block ids; the caller re-validates them so the findings close as ``auto_resolved``."""
    allowed = {c for c, r in policy()["codes"].items() if r.get("autofix") and c in _FIXERS}
    changed = []
    for b in doc.blocks:
        codes = {f.code for f in b.flags if not f.resolved and f.agent == AUTO and f.code in allowed}
        if not codes:
            continue
        touched = False
        if b.rows:
            for i, r in enumerate(b.rows):
                for j, c in enumerate(r.cells):
                    if c.runs or c.blocks:
                        continue
                    new = _fix_text(c.translated_text, codes)
                    if new != c.translated_text:
                        b.history.append(HistoryEntry(actor="autofix", field=f"rows[{i}][{j}]", old=c.translated_text,
                                                      new=new, reason="typographic correction",
                                                      source="rule:" + ",".join(sorted(codes)), review="accepted",
                                                      reviewed_by=POLICY_ACTOR))
                        c.translated_text, touched = new, True
        elif not b.runs:
            new = _fix_text(b.translated_text, codes)
            if new != b.translated_text:
                b.history.append(HistoryEntry(actor="autofix", old=b.translated_text, new=new,
                                              reason="typographic correction", source="rule:" + ",".join(sorted(codes)),
                                              review="accepted", reviewed_by=POLICY_ACTOR))
                b.translated_text, touched = new, True
        if touched:
            changed.append(b.id)
    return changed


# ------------------------------------------------------------------ AI changes: material or low risk (D10)

def _digits(t: str) -> list[str]:
    return sorted(re.findall(r"\d+", (t or "").translate(_EASTERN)))


def _identifiers(t: str) -> list[str]:
    from ..qa.scan import _IDENT, _is_identifier
    return sorted(m for m in _IDENT.findall(t or "") if _is_identifier(m))


def _count_word(t: str, w: str) -> int:
    if " " in w:
        return t.count(w)
    toks = re.findall(r"[^\W\d_]+|n't", t.casefold())
    w = w.casefold()
    # a one-letter clitic joined in front (e.g. a conjunction) still counts; errs on the side of "material"
    return sum(1 for x in toks if x == w or (len(x) == len(w) + 1 and x.endswith(w)))


def material_reasons(h: HistoryEntry, doc: Document, negation_words: list[str]) -> list[str]:
    """Why an AI change must be looked at by the translator (empty list = low risk)."""
    mc = policy()["material_change"]
    old, new = h.old or "", h.new or ""
    out = []
    if _digits(old) != _digits(new):
        out.append("figures")
    if _identifiers(old) != _identifiers(new):
        out.append("identifiers")
    names = [g.target for g in doc.glossary if g.confirmed and g.kind in ("name", "organisation", "place") and g.target]
    if any((n in old) != (n in new) for n in names):
        out.append("names")
    if negation_words and any(_count_word(old, w) != _count_word(new, w) for w in negation_words):
        out.append("negation")
    cat = (h.reason or "").split(":", 1)[0].strip()
    if cat in mc["material_categories"]:
        out.append(cat)
    limit = mc["min_similarity"] if negation_words else mc["min_similarity_without_negation_list"]
    if difflib.SequenceMatcher(None, old, new, autojunk=False).ratio() < limit:
        out.append("large")
    return out


def pending_changes(doc: Document) -> list[tuple[Block, int, HistoryEntry]]:
    return [(b, i, h) for b in doc.blocks for i, h in enumerate(b.history)
            if h.actor in AGENT_ACTORS and h.old is not None and h.new is not None and h.old != h.new
            and h.review is None]


def auto_accept(doc: Document, negation_words: list[str]) -> int:
    """Accept the low-risk AI changes (they are already applied; this only records the decision)."""
    n = 0
    for _b, _i, h in pending_changes(doc):
        if not material_reasons(h, doc, negation_words):
            h.review, h.reviewed_by = "accepted", POLICY_ACTOR
            n += 1
    return n


def change_groups(doc: Document, negation_words: list[str]) -> list[dict]:
    """Pending AI changes grouped by agent and category, with why each needs a look."""
    out: dict[str, dict] = {}
    for b, i, h in pending_changes(doc):
        cat = (h.reason or "").split(":", 1)[0].strip() or "change"
        k = f"{h.actor}:{cat}"
        g = out.setdefault(k, {"key": k, "actor": h.actor, "category": cat, "count": 0, "blocks": [], "reasons": []})
        g["count"] += 1
        if b.id not in g["blocks"]:
            g["blocks"].append(b.id)
        for r in material_reasons(h, doc, negation_words):
            if r not in g["reasons"]:
                g["reasons"].append(r)
    return list(out.values())


# ------------------------------------------------------------------ summary and workload

def summary(doc: Document, negation_words: list[str]) -> dict:
    gs = groups(doc)
    flags = [f for b in doc.blocks for f in b.flags]
    hist = [h for b in doc.blocks for h in b.history]
    return {
        "blocks": sum(1 for b in doc.blocks if b.type.value != "page_break"),
        "blockers": [g for g in gs if g["tier"] == "blocker"],
        "decisions": [g for g in gs if g["tier"] == "decision"],
        "info": [g for g in gs if g["tier"] == "info"],
        "changes": change_groups(doc, negation_words),
        "done": {
            "corrected_automatically": sum(1 for h in hist if h.actor == "autofix"),
            "auto_resolved": sum(1 for f in flags if f.outcome == "auto_resolved"),
            "fixed": sum(1 for f in flags if f.outcome == "fixed"),
            "changes_accepted_automatically": sum(1 for h in hist if h.reviewed_by == POLICY_ACTOR
                                                  and h.actor in AGENT_ACTORS),
            "overridden": sum(1 for f in flags if f.resolved and (f.outcome in OVERRIDES or f.outcome is None)),
        },
    }


def workload(doc: Document, negation_words: list[str]) -> dict:
    """What the review screen puts in front of the translator, counts only (for the lab replay).

    Before (pre-7.2 editor): every open finding and every pending AI change is a list item; the readiness card needs
    each blocker resolved with a comment and each AI change accepted or rejected.
    After (this policy): one item per blocker group, decision group and material-change group; only blocker groups
    must be cleared, plus one confirmation of the open decisions in the approval dialog."""
    old_blockers = sum(1 for b in doc.blocks for f in b.flags if not f.resolved and _sev(f) == "blocker")
    old_warnings = sum(1 for b in doc.blocks for f in b.flags if not f.resolved and _sev(f) != "blocker")
    old_changes = len(pending_changes(doc))
    s = summary(doc, negation_words)
    nb, nd, nc = len(s["blockers"]), len(s["decisions"]), len(s["changes"])
    return {"before": {"blocker_flags": old_blockers, "pending_changes": old_changes, "warnings_listed": old_warnings,
                       "items_shown": old_blockers + old_changes + old_warnings,
                       "required_before_approval": old_blockers + old_changes},
            "after": {"blocker_groups": nb, "decision_groups": nd, "material_change_groups": nc,
                      "material_changes": sum(g["count"] for g in s["changes"]), "info_groups": len(s["info"]),
                      "items_shown": nb + nd + nc,
                      "required_before_approval": nb + (1 if nd else 0),
                      **s["done"]}}
