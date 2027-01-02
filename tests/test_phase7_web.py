"""Phase 7 through the API: re-validation after edits, approval bound to content, owner-only personal stamp,
grouped decisions and the quality summary."""
import json
import re

from certiflow.model import Document, Flag, HistoryEntry, Severity

from .test_web import H, _to_review, client, needs_tools, src_pdf, wait_status, web  # noqa: F401 (fixtures)


def _figure_block(model):
    for b in model["blocks"]:
        if b.get("rows") or not b.get("translated_text"):
            continue
        figs = re.findall(r"\d+", b.get("source_text", ""))
        if figs and all(f in b["translated_text"] for f in figs):
            return b, figs
    raise AssertionError("no block with figures in the sample")


@needs_tools
def test_edit_is_rechecked_and_approval_is_bound_to_the_text(web, src_pdf):
    cfg, app = web
    c = client(app, "translator1")
    jid = _to_review(c, src_pdf)
    base = f"/api/jobs/{jid}/documents/d01"
    r = c.get(base).json()
    assert "summary" in r and r["summary"]["blockers"] == []
    b, figs = _figure_block(r["model"])
    good = b["translated_text"]

    # a typo removes a figure: blocker at once, approval refused
    bad = good.replace(figs[0], "", 1)
    r = c.put(f"{base}/blocks/{b['id']}", json={"text": bad}, headers=H)
    assert r.status_code == 200 and b["id"] in r.json()["open_blockers"]
    assert r.json()["summary"]["blockers"]
    v = c.get(f"{base}/validation").json()
    assert v["ok"] and any(f["block"] == b["id"] and f["severity"] == "blocker" for f in v["findings"])
    assert c.post(f"/api/jobs/{jid}/approve", json={}, headers=H).status_code == 409

    # fixing the text closes the finding as "fixed" with no Resolve click
    r = c.put(f"{base}/blocks/{b['id']}", json={"text": good}, headers=H)
    assert r.json()["open_blockers"] == []
    blk = next(x for x in r.json()["model"]["blocks"] if x["id"] == b["id"])
    assert any(f.get("outcome") == "fixed" for f in blk["flags"])
    assert r.json()["summary"]["done"]["fixed"] >= 1

    # an admin may not approve a job carrying a translator's personal stamp (deny by default)
    a = client(app, "admin")
    assert a.get(f"/api/jobs/{jid}").json()["may_approve"] is False
    assert a.post(f"/api/jobs/{jid}/approve", json={}, headers=H).status_code == 403
    assert c.get(f"/api/jobs/{jid}").json()["may_approve"] is True

    r = c.post(f"/api/jobs/{jid}/approve", json={}, headers=H)
    assert r.status_code == 200 and len(r.json()["documents"]["d01"]) == 12
    wait_status(c, jid, {"released"})
    from certiflow.web import runner
    from certiflow.pipeline.job import content_hash
    jd = runner.job_dir(cfg, jid)
    appr = json.loads((jd / "approval.json").read_text("utf-8"))
    doc = Document.model_validate_json((jd / "docs" / "d01.reviewed.json").read_text("utf-8"))
    assert appr["docs"]["d01"] == content_hash(doc) and appr["approved_by"] == "translator1"


