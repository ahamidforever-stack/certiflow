# Phase 8 handover: document-type playbooks

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:** recognise the type of each source document (birth certificate, Emirates ID, medical report, court
judgment, …) and apply that type's office rules to reading, translating, checking and laying out the document. This
file is self-contained.

**Depends on**
- **Phases 1–5:** running.
- **Phase 6 (optional):** the translation memory; the playbook defines label precedence with it.
- **Phase 7 (optional):** quality learning; its proposals can target playbooks, and its metrics are grouped by
  document type.

Build so both optional phases are optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** This phase adds:
   - a playbook format and loader
   - a document classifier
   - one pipeline step
   - additions to the prompts, QA and Formatter
   - a few endpoints and screens
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   report every difference.
3. **Feature flag `playbooks.enabled`** (default `false`). With it off, behaviour, outputs and all tests are unchanged.
4. **Without a playbook, documents behave exactly as today:** an unrecognised type, or one with low confidence, falls
   back to the current generic behaviour.
5. **Work on a branch** (`feature/playbooks`), one commit per step of section 10, and open a PR at the end.
6. **Playbook files are office knowledge,** not client data. They can be committed, **except** any example texts
   taken from client documents. Use invented or anonymised examples only.

---

## 1. Goal

Most translation errors in certified work are **type-specific**:
- a field label translated differently from the office standard
- a fixed legal formula paraphrased
- an attestation stamp or MRZ line missed
- a required field left out
- a layout that differs from how the office always does that type

A **playbook** captures, per document type, how the office handles it. CertiFlow then:
1. **Recognises the type** automatically, or the user picks it.
2. **Gives each agent** that type's rules.
3. **Applies standard field labels and formulas** deterministically where possible.
4. **Checks** that the type's required elements are present and consistent.
5. **Lays out** the document the way the office always does for that type.

**Success metric:** with Phase 7, fewer corrections per page on document types that have a playbook, and the golden
score not lower.

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Intake | `certiflow/agents/steps.py` → `intake()`, `_intake_page()`, contract `IntakePageOut` | where the first-page text and blocks are available; `Document.document_type` |
| New-job "document type" | `web/src/pages/NewJob.tsx` (free text field `document_type`), API `POST /api/jobs` | replaced by a playbook select (with "Detect automatically" and "Other / generic") |
| Prompts | `certiflow/agents/prompts/*/vN.md`, `base.py` → `lang_vars()` / `call_agent()` | how placeholders are filled; active versions (Phases 6/7 may have v2/v3) |
| Glossary | `steps.glossary()`, `n_glossary` | playbook formulas and labels can pre-fill the glossary |
| QA | `steps.deterministic_qa()`, `steps.qa()` | add playbook checks to the deterministic QA |
| Formatter | `steps.format_document()` | apply playbook layout recipes deterministically |
| House style | `certiflow/house.py`; template asset `house_style` | the playbook layout uses house-style concepts (title, section bar, kv_table) |
| TM (Phase 6) | `certiflow/tm/lookup.py` | precedence: playbook labels vs TM |
| Quality (Phase 7) | `quality_corrections.document_type`, proposals `playbook_rule` | where playbook proposals write |
| Golden set | `inputs/golden_set/<pair>/<case>/` | add `document_type` to each case (`case.json`) for detection tests |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. The playbook format (`playbooks/<type_id>.yaml`)

One YAML file per document type, versioned in git and validated by a Pydantic model (`certiflow/playbooks/model.py`).
Office-specific overrides can live in `playbooks/office/<type_id>.yaml`, merged on top. Admins edit these later
through the UI; in this phase they are files plus a read-only admin view.

