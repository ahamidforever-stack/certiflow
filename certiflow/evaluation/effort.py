"""Human review effort per document: how much of the AI's text people changed, and what became of each finding.

Numbers only, never text. "AI text" is the ``formatted`` stage (what the translator received), "final" the text as it
was approved. Works on stored jobs, no model calls."""
from __future__ import annotations

import difflib
import json
from pathlib import Path

from ..model import Block, Document
from ..validation import AUTO_AGENT

# audit records of one action by a person in the review screen
ACTIONS = {"review_edit", "review_change", "review_flag", "review_group", "review_change_group", "review_resolve_all",
           "rerun_started"}
SHOWN = ("fixed", "not_an_error", "accepted_as_is")       # how a finding shown to a person can end


def _texts(b: Block) -> list[str]:
    return [c.translated_text for r in b.rows for c in r.cells] if b.rows else [b.translated_text]


def _changed_chars(a: str, b: str) -> int:
    if a == b:
        return 0
    return sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2
               in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op != "equal")


def document_effort(ai: Document, final: Document) -> dict:
    """``rules``: per automatic check, how its findings ended (an open or automatically closed one is not counted)."""
    before = {b.id: _texts(b) for b in ai.blocks}
    out = {"blocks": 0, "blocks_edited": 0, "chars": 0, "chars_changed": 0, "rules": {}}
    for b in final.blocks:
        old, new = before.get(b.id, []), _texts(b)
        if b.type.value != "page_break" and (any(old) or any(new)):
            old = old + [""] * (len(new) - len(old))
            d = sum(_changed_chars(x, y) for x, y in zip(old, new))
            out["blocks"] += 1
            out["blocks_edited"] += d > 0
            out["chars"] += sum(map(len, new))
            out["chars_changed"] += d
        for f in b.flags:
            if f.agent == AUTO_AGENT and f.resolved and f.outcome in SHOWN:
                r = out["rules"].setdefault(f.code, dict.fromkeys(SHOWN, 0))
                r[f.outcome] += 1
    return out


def job_effort(job_dir: Path) -> dict | None:
    """All documents of a job added up, plus the number of actions by people. None without a finished AI text."""
    total: dict | None = None
    docs = job_dir / "docs"
    for p in sorted(docs.glob("d*.formatted.json")):
        ai = Document.model_validate_json(p.read_text("utf-8"))
        rp = docs / p.name.replace(".formatted.", ".reviewed.")
        e = document_effort(ai, Document.model_validate_json(rp.read_text("utf-8")) if rp.exists() else ai)
        if total is None:
            total = e
            continue
        for k in ("blocks", "blocks_edited", "chars", "chars_changed"):
            total[k] += e[k]
        for code, r in e["rules"].items():
            t = total["rules"].setdefault(code, dict.fromkeys(SHOWN, 0))
            for k in SHOWN:
                t[k] += r[k]
    if total is None:
        return None
    total["actions"] = 0
    audit = job_dir / "audit.jsonl"
    for line in audit.read_text("utf-8").splitlines() if audit.exists() else []:
        try:
            total["actions"] += json.loads(line).get("kind") in ACTIONS
        except ValueError:
            continue
    return total


def main(dirs: list[str]) -> int:
    print("| job | blocks | changed by people | characters changed | actions |\n|---|---|---|---|---|")
    for d in dirs:
        e = job_effort(Path(d))
        if e:
            print(f"| {Path(d).name} | {e['blocks']} | {e['blocks_edited']} | "
                  f"{e['chars_changed'] / max(e['chars'], 1):.1%} | {e['actions']} |")
    return 0
