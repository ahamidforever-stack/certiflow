"""Phase 8.1: the fix loop stops when it does not help, and its cost is reported. No OCR, no LibreOffice, no API."""
import json

import pytest

from certiflow.agents import steps
from certiflow.agents.contracts import QAIssue
from certiflow.issues import FixLoop
from certiflow.llm.mock_agents import make_mock
from certiflow.model import Document, Flag, JobSpec, Severity
from certiflow.pipeline.job import Job
from certiflow.settings import load

from .conftest import pair_model

DET = "identifiers not kept exactly as written: "


def _flag(code, detail="X1", agent="qa_auto", severity="blocker"):
    return Flag(code=code, severity=Severity(severity), message=DET + detail, agent=agent)


def _doc(*flags) -> Document:
    d = pair_model("en", "ar")
    next(b for b in d.blocks if b.id == "p1").flags = list(flags)
    return d


def _block(doc, bid="p1"):
    return next(b for b in doc.blocks if b.id == bid)


# ------------------------------------------------------------------ the policy itself

def test_a_finding_gets_one_attempt_then_goes_to_the_person():
    doc, loop = _doc(_flag("identifier_changed")), FixLoop()
    assert list(loop.next_fixes(doc)) == ["p1"] and loop.stopped == []
    assert loop.next_fixes(doc) == {} and loop.stopped == ["p1"]         # the same finding came back
    assert _block(doc).flags[0].resolved is False                        # and it still blocks approval


def test_a_different_finding_without_progress_also_stops():
    doc, loop = _doc(_flag("identifier_changed", "X1")), FixLoop()
    loop.next_fixes(doc)
    _block(doc).flags = [_flag("number_mismatch", "7")]                  # one problem replaced by another
    assert loop.next_fixes(doc) == {} and loop.stopped == ["p1"]


def test_progress_allows_another_round():
    doc, loop = _doc(_flag("identifier_changed", "X1"), _flag("number_mismatch", "7")), FixLoop()
    assert len(loop.next_fixes(doc)["p1"]) == 2
    _block(doc).flags = [_flag("figure_added", "9")]                     # both solved, one new: fewer than before
    assert list(loop.next_fixes(doc)) == ["p1"] and loop.stopped == []
    _block(doc).flags = []
    assert loop.next_fixes(doc) == {} and loop.stopped == []


@pytest.mark.parametrize("flag", [_flag("wrong_meaning", agent="qa"), _flag("number_mismatch", agent="qa"),
                                  _flag("validation_failed"), _flag("leftover_source_script", severity="major")])
def test_judgement_and_minor_findings_are_never_sent_back(flag):
    loop = FixLoop()
    assert loop.next_fixes(_doc(flag)) == {} and loop.stopped == []


# ------------------------------------------------------------------ in the pipeline

def _job(tmp_path, lib_dir, client, **pipeline) -> Job:
    src = tmp_path / "s.pdf"
    src.write_bytes(b"%PDF-1.4")
    jd = Job.create(tmp_path / "job", [src], "en", "ar", JobSpec(stamp="certified", user_id="translator1"),
                    lib_dir / "library.json")
    st = load().model_copy(deep=True)
    for k, v in pipeline.items():
        setattr(st.pipeline, k, v)
    job = Job(jd, client, st)
    doc = pair_model("en", "ar")
    doc.id = "d01"
    for b in doc.blocks:                                                 # as Intake leaves it: no translation yet
        b.translated_text = ""
        for r in b.rows or []:
            for c in r.cells:
                c.translated_text = ""
    job.save_doc(doc, "intake")
    return job


def _records(job):
    return [json.loads(line) for line in (job.dir / "audit.jsonl").read_text("utf-8").splitlines()]


def _false_alarm(monkeypatch):
    """A check that is wrong about p1 whatever the translation says (the pattern of the $2.44 job)."""
    def check(ctx, doc, only=None):
        return [] if only is not None and "p1" not in only else \
            [QAIssue(id="p1", severity="blocker", code="identifier_changed", message=DET + "20MG", suggested_fix=None)]
    monkeypatch.setattr(steps, "deterministic_qa", check)


def test_repeated_false_alarm_costs_one_round_not_two(tmp_path, lib_dir, monkeypatch):
    _false_alarm(monkeypatch)
    (tmp_path / "old").mkdir(), (tmp_path / "new").mkdir()
    old = _job(tmp_path / "old", lib_dir, make_mock("ar"), fix_loop_policy=False, qa_max_loops=4)
    new = _job(tmp_path / "new", lib_dir, make_mock("ar"), qa_max_loops=4)
    assert old.process_document("d01") == 4                              # before: every allowed round is paid for
    assert new.process_document("d01") == 1
    rec = _records(new)
    assert [r["blocks"] for r in rec if r["kind"] == "qa_loop"] == [["p1"]]
    assert [r["blocks"] for r in rec if r["kind"] == "qa_loop_stopped"] == [["p1"]]
    b = _block(new.load_doc("d01", "formatted"))
    assert b.status.value == "needs_review"                              # the person decides; release stays blocked
    assert any(f.severity == Severity.blocker and not f.resolved for f in b.flags)
    in_loop = [r for r in rec if r["kind"] == "llm_call" and r["loop"]]
    assert [r["agent"] for r in in_loop] == ["translator", "proofreader", "qa"]
    for r in in_loop:                                                    # only the affected block, never the document
        sent = json.loads(r["prompt"]["user"].split("\n\n", 1)[1])
        assert [x["id"] for x in sent.get("translate") or sent["blocks"]] == ["p1"]


