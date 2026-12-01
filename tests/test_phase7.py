"""Phase 7.1: release safety. Re-validation after every change, approval bound to content, owner-only personal stamp."""
import json
import shutil

import pytest

from certiflow import samples, validation
from certiflow.assets import AssetError, AssetLibrary
from certiflow.builder.package import ReleaseBlocked
from certiflow.llm.mock_agents import make_mock
from certiflow.model import Document, Flag, JobSpec, Severity, StampChoice
from certiflow.pipeline.job import Job, content_hash

from .conftest import pair_model

needs_tools = pytest.mark.skipif(shutil.which("tesseract") is None or shutil.which("soffice") is None,
                                 reason="tesseract and LibreOffice required")


def _doc() -> Document:
    """One clean EN>AR paragraph: every figure of the source is in the translation."""
    return Document.model_validate({"id": "t", "title": "t", "source_language": "en", "target_language": "ar",
                                    "blocks": [pair_model("en", "ar").blocks[1].model_dump()]})


def _para(doc):
    return next(b for b in doc.blocks if b.id == "p1")


# ------------------------------------------------------------------ validation as state

def test_a_lost_figure_is_found_and_a_fix_closes_it():
    doc = _doc()
    assert validation.run(doc) == []                       # the sample translation keeps every figure
    b = _para(doc)
    good = b.translated_text
    b.translated_text = good.replace("14/03/2019", "14/03/2018")
    fresh = validation.run(doc, {"p1"})
    codes = {f.code for f in fresh}
    assert "number_mismatch" in codes and all(f.agent == "qa_auto" for f in fresh)
    assert any(f.rule == "scan.number_mismatch" for f in fresh)
    assert validation.open_blockers(doc) == ["p1"]
    b.translated_text = good                               # fixed: the finding closes itself, no click needed
    assert validation.run(doc, {"p1"}) == []
    assert validation.open_blockers(doc) == []


def test_a_resolved_finding_is_not_raised_again_but_a_new_one_is():
    doc = _doc()
    b = _para(doc)
    b.translated_text = b.translated_text.replace("14/03/2019", "")
    [f] = [f for f in validation.run(doc, {"p1"}) if f.severity == Severity.blocker]
    f.resolved, f.resolution = True, "date written in words"
    assert not [x for x in validation.run(doc, {"p1"}) if x.severity == Severity.blocker]   # same finding: stays resolved
    b.translated_text = b.translated_text.replace("784-1990-1234567-1", "")                  # a different problem
    fresh = [x for x in validation.run(doc, {"p1"}) if x.severity == Severity.blocker]
    assert len(fresh) == 1 and fresh[0].message != f.message
    assert validation.open_blockers(doc) == ["p1"]


def test_other_agents_flags_are_kept():
    doc = _doc()
    b = _para(doc)
    b.flags.append(Flag(code="wrong_meaning", severity=Severity.major, agent="qa", message="m"))
    validation.run(doc)
    assert [f.code for f in b.flags] == ["wrong_meaning"]


def test_checks_that_cannot_run_fail_closed(monkeypatch):
    from certiflow.agents import steps
    monkeypatch.setattr(steps, "deterministic_qa", lambda *a, **k: 1 / 0)
    with pytest.raises(validation.ValidationFailed):
        validation.run(_doc())


# ------------------------------------------------------------------ content hash

def test_content_hash_follows_the_text_not_the_bookkeeping():
    doc = _doc()
    h = content_hash(doc)
    _para(doc).flags.append(Flag(code="x", message="y"))
    _para(doc).history.clear()
    assert content_hash(doc) == h
    _para(doc).translated_text += " "
    assert content_hash(doc) != h


# ------------------------------------------------------------------ stamp policy (D3)

def test_personal_stamp_is_owner_only_admins_included(tmp_path):
    lib_dir = tmp_path / "lib"
    samples.make_library(lib_dir)
    lib = AssetLibrary(lib_dir / "library.json")
    stamp, _sig = lib.stamp_for(StampChoice.certified, "translator1")
    assert stamp.owner_user == "translator1"
    admin = next(u for u in lib.lib.users if u.role == "admin")
    assert not lib.can_use(admin, stamp)
    with pytest.raises(AssetError):
        lib.stamp_for(StampChoice.certified, admin.id)       # no fallback to another translator's stamp
    office = next(a for a in lib.lib.assets if a.type == "stamp_office")
    assert lib.can_use(admin, office)


# ------------------------------------------------------------------ pipeline: approval bound to content

def _to_review(tmp_path, lib_dir, src):
    jd = Job.create(tmp_path / "job", [src], "en", "ar", JobSpec(stamp="certified", user_id="translator1"),
                    lib_dir / "library.json")
    job = Job(jd, make_mock("ar"))
    job.run()
    r = job.run(resume={"by": "translator1"})
    assert [w["waiting_for"] for w in r["waiting"]] == ["final_review"]
    return job


