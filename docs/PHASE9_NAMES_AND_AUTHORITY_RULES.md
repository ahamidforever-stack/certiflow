# Phase 9 handover: names and receiving-authority rules

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:**
1. Make every personal and company name in a certified translation match its authoritative spelling (passport,
   Emirates ID, trade licence) and stay identical across all documents of a person, family or company.
2. Apply the requirements of the **receiving authority** (court, ministry, embassy, university, …) as data.

This file is self-contained.

**Depends on**
- **Phases 1–5:** running.
- **Optional:** Phase 6 (termbase), Phase 7 (corrections by category `name`) and Phase 8 (playbooks; the `passport`
  and `emirates_id` playbooks supply fields). Build so all three are optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** This phase adds:
   - a `certiflow/names/` package (MRZ parser, name registry, resolution) and a `certiflow/authorities/` package
   - a migration
   - two pipeline additions (name resolution after the glossary, authority checks at QA and release)
   - API endpoints and screens
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   report every difference.
3. **Feature flags:** `names.enabled` and `authorities.enabled` (default `false`). With both off, outputs and all
   tests are unchanged.
4. **Authority rule content comes from the office.** Do **not** invent requirements of real authorities. Ship the
   format, the engine and a **template** authority file with placeholder values marked `TO_CONFIRM`. The office fills
   in and confirms each authority's rules. An authority file with any `TO_CONFIRM` value is not selectable.
5. **Personal data:** ID documents are highly confidential. Store them like source documents (encryption at rest,
   retention, access control). Never commit them; never log names, ID numbers or MRZ lines.
6. **Work on a branch** (`feature/names-authorities`), one commit per step of section 10, and open a PR at the end.

---

## 1. Goal

**Why it matters:** wrong or inconsistent name spellings are among the most expensive errors in certified work.
Authorities reject the document when the name differs from the passport, or when the father's name is spelled two
ways in two certificates of the same family.

**Names: target behaviour**
- **The client's ID documents are the authority.** When the client provides passport or Emirates ID copies, the Latin
  spelling comes from the **MRZ**, or from the printed bio data, and the Arabic spelling from the Arabic field of the
  Emirates ID or another document that prints it.
- **One name, one spelling** everywhere: across all blocks, documents and jobs of the same **case** (a person, a
  family, or a company).
- **Where there is no authoritative source,** the office's transliteration conventions apply, and the name is marked
  *unverified* for the reviewer to confirm.

**Authorities: target behaviour**
- On the new-job screen, the user may choose the **receiving authority**.
- The authority's rules (stamp type, declaration wording, name order, date and digit format, page marking, whether
  the source must be attached, …) are applied by the Builder and checked by QA.
- A rule that cannot be met blocks release with a clear message, for example "this authority requires the Certified
  stamp".

**Success metric**
- No released document has a name that differs from its verified spelling.
- With Phase 7, corrections of category `name` drop for jobs with ID references.

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Glossary | `steps.glossary()`, `GlossaryEntry` (kind `name`, `organisation`, `place`), `n_glossary`, `n_confirm_glossary` | where proposed names are created and confirmed; where the confirmed glossary is passed to the Translator |
| Intake | `steps.intake()`, `IntakePageOut`, `Block`, `Note` | how ID cards and passports are read today (kv_table, MRZ as a paragraph?) |
| Job creation | `Job.create(...)`, `POST /api/jobs`, `web/src/pages/NewJob.tsx` | form fields; how files are stored per document |
| Stamps | `assets.py` / asset library, `StampChoice` | stamp ids and kinds (`certified`, `office`) |
| Builder | `builder/docx_builder.py`, `builder/pdf_builder.py`, `house.py` (`HouseStyle`) | where to apply per-job overrides (declaration text, date and digit format, page marking) |
| Disclosures | `n_release` / package | where disclosures and declaration text are written |
| QA | `steps.deterministic_qa()` | where to add name and authority checks |
| Termbase (Phase 6) | `term_entries` | names confirmed for a client |
| Playbooks (Phase 8) | `playbooks/passport.yaml`, `emirates_id.yaml` | field ids for the name and ID-number fields |
| Text tools | `textdir.py`, `qa/scan.py` | token patterns for IDs and dates |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. Name sources and precedence