def test_a_real_error_is_still_fixed(tmp_path, lib_dir):
    job = _job(tmp_path, lib_dir, make_mock("ar", corrupt_once={"p1"}))
    assert job.process_document("d01") == 1
    b = _block(job.load_doc("d01", "formatted"))
    assert not any(f.severity == Severity.blocker and not f.resolved for f in b.flags)
    assert "784-1990-1234567-1" in b.translated_text and any(h.reason == "fix" for h in b.history)
    assert not [r for r in _records(job) if r["kind"] == "qa_loop_stopped"]


def test_a_wrong_table_shape_is_closed_when_the_retry_is_right(tmp_path, lib_dir):
    mock = make_mock("ar")
    good, state = mock.handlers["translator"], {"broken": True}

    def translator(req):
        out = good(req)
        for b in out["blocks"]:
            if b["id"] == "t1" and state.pop("broken", False):
                b["rows"] = b["rows"][:1]
        return out
    mock.handlers["translator"] = translator
    job = _job(tmp_path, lib_dir, mock)
    doc = job.load_doc("d01", "intake")
    for r in _block(doc, "t1").rows:
        for c in r.cells:
            c.source_text = "word"
    job.save_doc(doc, "intake")
    assert job.process_document("d01") == 1
    assert not any(f.severity == Severity.blocker and not f.resolved
                   for f in _block(job.load_doc("d01", "formatted"), "t1").flags)


# ------------------------------------------------------------------ cost of the rounds

def _log(tmp_path, records):
    tmp_path.mkdir(exist_ok=True)
    (tmp_path / "audit.jsonl").write_text("\n".join(json.dumps(r) for r in records), "utf-8")
    return tmp_path


def test_rounds_of_old_logs_follow_from_the_event_order(tmp_path):
    from certiflow.web.usage import _read_calls
    call = lambda agent, doc="d01", **k: {"kind": "llm_call", "agent": agent, "document": doc, **k}  # noqa: E731
    jd = _log(tmp_path / "j", [
        call("translator"), call("qa"), {"kind": "qa_loop", "document": "d01", "loop": 1},
        call("translator"), call("translator", "d02"), {"kind": "qa_loop", "document": "d01", "loop": 2}, call("qa"),
        call("formatter"), {"kind": "stage_done", "stage": "qa_format", "document": "d01"}, call("translator"),
        call("translator", loop=3)])
    assert [r["loop"] for r in _read_calls(jd)] == [0, 0, 1, 0, 2, 0, 0, 3]


def test_costs_page_shows_the_rounds_and_old_rows_are_filled_in(tmp_path):
    from datetime import datetime, timezone

    from certiflow.web.db import Base, Job as JobRow, LlmUsage, User, engine_for, session_factory
    from certiflow.web.usage import backfill, summary
    url = f"sqlite:///{tmp_path / 'x.db'}"
    Base.metadata.create_all(engine_for(url))
    at = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)
    call = {"kind": "llm_call", "agent": "translator", "document": "d01", "model": "m", "at": at.isoformat()}
    _log(tmp_path / "J1", [{**call, "cost_usd": 3.0}, {"kind": "qa_loop", "document": "d01", "loop": 1},
                           {**call, "cost_usd": 1.0}])
    with session_factory(url)() as s:
        u = User(username="t", name="T", role="admin", password_hash="x")
        s.add(u)
        s.flush()
        for j in ("J1", "GONE"):                                         # GONE: files purged, the rows must survive
            s.add(JobRow(id=j, created_by=u.id, title=j, source_language="en", target_language="ar", stamp="office", pages=1))
            s.flush()
            s.add(LlmUsage(job_id=j, at=at, agent="translator", model="m", cost_usd=4.0))
        s.commit()
        assert backfill(s, tmp_path) == 1 and backfill(s, tmp_path) == 0
        s.commit()
        r = summary(s, 7, "Asia/Dubai", now=at)
    assert r["total"]["cost_usd"] == 8.0                                 # totals unchanged
    assert r["loops"] == {"cost_usd": 1.0, "calls": 1, "share": 0.125}
    assert {j["id"]: j["loop_usd"] for j in r["top_jobs"]} == {"J1": 1.0, "GONE": 0.0}