```yaml
id: birth_certificate
version: 1
names: {en: "Birth certificate", ar: "شهادة ميلاد"}
aliases: ["certificate of birth", "birth registration", "acte de naissance", "Geburtsurkunde", "شهادة الميلاد", "قيد ميلاد"]
detect:
  keywords:            # weighted; matched on normalised first-page text (any language)
    - {text: "birth", weight: 2}
    - {text: "place of birth", weight: 3}
    - {text: "date of birth", weight: 2}
    - {text: "father", weight: 1}
    - {text: "mother", weight: 1}
    - {text: "ميلاد", weight: 3}
  negative: ["death", "marriage", "وفاة", "زواج"]
  layout_hints: ["kv_table on page 1", "official seal", "registry number"]
  issuers: ["civil registry", "ministry of health", "registrar"]
applies_to:
  source_languages: ["*"]          # or a list
  target_languages: ["ar", "en"]   # rules below are per target language; others use generic behaviour

required:                          # what must be present in the translation (QA checks)
  fields: [child_name, date_of_birth, place_of_birth, father_name, mother_name, registration_number]
  elements:                        # visual elements Intake must report as note blocks
    - {kind: seal, min: 1, description: "issuing authority seal"}
    - {kind: signature, min: 1}
  optional_elements: [apostille, attestation_stamp, barcode, qr_code]

fields:                            # field id -> how to recognise its label, and the office's standard target label
  child_name:
    source_labels: ["name", "child's name", "full name", "nom", "الاسم"]
    target: {ar: "الاسم", en: "Name"}
  date_of_birth:
    source_labels: ["date of birth", "born on", "date de naissance", "تاريخ الميلاد"]
    target: {ar: "تاريخ الميلاد", en: "Date of Birth"}
    value_rule: keep_date_as_written
  place_of_birth:
    source_labels: ["place of birth", "lieu de naissance", "مكان الميلاد"]
    target: {ar: "مكان الميلاد", en: "Place of Birth"}
  father_name: {source_labels: ["father", "father's name", "اسم الأب"], target: {ar: "اسم الأب", en: "Father's Name"}}
  mother_name: {source_labels: ["mother", "mother's name", "اسم الأم"], target: {ar: "اسم الأم", en: "Mother's Name"}}
  registration_number:
    source_labels: ["registration no", "entry no", "رقم القيد"]
    target: {ar: "رقم القيد", en: "Registration No."}
    value_rule: keep_identifier

formulas:                          # fixed phrases and the office's standard rendering
  - source: ["this is to certify that", "it is hereby certified that"]
    target: {ar: "نشهد بأن", en: "This is to certify that"}
  - source: ["true copy of the original"]
    target: {ar: "صورة طبق الأصل", en: "True copy of the original"}

consistency:                       # cross-field checks
  - {rule: same_name_everywhere, fields: [child_name]}
  - {rule: date_not_after, field: date_of_birth, than: registration_date}

layout:                            # Formatter recipe (house-style concepts)
  title: {from: first_heading, level: 1}
  sections: [{match: "parents|الوالدين", level: 2}]
  field_blocks: kv_table           # field/value data always as kv_table
  kv_columns: 4                    # 2 = label|value, 4 = two pairs per row
  stamps_at: document_end_if_repeated
  page_break_before: [apostille]

agent_notes:                       # short type-specific guidance injected into prompts, per agent and target language
  intake: "Report the registry seal and any attestation stamps as separate notes; read the registration number digit by digit."
  translator:
    ar: "Use the standard field labels exactly. Transliterate personal names; keep the registration number as written."
    en: "Use the standard field labels exactly. Keep names as in the passport if provided."
  proofreader: "Check every field label against the standard list; check that the child's name is identical in all places."
  qa: "Every required field must appear once; dates must match the source exactly."
```

**Validation rules** (enforced by the Pydantic model and a test):
- `id` matches the filename.
- Every field in `required.fields` is defined in `fields`.
- Target labels exist for every language in `applies_to.target_languages`.
- `value_rule` is one of `keep_identifier`, `keep_date_as_written`, `keep_as_written`, `translate`.
- `consistency` rules use known rule names.

**Placeholders and caching:** playbook text that reaches prompts is static per (type, target language), so it stays
inside the cached prefix.

### 3.1 Initial set of playbooks (author in this phase)

| `id` | Typical documents | Notes |
|---|---|---|
| `generic` | everything else | today's behaviour; no extra rules |
| `birth_certificate` | birth certificates, birth registrations | parents' names, registration number |
| `marriage_certificate` | marriage contracts/certificates | both parties, witnesses, officiant, dowry fields |
| `divorce_certificate` | divorce deeds | parties, court/registry |
| `death_certificate` | death certificates | cause of death fields, informant |
| `emirates_id` | Emirates ID cards (front/back) | ID number format `784-YYYY-NNNNNNN-N`, card number, expiry; keep MRZ as written |
| `passport` | passport bio pages | MRZ kept exactly; name spelling from the MRZ is authoritative |
| `driving_licence` | licences | licence number, categories, issue/expiry |
| `police_clearance` | good conduct / police clearance | issuing authority, validity |
| `education_certificate` | degrees, diplomas, transcripts | grades tables (table layout), GPA, institution names, accreditation |
| `medical_report` | medical reports, treatment records, sick leave | sections (complaints, vitals, history, diagnosis with ICD codes kept, medications, procedures), patient header kv_table |
| `trade_licence` | commercial/trade licences, company registrations | licence number, activities list, partners |
| `company_documents` | memorandum/articles of association, board resolutions | numbered articles, legal formulas |
| `court_judgment` | judgments, court orders | parties, case number, operative part (منطوق الحكم) wording |
| `power_of_attorney` | POAs | principal/agent, powers list, notary block |
| `bank_statement` | statements, bank letters | transaction tables, amounts and dates exact |
| `employment_letter` | salary certificates, experience letters | employer, salary figures |
| `attestation_page` | apostille, MOFA/embassy attestation, notarisation pages | **attachment** playbook (section 4.3): applies per page, not per document |