### 3.1 Reference ID documents
**Upload:** on the new-job screen, a new optional section **"Identity references"**, where the user uploads ID
documents that are **not to be translated**: passport bio pages, Emirates IDs, trade licences. They can also be
attached later, at the glossary gate.

**Reading the documents**
- **MRZ (passports, and ID cards with an MRZ):** parse deterministically (section 3.2) after OCR of the MRZ zone.
  Use Tesseract with an OCR-B / MRZ-trained model if available, or the vision model with a crop. Validate the check
  digits.
- **Printed bio fields:** the Intake vision call with a dedicated prompt `id_extract/v1.md`. The output contract
  `IdExtractOut`:

```python
class IdPerson(BaseModel):
    doc_kind: Literal["passport", "emirates_id", "national_id", "residence_permit", "trade_licence", "other"]
    names: dict[str, str]          # script/lang -> full name as printed, e.g. {"latin": "...", "ar": "..."}
    name_parts: Optional[dict[str, dict[str, str]]]   # optional: given / father / grandfather / family per script
    document_number: Optional[str]
    nationality: Optional[str]
    date_of_birth: Optional[str]   # as printed
    expiry: Optional[str]
    issuer: Optional[str]
    confidence: float
class IdExtractOut(BaseModel):
    persons: list[IdPerson]
```

**Cross-checks**
- When MRZ and printed Latin name both exist, they must agree, allowing for the MRZ's character limits (no spaces
  inside names, `<` fillers, truncation). If they disagree, flag it for a human. The printed name wins for display,
  since it keeps spaces and hyphens, but must be consistent with the MRZ.
- **Emirates ID:** read the English and the Arabic name. Check the ID number format `784-YYYY-NNNNNNN-C`. Validate
  the check digit **only** if the office confirms the algorithm (setting `names.eid_check_digit`, default `false`);
  otherwise check the format only.

### 3.2 MRZ parser (`certiflow/names/mrz.py`)
- **Formats:** ICAO 9303 TD3 (passports, 2 × 44), TD1 (ID cards, 3 × 30) and TD2 (2 × 36).
- **Parsing:** document type, issuing state, surname and given names (split at `<<`, `<` → space), document number,
  nationality, date of birth, sex, expiry, optional data.
- **Check digits:** weights 7-3-1 on the digit values (`0–9`, `A–Z` = 10–35, `<` = 0), modulo 10. Verify the
  document number, date of birth, expiry, optional data (TD3) and the composite check digit.
- **Common OCR confusion:** if a check fails, try the usual swaps (`0/O`, `1/I`, `5/S`, `8/B`, `2/Z`) in the failing
  field only. Accept a fix only if exactly one candidate passes, and record it as `corrected_by_check_digit`.
- **Output:** `MrzResult{fields, valid: bool, failed_checks: list[str]}`.
- **Tests:** use the ICAO specimen data from the public standard and synthetic lines. No real people.

### 3.3 Precedence for the spelling of a name in the target script

| Rank | Source | Status |
|---|---|---|
| 1 | A reference ID document of this case: the printed name in the target script, consistent with the MRZ | `verified` |
| 2 | The MRZ alone (target Latin) | `verified` |
| 3 | The source document itself prints the name in the target script (e.g. an Arabic certificate with the English name printed) | `source_printed` |
| 4 | The case registry or client termbase: a spelling confirmed by a person in an earlier job | `confirmed` |
| 5 | The office's transliteration conventions (section 3.4) | `convention`, flagged for confirmation |
| 6 | The model's transliteration | `unverified`, flagged for confirmation |

**Conflicts:** when sources of rank 1–3 disagree with each other (for example, the certificate prints "Mohamad" and
the passport says "Mohammed"):
- the higher rank wins
- a **major** flag shows both spellings to the reviewer

The office may instead choose, per authority, "keep as printed in the source" (authority rule `name_source`,
section 5).

### 3.4 Transliteration conventions (`certiflow/names/conventions/<src>-<tgt>.yaml`)
- **What it holds:** office-maintained tables per direction, such as `ar-en` and `en-ar`, mapping common name forms
  to the office's preferred spelling. Examples: Arabic → English forms of محمد, عبد الله, the article "ال" in family
  names; English → Arabic forms of common Western names.
- **Office content, not invented:** ship the format with a few clearly marked examples (`example: true`), which are
  ignored at runtime. The office fills in the real table.