# ------------------------------------------------------------------ 8.2: review effort, reliability, re-check

def test_effort_counts_what_people_changed_and_how_findings_ended():
    from certiflow.evaluation.effort import document_effort
    ai, final = pair_model("en", "ar"), pair_model("en", "ar")
    b = _block(final)
    b.translated_text = b.translated_text[:-1] + "!!"                    # one character replaced by two
    _block(final, "k1").rows[0].cells[0].translated_text += "x"
    done = [_flag("number_mismatch"), _flag("number_mismatch", "7"), _flag("figure_added"), _flag("wrong", agent="qa")]
    for f, o in zip(done, ("not_an_error", "fixed", "auto_resolved", "not_an_error")):
        f.resolved, f.outcome = True, o
    b.flags = done
    e = document_effort(ai, final)
    assert e["blocks_edited"] == 2 and e["chars_changed"] == 3 and e["blocks"] == len(final.blocks)
    assert e["rules"] == {"number_mismatch": {"fixed": 1, "not_an_error": 1, "accepted_as_is": 0}}


def test_injected_errors_change_only_the_first_figure():
    from certiflow.evaluation.calibrate import calibrate, inject
    from certiflow.model import Block
    b = Block(id="b", type="paragraph", source_text="O2 at 19 on 2026", translated_text="O2 ١٩ 2026")
    assert inject(b, "changed_digit").translated_text == "O2 ١٠ 2026"    # same digit script; the O2 symbol is no figure
    assert inject(b, "lost_number").translated_text == "O2  2026"
    assert b.translated_text == "O2 ١٩ 2026" and inject(Block(id="c", type="paragraph"), "lost_number") is None
    r = calibrate(_doc())
    assert r["tried"]["changed_digit"] >= 1 and r["caught"]["changed_digit"] == r["tried"]["changed_digit"]


def test_recheck_clears_stale_blockers_without_touching_the_text(tmp_path, lib_dir):
    from certiflow.pipeline.job import content_hash
    from certiflow.web.quality import recheck
    job = _job(tmp_path, lib_dir, make_mock("ar"))
    job.process_document("d01")
    doc = job.load_doc("d01", "formatted")
    _block(doc).flags = [_flag("identifier_changed", "20MG"), _flag("wrong_meaning", agent="qa")]
    h = content_hash(doc)
    job.save_doc(doc, "formatted")
    _block(doc, "h1").flags = []
    assert recheck(job.dir, dry_run=True) == {"d01": (1, 1)} and job.load_doc("d01", "reviewed") is None
    recheck(job.dir)
    after = job.load_doc("d01", "reviewed")
    stale, ai = _block(after).flags
    assert stale.outcome == "auto_resolved" and not ai.resolved          # only the automatic check is closed
    assert content_hash(after) == h and _records(job)[-1]["kind"] == "recheck"


def test_review_numbers_are_stored_per_job_and_summed(tmp_path, lib_dir):
    from datetime import datetime, timedelta, timezone

    from certiflow.web.db import Base, Job as JobRow, JobEvent, JobQuality, User, engine_for, session_factory
    from certiflow.web.quality import backfill, review_summary
    job = _job(tmp_path, lib_dir, make_mock("ar"))
    job.process_document("d01")
    job.event("review_edit", document="d01", block="p1")
    url = f"sqlite:///{tmp_path / 'q.db'}"
    Base.metadata.create_all(engine_for(url))
    t0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    with session_factory(url)() as s:
        u = User(username="t", name="T", role="admin", password_hash="x")
        s.add(u)
        s.flush()
        s.add(JobRow(id="job", created_by=u.id, title="t", source_language="en", target_language="ar", stamp="office",
                     pages=2, status="released", approved_at=t0))
        s.flush()
        for m, kind, data in ((0, "status", {"status": "waiting_review"}), (1, "review_activity", {"clicks": 3, "seconds": 60}),
                              (2, "review_activity", {"by": "t", "clicks": 1}), (3, "review_activity", {"clicks": 0, "seconds": 120}),
                              (10, "approved", {"by": "t"})):
            s.add(JobEvent(job_id="job", at=t0 + timedelta(minutes=m), kind=kind, data=data))
        s.commit()
        assert backfill(s, tmp_path) == 1 and backfill(s, tmp_path) == 0
        s.commit()
        d = s.get(JobQuality, "job").data
        assert d["active_seconds"] == 180 and d["elapsed_seconds"] == 600 and d["actions"] == 1
        assert "by" not in d and "t" not in d.values()                   # nothing about the person
        r = review_summary(s, t0 - timedelta(days=1))
        assert r["jobs"] == 1 and r["active_seconds_per_page"] == 90 and r["actions"] == 1
        empty = review_summary(s, t0 + timedelta(days=1))
        assert empty["jobs"] == 0 and empty["active_seconds_per_page"] is None
