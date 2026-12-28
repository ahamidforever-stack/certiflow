"""Auto-detected language: a model that writes "English" instead of "en" must never fail the job."""
from types import SimpleNamespace

import pytest

from certiflow.agents import steps
from certiflow.agents.contracts import IntakePageOut
from certiflow.model import Document
from certiflow.pipeline.job import Job
from certiflow.profiles import language_code


@pytest.mark.parametrize("raw, code", [
    ("en", "en"), (" EN ", "en"), ("en-GB", "en"), ("pt_BR", "pt"), ("eng", "en"), ("English", "en"),
    ("Portuguese", "pt"), ("العربية", "ar"), ("Chinese", "zh"), ("zh-Hans", "zh"),
    ("Klingon", "Klingon"),     # unknown: kept, get_profile reports it
])
def test_language_code(raw, code):
    assert language_code(raw) == code


def _intake(monkeypatch, languages, source_language):
    out = IntakePageOut(languages=languages, rotation_needed=0, has_stamp=False, has_signature=False,
                        has_handwriting=False, has_table=False, removed_artifacts=[], blocks=[], uncertain_regions=[])
    scan = SimpleNamespace(number=1, image=SimpleNamespace(width=10, height=20), mean_conf=None)
    monkeypatch.setattr(steps, "scan_document", lambda *a: [scan])
    monkeypatch.setattr(steps, "_intake_page", lambda *a: out)
    ctx = SimpleNamespace(settings=SimpleNamespace(pipeline=SimpleNamespace(ocr_dpi=300)),
                          pair=SimpleNamespace(source=SimpleNamespace(ocr_pack="eng")))
    return steps.intake(ctx, None, "d01", "t", source_language, "ar")


def test_intake_auto_stores_codes(monkeypatch):
    doc = _intake(monkeypatch, ["English", "en-GB", "Arabic"], "auto")
    assert doc.source_language == "en"
    assert doc.pages[0].languages == ["en", "ar"]


def test_saved_intake_with_language_name_is_repaired_on_load(tmp_path):
    f = tmp_path / "d01.intake.json"
    f.write_text(Document(id="d01", title="t", source_language="Portuguese", target_language="ar",
                          blocks=[]).model_dump_json(), "utf-8")
    job = SimpleNamespace(doc_path=lambda *_: f)
    assert Job.load_doc(job, "d01", "intake").source_language == "pt"