- **Rules section:**
  - the treatment of the article (`al-` / `Al ` / `El-`)
  - `bin`/`bint`/`ibn`
  - compound names (`Abdul …` written as one word or two)
  - hyphenation and capitalisation
  - name order for the target (given → father → grandfather → family, or family first), which authority rules can
    override

### 3.5 Name parts and order
- **Name parts:** names are stored as a full name and, when known, as parts (given, father, grandfather, family).
  The Translator gets the full canonical name; the Builder never reorders names unless an authority rule says so.
- **Partial occurrences** (only the given name, or "Mr. Al Hashimi") are matched to the person through the registry
  (section 4.2). The canonical spelling of each part is used.

---

## 4. Cases and the name registry

### 4.1 Data model (Alembic migration)

| Table | Columns |
|---|---|
| `cases` | `id`; `client_id` FK null (Phase 6 clients, if present); `name` (e.g. "Al Hashimi family"); `kind` (person / family / company); `created_at`; `active` |
| `jobs` (alter) | `case_id` FK null |
| `case_persons` | `id`; `case_id`; `kind` (person / organisation); `role` (free text: applicant, father, spouse, company, …); `created_at` |
| `person_names` | `id`; `person_id`; `script` (`latin`, `arab`, `cyrl`, …) or `lang`; `full_name`; `parts` JSON null; `status` (verified / source_printed / confirmed / convention / unverified); `source_kind` (mrz / id_printed / source_doc / termbase / convention / model / manual); `source_ref` (reference doc id or job id); `confirmed_by` FK users null; `created_at`; `active` |
| `person_aliases` | `id`; `person_id`; `script`; `alias_norm` (normalised variant seen in sources, for matching); `seen_in_job` |
| `id_references` | `id`; `case_id`; `job_id` null; `file_ref` (confidential storage); `doc_kind`; `extracted` JSON (IdExtractOut person, MRZ result); `document_number_hash` (sha256, for matching without storing in plain text where `names.store_id_numbers=false`); `expiry`; `created_at` |

**Notes**
- A job may belong to a **case**, chosen on the new-job screen: an existing case, a new case, or none. Without a case,
  the registry lives only inside the job.
- Retention follows the document policy. Deleting a case deletes its persons, names and references.

### 4.2 Linking names to persons (`certiflow/names/link.py`)
- **When:** after the Glossary agent proposes `name` / `organisation` entries, and before the confirmation gate.
- **Candidates:** each proposed name is normalised (Phase 6 `normalize()` if present; otherwise NFKC, case-fold,
  Arabic normalisation, removal of honorifics such as Mr/Mrs/Dr/السيد/السيدة from a configurable list).
- **Matching** against the case's persons, in this order:
  1. exact alias
  2. same name parts in any order
  3. token-set similarity ≥ `names.match_min` (0.85)
  4. a cross-script match through the conventions table (`محمد` ↔ `Mohammed`)
- **Results:**
  - **Matched:** the glossary entry's target becomes the person's canonical name in the target script, with the
    status of that name.
  - **Ambiguous** (two persons above threshold): a major flag; the confirmation screen asks which person.
  - **Unmatched:** a new person is proposed (role from context if the Glossary agent provides it), with the spelling
    by precedence (section 3.3).
- **At confirmation:** the user sees per name its status badge (*Verified from passport*, *As printed*,
  *Confirmed earlier*, *Office convention*, *Unverified*) and can confirm, edit or link to another person. An edit
  becomes a `manual` name with status `confirmed`.
- **At release:**
  - confirmed names are written to `person_names` and `person_aliases` for the case
  - with Phase 6, they are also written as `term_entries` of kind `name` for the client

### 4.3 Applying the names
- **Translator:** the confirmed glossary already reaches it. Add a short rule to the next prompt version: "names
  marked `canonical` must be written exactly as given, including spacing, hyphens and capitalisation; for a partial
  name, use the matching part of the canonical name". The glossary entry carries `canonical: true` and the parts.
- **Deterministic enforcement after translation** (`certiflow/names/enforce.py`):
  1. For every block, find occurrences of known aliases in the **source** text.
  2. Expect the canonical target in the translation.
  3. If a near-variant appears instead (similarity ≥ 0.8 to the canonical form), replace it with the canonical form,
     record a `HistoryEntry(actor="names")` and add a minor flag `name_normalised`.
  4. If the name is missing, add a major flag `name_missing`.
  5. Never replace inside identifiers or quoted source-script text.

