"""Review effort of released jobs (numbers only, per job, never per person) and re-checking of stored documents."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from ..evaluation.effort import SHOWN, job_effort
from .db import Job as JobRow
from .db import JobEvent, JobQuality, aware


def _review_times(s, job_id: str) -> dict:
    """``active_seconds``: reported by the review screen (None = never measured); ``elapsed_seconds``: from the first
    "ready for review" to the last approval, breaks included."""
    active, start, end = None, None, None
    for e in s.scalars(select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id)):
        d = e.data or {}
        if e.kind == "review_activity" and "seconds" in d:
            active = (active or 0) + int(d["seconds"])
        elif e.kind == "status" and d.get("status") == "waiting_review":
            start = start or aware(e.at)
        elif e.kind == "approved":
            end = aware(e.at)
    return {"active_seconds": active, "elapsed_seconds": int((end - start).total_seconds()) if start and end else None}


def sync_quality(s, job_id: str, jd: Path) -> bool:
    """Store the numbers of a released job; they stay when its files are deleted later. Caller commits."""
    e = job_effort(jd)
    if e is None:
        return False
    s.merge(JobQuality(job_id=job_id, data={**e, **_review_times(s, job_id)}))
    return True


def backfill(s, jobs_dir: Path) -> int:
    """Released jobs from before the table existed, while their files are still there. Caller commits."""
    have = set(s.scalars(select(JobQuality.job_id)))
    return sum(sync_quality(s, r.id, jobs_dir / r.id) for r in s.scalars(select(JobRow).where(JobRow.status == "released"))
               if r.id not in have)


def review_summary(s, since: datetime) -> dict:
    """Figures of the jobs approved since ``since``."""
    rows = s.execute(select(JobQuality.data, JobRow.pages).join(JobRow, JobRow.id == JobQuality.job_id)
                     .where(JobRow.approved_at >= since)).all()
    timed = [(d["active_seconds"], p) for d, p in rows if d.get("active_seconds") and p]
    rules: dict[str, dict] = {}
    for d, _ in rows:
        for code, r in d["rules"].items():
            t = rules.setdefault(code, {"code": code, "shown": 0, "not_an_error": 0})
            t["shown"] += sum(r[k] for k in SHOWN)
            t["not_an_error"] += r["not_an_error"]
    return {"jobs": len(rows), "blocks": sum(d["blocks"] for d, _ in rows),
            "blocks_edited": sum(d["blocks_edited"] for d, _ in rows),
            "actions": sum(d["actions"] for d, _ in rows), "timed_jobs": len(timed),
            "active_seconds_per_page": round(sum(a for a, _ in timed) / sum(p for _, p in timed)) if timed else None,
            "rules": sorted(rules.values(), key=lambda r: (-r["not_an_error"], -r["shown"], r["code"]))}


def recheck(jd: Path, dry_run: bool = False) -> dict:
    """Run today's checks again on a job that waits for review. Only findings change, never the text."""
    from .. import validation
    from ..pipeline.job import Job, content_hash
    job = Job(jd, None)
    out = {}
    for d in job.meta["documents"]:
        doc = job.review_doc(d["id"])
        before, h = len(validation.open_blockers(doc)), content_hash(doc)
        validation.run(doc, cause="auto")
        if content_hash(doc) != h:
            raise RuntimeError(f"{d['id']}: the text must not change in a re-check")
        out[d["id"]] = (before, len(validation.open_blockers(doc)))
        if not dry_run:
            job.save_doc(doc, "reviewed")
            job.event("recheck", document=d["id"], before=before, after=out[d["id"]][1])
    return out