**Authoring help:** `certiflow playbook draft --type <id> --examples <folder>` (section 9) drafts a playbook from
approved translations of that type; a person reviews it before it is committed.

---

## 4. Detection (`certiflow/playbooks/detect.py`)

### 4.1 When and how
- **When:** after Intake has read **page 1** (and page 2 if page 1 has fewer than 5 blocks), before the glossary step.
- **What is used:** the user's choice on the new-job screen wins when it is not "Detect automatically".
- **Step 1, keyword score:** normalise the text (reuse the Phase 6 `normalize()` if present, else NFKC + case-fold +
  Arabic normalisation). Score each playbook as Σ keyword weights found − Σ negative hits × 3. Alias matches in the
  first heading get +5.
- **Step 2, model check:** if the best score is below `playbooks.keyword_confident` (8), or the top two are within 3
  points, call a cheap classifier:
  - agent setting `doc_classifier` (Haiku or Sonnet), prompt `doc_classify/v1.md`
  - input: the first-page text (truncated to 3,000 characters), the page-1 notes (stamps, photos), and the list of
    playbook ids with their names and one-line descriptions
  - output contract: `DocClassOut{type_id, confidence (0–1), reason}`
- **Decision:**
  - **use the playbook** if `confidence ≥ playbooks.min_confidence` (0.7) or the keyword score is confident
  - **otherwise `generic`,** with a flag `document_type_uncertain` (minor) and the top two candidates shown on the job
    page
- **Recorded:** `Document.document_type` (the playbook id), `Document.document_type_confidence`, and an audit event
  `{"kind": "doc_type", type, confidence, method}`.

### 4.2 Changing the type
- **On the job page,** while the job waits at the glossary gate, the user can change the type. This re-applies the
  playbook before translation; no re-intake is needed.
- **After translation,** a change re-runs Translator → QA → Formatter for that document. Reuse the Phase 4 re-run
  mechanism.

### 4.3 Attachment playbooks (apostille and attestation pages)
- Some pages belong to a different "type" than the main document. The classic case is an apostille or attestation
  page at the end.
- **Detection runs per page** for attachment playbooks only (`attachment: true` in the YAML), using page keywords such
  as "apostille", "convention de La Haye", "MOFA", "attestation", "تصديق".
- **Matching pages** get `PageInfo.attachment_type`. Their blocks use the attachment playbook's labels, formulas,
  required elements and layout (`page_break_before: [apostille]` already exists in the house rules), while the rest of
  the document uses the main playbook.

---

## 5. Applying the playbook

### 5.1 Model and context changes
- `Document`: `document_type` (now a playbook id), `document_type_confidence: Optional[float]`,
  `playbook_version: Optional[int]`.
- `PageInfo`: `attachment_type: Optional[str]`.
- `Block` / `TableCell`: `playbook_field: Optional[str]` (the field id a label or value cell was matched to),
  `playbook_applied: Optional[Literal["label", "formula"]]`.
- `AgentContext`: `playbook: Optional[ResolvedPlaybook]` (the merged office override, resolved for the target
  language).

### 5.2 Field mapping (deterministic, `certiflow/playbooks/apply.py`)
After the glossary step and before translation (and after Phase 6 `tm_lookup` if present):
1. **Find field labels:** for every kv_table label cell, and for "Label: value" paragraphs, normalise the label and
   match it against each field's `source_labels` (exact after normalisation, or similarity ≥ 0.9). Set
   `playbook_field`.
2. **Matched label cells:**
   - set `translated_text` to the field's target label
   - set `playbook_applied="label"`
   - add `HistoryEntry(actor="playbook", reason=f"standard label {field} (playbook {id} v{version})")`
3. **Value cells:** values next to a matched label get the field's `value_rule` as a hint for the Translator
   (`keep_identifier` / `keep_date_as_written` are already enforced by QA).
4. **Precedence with the TM (Phase 6):** a playbook standard label **overrides** a TM match on a label cell; record a
   minor flag `tm_label_overridden` with the TM entry id. Formulas do not override TM matches; they guide the
   Translator.
5. **Glossary:** before the Glossary agent runs, the playbook's formulas and field labels are added to the proposed
   glossary as confirmed items with kind `term` and a note "from playbook". The confirmation screen shows them as
   preset.