@needs_tools
def test_group_decisions_changes_and_activity(web, src_pdf):
    cfg, app = web
    c = client(app, "translator1")
    jid = _to_review(c, src_pdf)
    base = f"/api/jobs/{jid}/documents/d01"
    from certiflow.web import runner
    jd = runner.job_dir(cfg, jid)
    src = next(p for p in (jd / "docs" / "d01.reviewed.json", jd / "docs" / "d01.formatted.json") if p.exists())
    doc = Document.model_validate_json(src.read_text("utf-8"))
    texts = [b for b in doc.blocks if b.translated_text and not b.rows][:3]
    for b in texts:   # three identical AI findings and a material AI change on each block
        b.flags.append(Flag(code="wrong_term", severity=Severity.major, agent="qa", message="term"))
        b.history.append(HistoryEntry(actor="proofreader", old=b.translated_text + " x", new=b.translated_text,
                                      reason="accuracy: meaning"))
    (jd / "docs" / "d01.reviewed.json").write_text(doc.model_dump_json(exclude_defaults=True), "utf-8")

    s = c.get(base).json()["summary"]
    [g] = [g for g in s["decisions"] if g["code"] == "wrong_term"]
    assert g["count"] == 3 and g["key"] == "qa:wrong_term"
    [ch] = [x for x in s["changes"] if x["key"] == "proofreader:accuracy"]
    assert ch["count"] == 3 and "accuracy" in ch["reasons"]

    assert c.post(f"{base}/issues/decide", json={"group": g["key"], "decision": "maybe"}, headers=H).status_code == 422
    r = c.post(f"{base}/issues/decide", json={"group": g["key"], "decision": "not_an_error", "reason": "office term"},
               headers=H)
    assert r.status_code == 200 and not [x for x in r.json()["summary"]["decisions"] if x["code"] == "wrong_term"]
    assert r.json()["summary"]["done"]["overridden"] >= 3

    r = c.post(f"{base}/changes/decide", json={"group": "proofreader:accuracy", "decision": "accept"}, headers=H)
    assert r.status_code == 200 and not [x for x in r.json()["summary"]["changes"] if x["key"] == "proofreader:accuracy"]

    assert c.post(f"/api/jobs/{jid}/activity", json={"clicks": 7}, headers=H).json()["ok"]
    from certiflow.web.db import JobEvent, session_factory
    with session_factory(cfg.database_url)() as s:
        ev = [e for e in s.query(JobEvent).filter_by(job_id=jid, kind="review_activity")]
        assert ev and ev[-1].data == {"clicks": 7}                  # per job, never per person
    c.post(f"/api/jobs/{jid}/activity", json={"clicks": 0, "seconds": 999_999}, headers=H)
    c.post(f"/api/jobs/{jid}/activity", json={"clicks": 0, "seconds": -5}, headers=H)
    with session_factory(cfg.database_url)() as s:
        ev = [e.data for e in s.query(JobEvent).filter_by(job_id=jid, kind="review_activity")]
        assert ev == [{"clicks": 7}, {"clicks": 0, "seconds": 3600}]    # one report is capped, nonsense is ignored

    # a blocker cannot be closed by a decision without a reason
    doc = Document.model_validate_json((jd / "docs" / "d01.reviewed.json").read_text("utf-8"))
    doc.blocks[0].flags.append(Flag(code="wrong_meaning", severity=Severity.blocker, agent="qa", message="m"))
    (jd / "docs" / "d01.reviewed.json").write_text(doc.model_dump_json(exclude_defaults=True), "utf-8")
    r = c.post(f"{base}/issues/decide", json={"group": "qa:wrong_meaning", "decision": "accepted_as_is"}, headers=H)
    assert r.status_code == 422
    r = c.post(f"{base}/issues/decide", json={"group": "qa:wrong_meaning", "decision": "accepted_as_is",
                                              "reason": "checked with the client"}, headers=H)
    assert r.status_code == 200 and r.json()["open_blockers"] == []
    # the audit records the decision without the reason text
    audit = (jd / "audit.jsonl").read_text("utf-8")
    assert "review_group" in audit and "checked with the client" not in audit


@needs_tools
def test_resolve_all_in_one_click(web, src_pdf):
    cfg, app = web
    c = client(app, "translator1")
    jid = _to_review(c, src_pdf)
    base = f"/api/jobs/{jid}/documents/d01"
    from certiflow.web import runner
    jd = runner.job_dir(cfg, jid)
    src = next(p for p in (jd / "docs" / "d01.reviewed.json", jd / "docs" / "d01.formatted.json") if p.exists())
    doc = Document.model_validate_json(src.read_text("utf-8"))
    texts = [b for b in doc.blocks if b.translated_text and not b.rows][:3]
    for b in texts:
        b.flags.append(Flag(code="wrong_term", severity=Severity.major, agent="qa", message="term"))
        b.history.append(HistoryEntry(actor="proofreader", old=b.translated_text + " x", new=b.translated_text,
                                      reason="accuracy: meaning"))
    texts[0].flags.append(Flag(code="wrong_meaning", severity=Severity.blocker, agent="qa", message="m"))
    before = [b.translated_text for b in texts]
    (jd / "docs" / "d01.reviewed.json").write_text(doc.model_dump_json(exclude_defaults=True), "utf-8")

    r = c.post(f"{base}/resolve-all", json={}, headers=H)
    assert r.status_code == 200
    s = r.json()["summary"]
    assert s["decisions"] == [] and s["changes"] == []
    assert [g["key"] for g in s["blockers"]] == ["qa:wrong_meaning"]       # blockers are never included
    after = {b["id"]: b.get("translated_text") for b in r.json()["model"]["blocks"]}
    assert [after[b.id] for b in texts] == before                           # accepting does not change the text
    assert "review_resolve_all" in (jd / "audit.jsonl").read_text("utf-8")
    assert c.post(f"{base}/resolve-all", json={}, headers=H).status_code == 422   # nothing left to resolve