@pytest.fixture(scope="module")
def src(tmp_path_factory):
    return samples.make_source_pdf(tmp_path_factory.mktemp("p7") / "en.pdf")


@needs_tools
def test_release_refuses_text_changed_after_approval_and_accepts_a_new_approval(tmp_path, lib_dir, src):
    job = _to_review(tmp_path, lib_dir, src)
    doc = job.review_doc("d01")
    b = next(x for x in doc.blocks if x.translated_text and not x.rows)
    # plant a blocker so the first release attempt stops after approval.json is written
    b.flags.append(Flag(code="wrong_meaning", severity=Severity.blocker, agent="qa", message="m"))
    job.save_doc(doc, "reviewed")
    with pytest.raises(ReleaseBlocked):
        job.run(resume={"approved_by": "translator1"})
    first = json.loads((job.dir / "approval.json").read_text("utf-8"))
    assert first["docs"]["d01"] == content_hash(doc)

    # the reviewer changes the text and resolves the flag: the earlier approval no longer covers it
    b.translated_text += " (مراجع)"
    b.flags[-1].resolved = True
    job.save_doc(doc, "reviewed")
    job.settings.pipeline.require_approval_hash = True
    events_before = (job.dir / "audit.jsonl").read_text("utf-8").count("approval_superseded")
    # a new approval through the graph (CLI path) records the new hash and releases
    r = job.run(resume={"approved_by": "translator1"})
    assert r["stage"] == "released"
    second = json.loads((job.dir / "approval.json").read_text("utf-8"))
    assert second["docs"]["d01"] == content_hash(doc) != first["docs"]["d01"]
    assert (job.dir / "audit.jsonl").read_text("utf-8").count("approval_superseded") == events_before


@needs_tools
def test_release_blocks_on_a_hash_mismatch(tmp_path, lib_dir, src):
    job = _to_review(tmp_path, lib_dir, src)
    doc = job.review_doc("d01")
    job.write_approval("translator1", None, {"d01": "0" * 64})       # approval of some other content
    with pytest.raises(ReleaseBlocked, match="changed after approval"):
        job.n_release({})
    assert "approval_superseded" in (job.dir / "audit.jsonl").read_text("utf-8")
    job.write_approval("translator1", None, {"d01": content_hash(doc)})
    assert job.n_release({})["stage"] == "released"


@needs_tools
def test_release_runs_the_checks_again(tmp_path, lib_dir, src):
    job = _to_review(tmp_path, lib_dir, src)
    doc = job.review_doc("d01")
    b = next(x for x in doc.blocks if any(ch.isdigit() for ch in x.source_text) and not x.rows)
    b.translated_text = "".join(ch for ch in b.translated_text if not ch.isdigit())    # figures lost, no flag yet
    b.flags = []
    job.save_doc(doc, "reviewed")
    job.write_approval("translator1", None, {"d01": content_hash(doc)})
    with pytest.raises(ReleaseBlocked, match="blockers"):
        job.n_release({})


@needs_tools
def test_personal_stamp_job_released_only_by_its_owner(tmp_path, lib_dir, src):
    job = _to_review(tmp_path, lib_dir, src)
    job.write_approval("admin", None, job.review_hashes())
    with pytest.raises(ReleaseBlocked, match="owner"):
        job.n_release({})


@needs_tools
def test_rerun_revalidates_changed_blocks(tmp_path, lib_dir, src):
    job = _to_review(tmp_path, lib_dir, src)
    doc = job.review_doc("d01")
    b = next(x for x in doc.blocks if any(ch.isdigit() for ch in x.source_text) and not x.rows)

    class Dropper:                                            # a translator that drops every digit
        def call(self, req):
            res = make_mock("ar").call(req)
            if req.agent == "translator":
                for t in res.data.blocks:
                    t.text = "".join(ch for ch in t.text if not ch.isdigit())
            return res
    job.client = Dropper()
    job.rerun("d01", "translator", [b.id])
    after = next(x for x in job.review_doc("d01").blocks if x.id == b.id)
    assert any(f.agent == "qa_auto" and f.severity == Severity.blocker and not f.resolved for f in after.flags)


# ================================================================== Phase 7.2: exception-based review

from certiflow import issues  # noqa: E402
from certiflow.model import HistoryEntry  # noqa: E402
from certiflow.review import ReviewConflict, decide_change, decide_changes, resolve_flag  # noqa: E402


def _blk(doc, i=0):
    return doc.blocks[i]