### 5.3 Prompts
New prompt versions (copies of the active versions plus one placeholder, `{playbook_rules}`) for:
- **Intake:** `agent_notes.intake` + required elements ("make sure to report these as notes if present: …").
- **Translator:**
  - `agent_notes.translator[target]`
  - the standard labels (as a short list)
  - the formulas
  - the value rules, with the instruction "labels already filled in are approved; return them unchanged"
- **Proofreader:** `agent_notes.proofreader` + the standard labels and formulas.
- **QA:** `agent_notes.qa` + the required fields and elements.
- **Formatter:** `layout` as text ("field data as 4-column kv_table; title from the first heading; …"). The
  deterministic part is also applied in code (section 5.5).

**Rules for the placeholder:**
- `{playbook_rules}` is empty for `generic`, so generic documents produce exactly the current prompts.
- Keep the rendered text deterministic (sorted keys), so the cache prefix is stable per (type, target).

### 5.4 QA additions (`deterministic_qa`)

| Check | Severity |
|---|---|
| Required field missing: no block or cell matched to a required field | major (blocker if `required_strict: true` in the playbook) |
| Required element missing: fewer note blocks of a kind than `min` | major; Intake may have missed a seal or signature |
| Standard label changed: a cell with `playbook_applied="label"` whose final text differs from the standard | minor, unless changed by a reviewer, which Phase 7 then records |
| Consistency: `same_name_everywhere` (all cells of the field identical after normalisation); `date_not_after` (comparison of normalised dates) | major |
| Formula not used: the source contains a formula but the target lacks the standard rendering | minor (guidance) |

The QA agent also receives the playbook's `qa` notes. The existing fix loop sends blockers back to the Translator as
today.

### 5.5 Formatter (deterministic part, after the Formatter agent)
- `field_blocks: kv_table`: blocks with ≥ 2 matched field labels in "Label: value" paragraphs are merged into one
  kv_table (2 or 4 columns per `kv_columns`).
- `title.from: first_heading`: the first heading becomes level 1.
- `sections`: headings matching the patterns become level 2 (section bar).
- `stamps_at` and `page_break_before`: reuse the existing behaviour.

**Do not change block content here,** only types, levels and layout.

---

## 6. Data and storage
- **Playbooks:** YAML files in the repo (`playbooks/`), loaded and validated at start.
  - Office overrides in `playbooks/office/`. These may hold office-specific wording; commit them, since they are not
    client data.
  - A database copy for admin editing comes later; this phase gives a read-only admin view and a reload endpoint.
- **No new client data** is stored, apart from the detection result on the job (`jobs.document_type` already
  exists).

---

## 7. Settings (`config/agents.json` → `playbooks` block)

```json
"playbooks": {
  "enabled": false,
  "dir": "playbooks",
  "office_dir": "playbooks/office",
  "keyword_confident": 8,
  "min_confidence": 0.7,
  "label_similarity": 0.9,
  "prompt_versions": {"intake": "v2", "translator": "v3", "proofreader": "v3", "qa": "v2", "formatter": "v2"}
}
```

New agent `doc_classifier` (cheap model, low effort) in `agents`, with the prompt `doc_classify/v1.md`. Adjust the
prompt version numbers to whatever is active after Phases 6 and 7.

---