### 4.4 QA checks

| Check | Severity |
|---|---|
| A name in the output differs from its canonical spelling (after enforcement) | blocker |
| An unverified name in a job with `authority.requires_verified_names` | blocker until confirmed |
| MRZ check digits fail and were not corrected | major (on the reference, shown at the glossary gate) |
| An ID number in the translation differs from the reference document's number for the same person | blocker |
| A date of birth in the translation differs from the reference (after date normalisation) | major |
| The reference document is expired (expiry < job date) | minor (information for the reviewer) |
| The same person has two different spellings within the job (before enforcement) | major, shown with both |

---

## 5. Receiving-authority rules (`authorities/<id>.yaml`)

### 5.1 Format
One file per authority, validated by a Pydantic model (`certiflow/authorities/model.py`). The values below are
**placeholders**: every value marked `TO_CONFIRM` must be confirmed by the office before the authority can be
selected.

```yaml
id: example_authority
version: 1
names: {en: "Example authority (template)", ar: "جهة مثال (نموذج)"}
category: court            # court | ministry | embassy | education | health | immigration | bank | other
country: AE
status: draft              # draft | confirmed  (only confirmed files are selectable)
confirmed_by: null
confirmed_on: null

requirements:
  stamp_kind: TO_CONFIRM            # certified | office | any
  translator_details: TO_CONFIRM    # list: name, licence_number, signature
  declaration:                      # wording per target language; null = office default
    ar: TO_CONFIRM
    en: TO_CONFIRM
  attach_source: TO_CONFIRM         # true = stamped source pages after the translation (current default)
  seal_every_page: TO_CONFIRM       # true = current default
  page_marking: TO_CONFIRM          # none | "page x of y" | "page x"
  date_format: TO_CONFIRM           # as_source | dd/mm/yyyy | yyyy-mm-dd | long
  digits: TO_CONFIRM                # western | eastern_arabic | as_source
  name_order: TO_CONFIRM            # as_source | given_first | family_first
  name_source: TO_CONFIRM           # id_document | as_printed  (section 3.3 conflicts)
  requires_verified_names: TO_CONFIRM
  requires_reference_id: TO_CONFIRM # an ID reference must be attached for each named person
  output_formats: TO_CONFIRM        # list: pdf, docx
  paper: TO_CONFIRM                 # A4 | letter
  digital_signature_accepted: TO_CONFIRM
  notes_for_reviewer: TO_CONFIRM    # free text shown on the job page

agent_notes:                        # optional short guidance per agent and target language
  translator: {ar: null, en: null}
  qa: null
```

**Validation rules**
- Known enum values only.
- `status: confirmed` requires `confirmed_by` and `confirmed_on`, and no `TO_CONFIRM` anywhere.
- An authority file is loaded only from `authorities/`. A `authorities/office/` override folder works as for
  playbooks.

**Initial content:**
- `authorities/_template.yaml` (as above).
- An **office default**, `authorities/office_default.yaml`, that encodes the **current behaviour exactly**: attach
  source, seal every page, the current declaration, dates and digits as in the source, name order as in the source.
  It is `confirmed`, is used when no authority is chosen, and must produce byte-identical outputs to today.

### 5.2 Applying the rules (`certiflow/authorities/apply.py`)
The rules resolve into a `JobRequirements` object stored in `job.json` at creation. Changing the authority later
re-resolves the rules and re-runs only what is affected.

| Rule | Where applied |
|---|---|
| `stamp_kind` | **New job:** stamps of the wrong kind are disabled, with an explanation. **At release:** verified again (blocker) |
| `translator_details`, `declaration` | Builder: the declaration block text (per target language) and the translator line. The office default text is unchanged when null |
| `attach_source`, `seal_every_page`, `paper`, `output_formats` | Builder and package; already parameters of the current builder, so pass them from `JobRequirements` instead of the defaults |
| `page_marking` | Builder: footer field (Word `PAGE` / `NUMPAGES` fields) and PDF. It must not move the footer graphics (keep the measured positions; add a text box in the free footer area defined in `HouseStyle`) |
| `date_format`, `digits` | Translator rule in the prompt + a deterministic post-pass (`certiflow/authorities/format.py`) that reformats dates and converts digits in the **translation only**. Identifiers are never converted (reuse the identifier patterns); QA figure checks compare normalised values |
| `name_order` | Names: the Builder does not reorder text. The rule reaches the Translator through the canonical glossary (parts in the required order) |
| `name_source`, `requires_verified_names`, `requires_reference_id` | Names resolution and QA (sections 3.3 and 4.4); the glossary gate warns when references are missing |
| `notes_for_reviewer` | Job page and review editor |