def test_fixed_by_a_person_is_recorded_as_fixed_not_as_a_click():
    doc = _doc()
    b = _blk(doc)
    good = b.translated_text
    b.translated_text = good.replace("14/03/2019", "")
    validation.run(doc)
    b.translated_text = good
    validation.run(doc, {b.id}, cause="user")
    closed = [f for f in b.flags if f.resolved]
    assert closed and all(f.outcome == "fixed" and f.resolved_by == "validation" for f in closed)
    s = issues.summary(doc, [])
    assert s["blockers"] == [] and s["done"]["fixed"] == len(closed)


def test_a_finding_closed_by_a_check_comes_back_if_the_problem_returns():
    doc = _doc()
    b = _blk(doc)
    good = b.translated_text
    b.translated_text = good.replace("14/03/2019", "")
    validation.run(doc)
    b.translated_text = good
    validation.run(doc)
    b.translated_text = good.replace("14/03/2019", "")
    validation.run(doc)
    assert validation.open_blockers(doc) == [b.id]


def test_an_override_is_never_reported_as_fixed():
    doc = _doc()
    b = _blk(doc)
    b.translated_text = b.translated_text.replace("14/03/2019", "")
    validation.run(doc)
    i = next(k for k, f in enumerate(b.flags) if f.severity == Severity.blocker)
    resolve_flag(doc, b.id, i, "translator1", "written in words", outcome="not_an_error")
    assert b.flags[i].outcome == "not_an_error"
    assert issues.summary(doc, [])["done"]["fixed"] == 0
    assert issues.summary(doc, [])["done"]["overridden"] == 1


def test_identical_findings_form_one_group_and_one_decision_closes_all():
    doc = Document.model_validate({"id": "t", "title": "t", "source_language": "en", "target_language": "ar",
                                   "blocks": [{"id": f"b{i}", "type": "paragraph", "source_page": 1,
                                               "source_text": "Ref 2019", "translated_text": "مرجع"} for i in range(5)]})
    validation.run(doc)
    gs = [g for g in issues.groups(doc) if g["tier"] == "blocker"]
    assert len(gs) == 1 and gs[0]["count"] == 5 and len(gs[0]["blocks"]) == 5
    with pytest.raises(issues.DecisionError):
        issues.decide_group(doc, gs[0]["key"], "translator1", "not_an_error", "")     # a blocker needs a reason
    assert issues.decide_group(doc, gs[0]["key"], "translator1", "not_an_error", "year written as a word") == 5
    assert validation.open_blockers(doc) == []
    assert all(f.outcome == "not_an_error" and f.resolution for b in doc.blocks for f in b.flags)
    validation.run(doc)                                    # the same finding is not raised again after the override
    assert validation.open_blockers(doc) == []


def test_different_blocker_values_are_never_one_group():
    doc = Document.model_validate({"id": "t", "title": "t", "source_language": "en", "target_language": "ar",
                                   "blocks": [{"id": "a", "type": "paragraph", "source_text": "Ref 2019", "translated_text": "x"},
                                              {"id": "b", "type": "paragraph", "source_text": "Ref 2020", "translated_text": "x"}]})
    validation.run(doc)
    assert len([g for g in issues.groups(doc) if g["tier"] == "blocker"]) == 2


def test_intake_reading_findings_are_grouped_per_page():
    doc = _doc()
    for i, b in enumerate(doc.blocks[:1] * 1):
        b.flags += [Flag(code="low_confidence", severity=Severity.major, agent="intake", message="0.5"),
                    Flag(code="illegible", severity=Severity.major, agent="intake_zoom", message="x")]
    keys = {g["key"] for g in issues.groups(doc)}
    assert keys == {"low_confidence@p1", "illegible@p1"}


@pytest.mark.parametrize("text", [
    "نص ، مع فاصلة .", "Hello , world .", "a ،، b", "x ,, y", "Total .5 kg", "Wait ...", "etc..", "١٢ ، ٣٤ .",
    "https://a.b/c ,", "AB-12 , CD-34 .", "  leading , ", "no change here"])
def test_autofix_never_changes_letters_or_digits(text):
    new = issues._fix_text(text, {"space_before_punctuation", "doubled_punctuation"})
    assert issues._skeleton(new) == issues._skeleton(text)
    assert ".5" in new if ".5" in text else True                  # a space before a decimal point is left alone
    assert "..." in new if "..." in text else True


def test_autofix_applies_only_where_flagged_and_closes_the_finding():
    doc = Document.model_validate({"id": "t", "title": "t", "source_language": "en", "target_language": "ar",
                                   "blocks": [{"id": "a", "type": "paragraph", "source_text": "Hello, world.",
                                               "translated_text": "مرحبا ، عالم ."}]})
    validation.run(doc, cause="auto")
    assert issues.autofix(doc) == ["a"]
    validation.run(doc, ["a"], cause="auto")
    b = doc.blocks[0]
    assert b.translated_text == "مرحبا، عالم."
    assert b.history[-1].actor == "autofix" and b.history[-1].review == "accepted"
    assert any(f.outcome == "auto_resolved" for f in b.flags) and not [f for f in b.flags if not f.resolved]