## 8. API and screens

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/playbooks` | user | list: id, names (EN/AR), description, target languages |
| GET | `/api/playbooks/{id}` | certified translator, admin | resolved playbook (with office override) |
| POST | `/api/playbooks/reload` | admin | reload and validate files; returns errors |
| POST | `/api/jobs` (change) | as today | `document_type` = a playbook id, `auto` or `generic` |
| GET | `/api/jobs/{id}` (change) | job access | per document: `document_type`, `confidence`, `method`, top candidates when uncertain |
| POST | `/api/jobs/{id}/documents/{doc}/document-type` | certified translator, admin | change the type (section 4.2) |

**Screens** (EN and AR strings; RTL-safe):
- **New job:** the "Document type" field becomes a select: *Detect automatically* (default), the playbook list
  (localised names) and *Other / generic*. A per-document override inside a batch, next to the language override.
- **Job page:**
  - per document: the type and confidence, with a "change" control at the glossary gate
  - a warning when uncertain, showing the top candidates
- **Review editor (Phase 4):**
  - a small "standard label" badge on cells filled by the playbook
  - required-field and required-element flags shown like other QA flags
- **Admin, Playbooks (read-only):**
  - list and detail (fields with labels per language, formulas, required elements, layout)
  - the validation status, and a reload button
- **Quality dashboard (Phase 7):** group by document type (already supported once `document_type` is a playbook id).

---

## 9. Authoring tool (`certiflow playbook draft`)
`certiflow playbook draft --type medical_report --examples <folder> --target ar` drafts a playbook from approved
examples:
1. **Input:** approved `.docx` files of that type (the golden-set layout works), optionally with their sources.
2. **Field labels:** `golden.import_docx()` extracts the label cells from kv_tables and their frequency.
3. **Model drafting:** one model call (strongest model, prompt `playbook_draft/v1.md`) proposes the YAML (fields with
   standard target labels, formulas, required elements, layout) from the label frequencies and a few anonymised
   excerpts.
4. **Output:** written to `playbooks/drafts/<id>.yaml` with a comment header "DRAFT, review before use". It is never
   loaded until moved to `playbooks/`.

The office's three approved samples (medical report, CCTV service report, email thread) are a good start for
`medical_report`, plus the generic correspondence behaviour.

---

## 10. Implementation order (one commit each; tests after each)

1. **Settings and flag**, the playbook Pydantic model and loader, with validation tests.
2. **The initial playbooks** (section 3.1) as YAML, starting with `generic`, `birth_certificate`, `emirates_id`,
   `passport`, `medical_report` and `attestation_page`; the rest follow in the same format. A validation test covers
   all files.
3. **Detection** (keywords, model fallback, attachment pages), with a test set: add `case.json`
   `{"document_type": ...}` to the golden cases, plus synthetic samples for the other types.
4. **Model and context fields;** store the detection on the document and the job.
5. **Field mapping and labels** (deterministic), with TM precedence and glossary presets.
6. **Prompt versions** with `{playbook_rules}`, empty for `generic`.
7. **QA additions.**
8. **Formatter deterministic part.**
9. **API and New-job / job-page changes;** changing the type.
10. **Review editor badges and flags;** admin read-only Playbooks screen.
11. **Authoring tool** `playbook draft`.
12. **Docs:** `docs/SPEC.md` (status row and a section), README, developer guide; update this file with final names.

---

## 11. Tests and acceptance criteria

**Unit tests**
- Every playbook file validates.
- A missing target label for a declared target language fails validation.
- **Detection:**
  - synthetic first pages for each initial type are classified correctly by keywords alone
  - an ambiguous page triggers the model check (mock), and a low-confidence result falls back to `generic` with the
    flag
- **Attachment:** an apostille page in a birth certificate is marked `attachment_type=attestation_page`.
- **Label matching:** "Date of Birth:", "DATE OF BIRTH", "تاريخ الميلاد" all map to `date_of_birth`; the target is set
  exactly.
- **TM precedence:** a playbook label overrides a TM label match and records the flag.

**Pipeline tests** (mock client)
- **Birth certificate:**
  - standard labels in the output
  - a missing required field produces a QA flag
  - a name differing between two cells produces a consistency flag
- **Generic document:** prompts and output are identical to today (compare the rendered system prompts and the
  released docx with the flag on vs off).
- **Changing the type** at the glossary gate re-applies labels without re-intake.
- **Flag off:** the existing suite passes unchanged.

**Golden checks** (office files)
- `golden run` is identical with the flag on and off. Golden cases are imported approved files, so the Builder output
  must not change.
- `golden score` with playbooks on is **not lower** for any case. For the medical report case, the standard labels in
  the pipeline output should match the approved labels better, measured as the share of label cells identical to the
  approved file.

**Acceptance criteria**
- The initial playbook types are detected correctly on the test set (≥ 90 % of synthetic and golden cases), with
  uncertain cases falling back to generic, never to a wrong playbook with high confidence.
- For documents with a playbook, every field label in the output is the office's standard label, unless a reviewer
  changed it.
- Missing required fields and elements are always flagged.
- No change for generic documents.

---

## 12. Out of scope
- An admin editor for playbooks (the files are edited in git in this phase; editing in the UI comes later, possibly
  together with Phase 7 proposals).
- Country-specific variants of every type. Use office overrides or add variants such as `birth_certificate_in`, later.
- Automatic creation of new playbook types without review.

## 13. Definition of done
- [ ] All steps of section 10 merged behind `playbooks.enabled`.
- [ ] The existing suite passes with the flag off; new tests pass; frontend build passes.
- [ ] Golden run identical with the flag on and off; golden score not lower.
- [ ] EN and AR strings for all new UI; RTL checked in the browser.
- [ ] Docs updated.
- [ ] **A final report:** deviations from this design, detection accuracy on the test set, the playbooks authored,
      how to add a new type, and what remains.