**The golden rule:** with `office_default`, outputs are byte-identical to today. Test this with `golden run`.

---

## 6. Pipeline integration
```
create job (case, authority → JobRequirements; ID references stored)
→ intake_all (+ id_extract of references, MRZ parse)
→ glossary → [names.link] → confirm_glossary (name badges, person linking)
→ per document: translate → [names.enforce] → [authorities.format] → proofread → qa (+ names and authority checks) → fix loop → format
→ review → release (authority checks at build; names → registry; Phase 6 termbase)
```

**Rules for the new steps**
- Each is resumable through stage files, like the others: `docs/<doc>.names.json` after enforcement, and
  `refs/<ref>.id.json` for reference extraction.
- The new steps run only when their flag is on.

---

## 7. Settings (`config/agents.json`)

```json
"names": {
  "enabled": false,
  "match_min": 0.85,
  "enforce_min": 0.8,
  "honorifics": {"en": ["mr", "mrs", "ms", "miss", "dr", "eng"], "ar": ["السيد", "السيدة", "الدكتور", "المهندس"]},
  "eid_check_digit": false,
  "store_id_numbers": false
},
"authorities": {
  "enabled": false,
  "dir": "authorities",
  "office_dir": "authorities/office",
  "default": "office_default"
}
```

**New agent `id_extract`:** a vision model; use the same model as Intake, prompt `id_extract/v1.md`.

---

## 8. API and screens

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET/POST/PATCH | `/api/cases` | certified translator, admin | list (by client, search), create, rename, deactivate |
| GET | `/api/cases/{id}` | case access | persons with names, statuses, sources; jobs |
| PATCH | `/api/cases/{id}/persons/{pid}` | certified translator, admin | edit names (creates a `manual` confirmed name; the old one is deactivated), merge two persons |
| POST | `/api/jobs` (change) | as today | `case_id` or `new_case_name`; `authority_id`; `id_references[]` files |
| POST | `/api/jobs/{id}/id-references` | job access | add references at the glossary gate |
| GET | `/api/jobs/{id}/names` | job access | the name table for the gate: proposed name, person, canonical spelling, status, sources, conflicts |
| POST | `/api/jobs/{id}/names/{entry}` | certified translator, admin | confirm / edit / link to a person |
| GET | `/api/authorities` | user | confirmed authorities (id, names, category) |
| GET | `/api/authorities/{id}` | user | the resolved requirements (for the new-job explanation) |
| POST | `/api/authorities/reload` | admin | reload and validate the files |

**Screens** (EN and AR strings; RTL-safe; `dir="auto"` on every name)
- **New job:**
  - **Case**: none / existing / new
  - **Receiving authority**: optional, with a short summary of its requirements after selection; disallowed stamps
    are greyed out with the reason
  - **Identity references**: upload passports or IDs; not translated
- **Glossary gate:** the names table, showing per name:
  - the status badge and the source (thumbnail crop of the passport field or MRZ, on hover)
  - conflicts highlighted, with a choice
  - the person it belongs to (with a "link to another person" action)
- **Review editor:** names are underlined; hover shows the canonical spelling and its source. Name flags appear like
  other QA flags.
- **Case page:** the persons, with names per script, statuses, sources and history, plus the jobs of the case.
- **Admin, Authorities (read-only):** list and detail, validation status, `draft`/`confirmed`, and a reload button.

---

## 9. Security and privacy
- **ID references:** stored in confidential storage like source documents. Only users with access to the job or case
  can view them, and they are never included in packages unless the user adds them as documents to translate.
- **Document numbers:** with `names.store_id_numbers=false`, the registry keeps only a hash of document numbers (for
  matching) and the expiry date. The extracted JSON with numbers is kept with the job's files and deleted with them.
- **Logging:** no names, numbers or MRZ text in logs or SSE events; the audit log uses person ids and counts.
- **Case-level access:** only users allowed for the client (Phase 5 groups, if present).