def _change(old, new, reason="grammar: x", actor="proofreader"):
    return HistoryEntry(actor=actor, old=old, new=new, reason=reason)


AR_NEG = ["لا", "لم", "غير", "عدم"]


@pytest.mark.parametrize("old,new,reason,why", [
    ("رقم 123", "رقم 124", "grammar: x", "figures"),
    ("الرمز AB-123", "الرمز AB-124", "grammar: x", "identifiers"),
    ("يحق له السفر", "لا يحق له السفر", "grammar: x", "negation"),
    ("يحق له السفر", "ويحق له السفر", "accuracy: x", "accuracy"),
    ("نص طويل جدا هنا", "شيء مختلف تماما", "grammar: x", "large"),
])
def test_material_changes_are_never_auto_accepted(old, new, reason, why):
    assert why in issues.material_reasons(_change(old, new, reason), _doc(), AR_NEG)


def test_low_risk_changes_are_accepted_and_can_still_be_rejected():
    doc = _doc()
    b = _blk(doc)
    old = b.translated_text
    new = old.replace("بأن", "أن")
    b.history.append(_change(old, new))
    b.translated_text = new
    assert issues.material_reasons(b.history[-1], doc, AR_NEG) == []
    assert issues.auto_accept(doc, AR_NEG) == 1
    h = b.history[-1]
    assert h.review == "accepted" and h.reviewed_by == issues.POLICY_ACTOR
    decide_change(doc, b.id, len(b.history) - 1, "translator1", accept=False)     # reject later: allowed
    assert b.translated_text == old
    with pytest.raises(ReviewConflict):
        decide_change(doc, b.id, len(b.history) - 2, "translator1", accept=False)


def test_change_groups_are_decided_together():
    doc = Document.model_validate({"id": "t", "title": "t", "source_language": "en", "target_language": "ar",
                                   "blocks": [{"id": f"b{i}", "type": "paragraph", "source_text": "s",
                                               "translated_text": "جديد"} for i in range(3)]})
    for b in doc.blocks:
        b.history.append(_change("قديم", "جديد", "accuracy: x"))
    [g] = issues.change_groups(doc, AR_NEG)
    assert g["key"] == "proofreader:accuracy" and g["count"] == 3 and "accuracy" in g["reasons"]
    assert decide_changes(doc, g["key"], "translator1", accept=True) == 3
    assert issues.change_groups(doc, AR_NEG) == []


def test_qa_drops_ai_findings_that_repeat_an_automated_one_and_keeps_closed_records():
    from certiflow.agents import steps
    from certiflow.agents.contracts import QAIssue, QAOut
    from certiflow.llm.client import LLMResult
    doc = _doc()
    b = _blk(doc)
    good = b.translated_text
    b.translated_text = good.replace("14/03/2019", "")

    class Ctx:
        class settings:
            class pipeline:
                chunk_blocks, chunk_max_pages = 40, 20
    calls = []

    def fake_call(ctx, agent, out, payload, **kw):
        calls.append(agent)
        return LLMResult(data=QAOut(issues=[QAIssue(id=b.id, severity="blocker", code="number_mismatch",
                                                    message="date missing", suggested_fix=None)]),
                         usage={}, model="m", latency_s=0, retries=0, raw_text="")
    import certiflow.agents.steps as st
    orig = st.call_agent
    st.call_agent = fake_call
    try:
        steps.qa(Ctx, doc)
        open_ = [f for f in b.flags if not f.resolved]
        assert open_ and {f.agent for f in open_} == {"qa_auto"}               # the AI duplicate is not shown
        assert any(f.code == "number_mismatch" for f in open_)
        b.translated_text = good
        st.call_agent = lambda *a, **k: LLMResult(data=QAOut(issues=[]), usage={}, model="m", latency_s=0, retries=0, raw_text="")
        steps.qa(Ctx, doc)
    finally:
        st.call_agent = orig
    assert not [f for f in b.flags if not f.resolved]
    assert all(f.outcome == "auto_resolved" for f in b.flags)


def test_replay_never_closes_a_blocker_that_still_fails():
    from certiflow.evaluation.replay import replay_document
    doc = _doc()
    _blk(doc).translated_text = _blk(doc).translated_text.replace("14/03/2019", "")
    validation.run(doc)
    r = replay_document(doc)
    assert r["before"]["blocker_flags"] == 1 and r["after"]["blocker_groups"] == 1
