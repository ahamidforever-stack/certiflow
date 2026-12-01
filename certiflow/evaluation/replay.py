"""Replay stored jobs through the exception-based review policy (Phase 7.2), offline and read-only.

For each job document (its latest review state) it reports, numbers only:
* what the pre-7.2 editor required: one resolve-with-comment per open blocker flag + one accept/reject per pending AI
  change (and how many warnings it listed);
* what the new policy requires after re-checking with today's rules, the typographic auto-fix and the auto-accept
  of low-risk changes: one action per blocker group, decision group and material-change group.

Nothing is written back to the job folder.
"""
from __future__ import annotations

from pathlib import Path

from .. import issues, validation
from ..model import Document
from ..profiles import get_profile

STAGES = ("formatted", "qa", "reviewed")     # what the translator faced when review started


def replay_document(doc: Document) -> dict:
    neg = get_profile(doc.target_language).negation_words
    before = issues.workload(doc, neg)["before"]
    d = doc.model_copy(deep=True)
    validation.run(d, cause="auto")              # today's checks on the stored text
    fixed = issues.autofix(d)
    if fixed:
        validation.run(d, fixed, cause="auto")
    issues.auto_accept(d, neg)
    after = issues.workload(d, neg)["after"]
    return {"blocks": len(doc.blocks), "before": before, "after": after}


def replay_job(job_dir: Path) -> dict:
    out = {}
    for p in sorted((job_dir / "docs").glob("d*.intake.json")):
        key = p.name.split(".")[0]
        src = next((job_dir / "docs" / f"{key}.{st}.json" for st in STAGES
                    if (job_dir / "docs" / f"{key}.{st}.json").exists()), None)
        if src is None:
            continue
        out[key] = {"stage": src.name.split(".")[1], **replay_document(Document.model_validate_json(src.read_text("utf-8")))}
    return out


def main(dirs: list[str]) -> int:
    rows = []
    for d in dirs:
        for key, r in replay_job(Path(d)).items():
            b, a = r["before"], r["after"]
            rows.append((Path(d).name, key, r["blocks"], b["blocker_flags"], b["pending_changes"], b["warnings_listed"],
                         b["items_shown"], b["required_before_approval"], a["blocker_groups"], a["decision_groups"],
                         a["material_change_groups"], a["material_changes"], a["info_groups"],
                         a["corrected_automatically"], a["auto_resolved"], a["changes_accepted_automatically"],
                         a["items_shown"], a["required_before_approval"]))
    head = ("job", "doc", "blocks", "B:blocker flags", "B:AI changes", "B:warnings", "B:items shown",
            "B:required", "A:blocker groups", "A:decision groups", "A:change groups", "A:material changes",
            "A:info groups", "A:auto-fixed", "A:auto-resolved", "A:auto-accepted", "A:items shown", "A:required")
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for r in rows:
        print("| " + " | ".join(str(x) for x in r) + " |")
    return 0