---

## 10. Implementation order (one commit each; tests after each)

1. **Settings and flags,** the authority model and loader, `_template.yaml` and `office_default.yaml`, with
   validation tests.
2. **MRZ parser** with check digits and OCR-swap correction, with unit tests (ICAO specimens and synthetic lines).
3. **Migration and models:** cases, persons, names, aliases, references; `case_id` on jobs.
4. **`id_extract` prompt and contract;** reference upload and extraction stage; cross-checks with the MRZ.
5. **Name linking and precedence** (section 4.2 / 3.3), with conventions tables loaded (format and examples only).
6. **Glossary gate changes:** API and screen with badges, conflicts and person linking.
7. **Enforcement and QA name checks;** new prompt version with the canonical-name rule.
8. **Release write-back** to the registry and, with Phase 6, the termbase.
9. **JobRequirements:** authority selection on the new job, stamp restriction, the Builder parameters
   (declaration, page marking, paper, attach source, seal every page).
10. **Date and digit formatting post-pass,** with QA normalisation.
11. **Case page,** the admin Authorities screen, and the review editor name underlines.
12. **Docs:** `docs/SPEC.md` (status row and a section), README, developer guide; update this file with final names.

---

## 11. Tests and acceptance criteria

**Unit tests**
- **MRZ:**
  - TD3, TD1 and TD2 specimens parse with valid checks
  - a single `O`/`0` error in the document number is corrected by the check digit
  - two errors → `valid=false`, with no guessing
- **Precedence:**
  - passport beats source-printed beats confirmed beats convention beats model
  - conflicts between ranks 1–3 create a major flag
  - `name_source: as_printed` reverses ranks 1–2 vs 3
- **Linking:**
  - "Mr. Ahmed Al Hashimi", "AHMED ALHASHIMI" and "أحمد الهاشمي" link to the same person (using a test conventions
    table)
  - two similar persons → ambiguous flag
- **Enforcement:**
  - a near-variant is replaced; an identifier containing letters is never touched
  - a missing name gives a major flag
- **Authority validation:** a `TO_CONFIRM` value makes the file non-selectable, and a `confirmed` file without
  `confirmed_by` fails validation.
- **Formatting:**
  - dates reformatted per `date_format`
  - digits converted in prose but not inside identifiers
  - QA figure checks still pass

**Pipeline tests** (mock client)
1. **Passport reference:** a job with a passport and a birth certificate where the model transliterates the name
   differently. The output uses the passport spelling; the status is `verified`; QA passes.
2. **Two jobs of the same case:** the second job pre-fills the names as `confirmed` and uses identical spellings.
3. **Authority with `stamp_kind: certified`:** the Office stamp is rejected at job creation, and again at release if
   forced through the API.
4. **Authority with `page_marking: "page x of y"`:** the PDF shows the marking on every translation page; footer
   graphics stay at the measured positions (reuse the existing footer-position test).
5. **`office_default`:** `golden run` is byte-identical to today; with both flags on and no case or authority, all
   existing tests pass.
6. **Flags off:** the existing suite passes unchanged.

**Acceptance criteria**
- With ID references provided, every occurrence of each referenced person's name in the output matches the reference
  spelling exactly, or the job cannot be released without a recorded override.
- Within a case, names are identical across all jobs.
- Authority requirements that the system can check (stamp kind, page marking, verified names, required references)
  are enforced. Those it cannot check are shown to the reviewer as a checklist on the job page.
- No names, numbers or MRZ lines in application logs.

---

## 12. Out of scope
- Real authority requirements: content is supplied and confirmed by the office.
- Automatic online verification of passports or IDs with any government service.
- Face matching or any biometric processing of ID photos. Photos are described as notes, as today.
- Full transliteration standards for every script pair. Only the conventions the office maintains are applied,
  otherwise the model's, flagged.

## 13. Definition of done
- [ ] All steps of section 10 merged behind the two flags.
- [ ] The existing suite passes with the flags off; new tests pass; frontend build passes.
- [ ] `golden run` byte-identical with `office_default`.
- [ ] EN and AR strings for all new UI; RTL checked in the browser.
- [ ] Docs updated; `_template.yaml` documented for the office to fill in.
- [ ] **A final report:** deviations from this design, which authority files the office needs to provide, the
      conventions tables to fill in, and what remains.
