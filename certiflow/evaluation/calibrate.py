"""How reliable are the automatic checks? Offline, read-only, numbers only.

Two questions, answered on the stored text of past jobs:
* **False alarms:** what do today's checks report on the text as it stands? On a *released* text every blocker is
  probably a false alarm, because a certified translator approved that text.
* **Missed errors:** put one error into a correct block (a changed digit, a lost number) and see whether a blocker
  appears."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from .. import validation
from ..model import Block, Document
from ..qa.scan import _FIG


def _blockers(doc: Document, b: Block) -> set[tuple[str, str]]:
    found = validation.findings(doc.model_copy(update={"blocks": [b]}))
    return {(f.code, f.message) for fl in found.values() for f in fl if f.severity.value == "blocker"}


def _slots(b: Block) -> list:
    """The objects that hold the block's translated text: its plain cells, or the block itself."""
    return [c for r in b.rows for c in r.cells if not c.blocks] if b.rows else [b]


def _next_digit(ch: str) -> str:
    return chr(ord(ch) + 1) if int(ch) < 9 else chr(ord(ch) - 9)        # stays in the same digit script


def _number(t: str) -> tuple[int, int] | None:
    """The first figure (digits inside a word, as in O2, are not figures: the checks leave them out on purpose)."""
    m = _FIG.search(t)
    if m is None:
        return None
    i = j = m.start()
    while j < len(t) and t[j].isdecimal():
        j += 1
    return i, j


def inject(b: Block, kind: str) -> Block | None:
    """A copy of the block with one error in its first number; None if it has no number."""
    c = b.model_copy(deep=True)
    for s in _slots(c):
        span = _number(s.translated_text)
        if span:
            i, j = span
            t = s.translated_text
            s.translated_text = t[:j - 1] + _next_digit(t[j - 1]) + t[j:] if kind == "changed_digit" else t[:i] + t[j:]
            return c
    return None


def calibrate(doc: Document) -> dict:
    out = {"blocks": 0, "alarms": Counter(), "tried": Counter(), "caught": Counter()}
    for b in doc.blocks:
        if b.type.value == "page_break" or b.multilingual_duplicate:
            continue
        out["blocks"] += 1
        now = _blockers(doc, b)
        out["alarms"].update(code for code, _ in now)
        for kind in ("changed_digit", "lost_number"):
            bad = inject(b, kind)
            if bad is not None and not now:
                out["tried"][kind] += 1
                out["caught"][kind] += bool(_blockers(doc, bad))
    return out


def main(dirs: list[str]) -> int:
    print("| job | released | blocks | blockers on the text | changed digit: caught | lost number: caught |")
    print("|---|---|---|---|---|---|")
    for d in map(Path, dirs):
        for p in sorted((d / "docs").glob("d*.formatted.json")):
            rp = p.with_name(p.name.replace(".formatted.", ".reviewed."))
            r = calibrate(Document.model_validate_json((rp if rp.exists() else p).read_text("utf-8")))
            alarms = ", ".join(f"{k} {v}" for k, v in sorted(r["alarms"].items())) or "0"
            hit = [f"{r['caught'][k]}/{r['tried'][k]}" for k in ("changed_digit", "lost_number")]
            print(f"| {d.name} {p.name[:3]} | {'yes' if (d / 'release').exists() else 'no'} | {r['blocks']} | {alarms} | "
                  + " | ".join(hit) + " |")
    return 0
