# Phase 10 handover: scan quality gate and high-stakes mode

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:**
1. **Scan quality gate:** measure the quality of every source page, improve poor scans **for reading only**, and stop
   or warn before translation when a page is too poor to certify.
2. **Double reading** of every number and identifier.
3. **High-stakes mode:** an optional, per-job set of extra checks for documents where a mistake is most expensive.
   It includes an independent back-translation compared for meaning, an optional second independent translation, and
   a second reviewer before release.

This file is self-contained.

**Depends on**
- **Phases 1–5:** running.
- **Optional:** Phase 7 (quality metrics: measure the effect), Phase 8 (playbooks: default high-stakes per document
  type) and Phase 9 (authorities: default high-stakes per authority). Build so all three are optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** This phase adds:
   - a `certiflow/scan/` package (quality metrics, enhancement, double reading)
   - a `certiflow/highstakes/` package
   - a pipeline gate and steps, settings, API endpoints and screens
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   report every difference.
3. **Feature flags:** `scan.enabled` and `high_stakes.enabled` (default `false`). With both off, outputs and all
   tests are unchanged.
4. **The original stays the original.** Enhanced images are used **only** for reading (OCR and vision). The source
   pages appended to the certified PDF must remain the **original files as received**. Test this byte for byte, or
   pixel for pixel where pages are rasterised today.
5. **Costs:** high-stakes checks cost extra model calls. Show an estimate before the job starts, and record the actual
   cost per check in the audit log.
6. **Work on a branch** (`feature/scan-gate-high-stakes`), one commit per step of section 10, and open a PR at the
   end.

---

## 1. Goal

- **Fewer misreadings.** Most errors on poor scans are misread digits, missed stamps and cut-off text. The system
  should catch a page that cannot be read reliably **before** paying for translation, and tell the user what is
  wrong: blurred, too dark, cut off, rotated, too small.
- **Every figure read twice.** Numbers, dates and identifiers are read by two independent methods; any disagreement
  goes to a person with the image crop.
- **A safety net where it matters most.** For court papers, contracts, powers of attorney and similar documents, an
  independent check of meaning before the certified translator signs.

**Success metrics** (with Phase 7)
- Fewer `figure` and `omission` corrections on poor scans.
- Back-translation flags that reviewers accept as real issues: a precision of at least 50 %, tuned with the threshold.

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Image handling | `certiflow/imageprep.py` | current preprocessing (rotation? resizing for the vision call?), how page images are produced from PDFs (pdftoppm / pypdfium2) |
| OCR | `certiflow/ocr.py` | Tesseract call, language packs, word confidences available (`image_to_data`) |
| Intake | `steps.intake()`, `_intake_page()`, the intake zoom step | how the vision model gets the page, how `unreadable` blocks and zoom re-reads work |
| Source pages in the PDF | `builder/pdf_builder.py` (band / overlay modes) | which file the appended source pages are made from; it must stay the original |
| Pipeline gates | `pipeline/job.py` (LangGraph interrupts: glossary gate, review gate) | how to add a new interrupt "scan check" |
| QA | `steps.deterministic_qa()`, `qa.scan` figure / identifier extraction | reuse for double reading |
| Review gate | `n_review`, approve endpoint | where to require a second approver |
| Users and roles | `certiflow/web/db.py`, Phase 5 roles | roles that may act as the second reviewer |
| Cost tracking | audit log, Phase 5 cost dashboard | how cost per agent call is recorded |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. Scan quality gate

### 3.1 Page metrics (`certiflow/scan/metrics.py`)
Computed per page on the image used for reading, before enhancement, with OpenCV (`opencv-python-headless`) and
NumPy. Add the dependency to the package and the Docker image.

| Metric | How | Typical use |
|---|---|---|
| `effective_dpi` | pixel size ÷ physical page size (from the PDF page box; for photos, estimated from the text height: median character height in px ÷ a nominal 2.5 mm) | too small → poor |
| `blur` | variance of the Laplacian on the text regions (grey, normalised to 1,500 px wide) | blurred → poor |
| `contrast` | difference of the 5th and 95th percentile of grey in text regions | faded or too dark |
| `skew_deg` | dominant text line angle (Hough / minAreaRect on text blobs) | rotated pages are fixed by enhancement |
| `rotation` | Tesseract OSD (0/90/180/270) | upside-down or sideways pages |
| `cut_off` | text or ink touching the page border on any side (share of border pixels in text components) | content may be missing |
| `glare` | share of saturated near-white blobs inside the text area | photos of glossy documents |
| `ocr_conf` | mean Tesseract word confidence (words ≥ 3 characters) | low → poor |
| `text_coverage` | share of the page covered by text components | empty or image-only pages |
| `vision_unreadable_share` | share of blocks Intake marks `unreadable` (after Intake) | the final verdict |

**Text regions** are found with a simple MSER, or with the Tesseract layout boxes, so blank margins don't skew the
metrics.

### 3.2 Grades
`certiflow/scan/grade.py` turns the metrics into a grade per page, with **reasons**:

| Grade | Meaning |
|---|---|
| `good` | no issue |
| `fair` | a minor issue; enhancement is expected to fix it (skew, slight blur, mild contrast) |
| `poor` | reading may be wrong in places: a warning, with the affected regions |
| `unusable` | cannot be certified reliably: the user must decide (section 3.4) |

**Thresholds** live in settings (section 8), with initial values to calibrate on the office's real scans (step 3 of
section 10):
- `effective_dpi` < 150 → `poor`; < 100 → `unusable`
- `blur` < 60 → `poor`; < 25 → `unusable`
- `ocr_conf` < 70 → `poor`; < 45 → `unusable`
- `cut_off` on any side with text → `poor` (reason "text may be cut off at the {side} edge")
- `glare` > 5 % of the text area → `poor`
- after Intake, `vision_unreadable_share` > 10 % → `poor`; > 30 % → `unusable`

**Combining:** the page grade is the worst of the metric grades. Reasons are stored as i18n keys plus values, shown
to the user in EN and AR.

**Calibration:** `certiflow scan calibrate <folder>` prints the metrics for a folder of example scans and the grades
under the current thresholds. Use it with scans the office has labelled good, fair or poor, and adjust the thresholds
until the grades agree.

### 3.3 Enhancement for reading (`certiflow/scan/enhance.py`)
**Applied to a copy** of the page image for OCR and the vision call, in this order and only where a metric calls for
it:
1. **Rotation fix** (OSD) and **deskew** (|skew| > 0.5°).
2. **Crop** of dark scanner borders; the page area is kept.
3. **Contrast:** CLAHE on the luminance channel.
4. **Denoise:** light non-local means, only when the noise estimate is high.
5. **Glare reduction:** inpainting of small saturated blobs on photos.
6. **For OCR only:** adaptive binarisation (Sauvola), and upscaling to about 300 effective DPI when lower.

**What gets stored:**
- The enhanced images go to `jobs/<id>/pages/enhanced/`, with the steps applied and their parameters recorded in
  `pages/<doc>-<page>.scan.json`.
- The **original files are never modified.** The PDF builder keeps using the originals for the appended source pages
  (verify in `pdf_builder.py`).
- The vision call receives the enhanced colour image (not the binarised one), since stamps and seals need colour.

**Re-grading:** after enhancement, recompute `blur`, `contrast`, `ocr_conf` and `skew_deg`. The grade shown is the
grade after enhancement, with "improved from poor" when that applies.

### 3.4 The gate (new LangGraph interrupt `scan_check`)
- **Where:** after Intake (so `vision_unreadable_share` is known), before the glossary step.
- **When it stops:** only if at least one page is `unusable`, or `poor` with `scan.stop_on_poor=true` (default
  `false`; poor pages then only warn).

**What the user sees and can do**
- A page grid with the grades and reasons, and a zoomable view with problem regions outlined.
- **Per page, the user chooses:**
  1. **Replace page:** upload a better scan or photo of that page. The page is re-read, and the document's Intake is
     redone for that page only.
  2. **Continue anyway:** with a required reason. The page and the reason are recorded in the audit log and in the
     disclosures.
  3. **Mark as partly illegible:** affected blocks are kept as `unreadable` with the office's standard wording, for
     example "[illegible]" in the target language, from the language profile. A disclosure line is added: "Parts of
     page N of the source are illegible and are marked as such."
- **Continuing:** the job goes on when every unusable page has a decision. Jobs created through the API with
  `scan_policy=continue` skip the gate but still record the grades and warnings.

**Before upload (optional):** a quick metric check on the new-job screen, per file, as soon as files are added
(`POST /api/scan/precheck`). It warns early: "page 3 looks blurred, please rescan if possible". This is the cheapest
point to fix it.

---

## 4. Double reading of figures (`certiflow/scan/double_read.py`)

**Purpose:** every number, date and identifier in the source is read by **two independent methods**. Disagreements
go to a person.

**Steps**
1. **Reading A:** the Intake vision reading, i.e. the figures in the blocks (extracted with the `qa.scan` figure and
   identifier patterns).
2. **Reading B:** Tesseract on the enhanced, binarised page, restricted to the bounding boxes Intake reports for those
   blocks. Use the boxes if Intake returns them; otherwise do a full-page OCR and align by text similarity.
   Digit-optimised OCR settings: a whitelist of digits and separators for number-only cells.
3. **Matching:** align figures by order within each block (and by bbox when present).
   - **Agree:** nothing.
   - **Disagree, or B missing:**
     - crop the region from the **original** page
     - ask the vision model to read **just that crop** (the existing intake zoom mechanism; prompt `zoom_figure/v1.md`
       with the expected kind)
     - **2 of 3 agree:** take that value; if it differs from the block, change the block, record a
       `HistoryEntry(actor="double_read")` and add a minor flag `figure_corrected_by_double_read`
     - **no majority:** add a **major** flag `figure_uncertain`, with the three readings and the crop, so the reviewer
       decides
4. **Scope:** by default on all pages (`scan.double_read: "all"`). Can be limited to `poor_pages` to save cost; the
   crop calls are small, but can be many on number-heavy pages. Cap the calls per page with
   `scan.max_zoom_calls_per_page` (40); above the cap, the remaining disagreements become `figure_uncertain` flags
   without zoom.

**Performance:** Tesseract runs locally; the cost is the zoom calls only. Record them as agent `zoom_figure` in the
audit log.

---

## 5. High-stakes mode

### 5.1 How it is switched on
- **Per job:** a toggle on the new-job screen, **"High-stakes checks"**, with the cost estimate.
- **Defaults** that switch it on, but the user can still switch it off (reason recorded):
  - a playbook with `high_stakes: true` (Phase 8), for example `court_judgment`, `power_of_attorney`,
    `company_documents`
  - an authority with `high_stakes: true` (Phase 9)
  - a document longer than `high_stakes.auto_pages` (off by default)
- **Levels** (setting `high_stakes.level` or per job):

| Level | Checks |
|---|---|
| `standard` (default when on) | back-translation check (5.2) + double reading on all pages (section 4) + second reviewer (5.4) |
| `maximum` | standard + a second independent translation and adjudication (5.3) |

### 5.2 Back-translation check (`certiflow/highstakes/back_translate.py`)
**Purpose:** find meaning differences a fluent translation can hide: a negation lost, a condition or obligation
changed, a party swapped, an amount attached to the wrong item.

**Step 1, back-translation:**
- **When:** after QA passes and before the Formatter. Agent `back_translator`, prompt `back_translate/v1.md`.
- **Input:** the **target text only**, per unit (reuse `units()`), and the language pair reversed. The agent **does
  not see the source**: independence is the point.
- **Instructions:** translate literally, preserving structure, negations, modality (shall / may / must), numbers and
  names exactly. Do not improve.
- **Output contract:** `BackTranslationOut{blocks: [{id, text}]}`. Tables are handled per cell.

**Step 2, comparison:**
- **Agent:** `meaning_checker`, prompt `meaning_check/v1.md`, a different model or settings from the Translator. The
  strongest model is recommended.
- **Input per block:** the source, the back-translation, and the forward translation for context.
- **Instructions:** ignore wording and style differences. Report only differences in **meaning**, in these categories:
  - `negation`, `modality` (obligation, permission), `condition`, `party_or_role`, `quantity_or_amount`
  - `date_or_period`, `scope` (all / some / only), `omission`, `addition`, `legal_effect`, `other`
- **Output:**

```python
class MeaningIssue(BaseModel):
    block_id: str
    cell: Optional[list[int]]     # [row, col] for table cells
    category: Literal["negation", "modality", "condition", "party_or_role", "quantity_or_amount",
                      "date_or_period", "scope", "omission", "addition", "legal_effect", "other"]
    severity: Literal["critical", "major", "minor"]
    source_span: str
    back_span: str
    explanation: str              # one or two sentences, in the UI language of the reviewer (EN by default)
    confidence: float
class MeaningCheckOut(BaseModel):
    issues: list[MeaningIssue]
```

**Handling the issues**
- Issues with `confidence ≥ high_stakes.min_confidence` (0.6) become flags: `critical` → blocker, `major` → major,
  `minor` → minor.
- **Blockers** go through the normal fix loop: back to the Translator with the explanation. The back-translation and
  check are then **re-run for the changed blocks only**.
- **At most one extra loop for high-stakes issues** (setting `high_stakes.max_loops`, 1). What remains is shown to the
  reviewer.

**Known limits** (write them on the screen too):
- back-translation can miss errors that survive a round trip
- it can also flag false positives
- it supports the certified translator's review; it does not replace it

### 5.3 Second independent translation (`maximum` level, `certiflow/highstakes/dual.py`)
1. **Translation B:** a second Translator run with different settings, made in parallel with the normal translation:
   - a different model if one is configured (`high_stakes.second_translator_model`), otherwise the same model with a
     different prompt variant (`translator_independent/v1.md`, which asks for a strictly faithful, literal-leaning
     style)
   - it sees the source and the confirmed glossary, but not translation A
2. **Adjudication:** the `adjudicator` agent (prompt `adjudicate/v1.md`, strongest model) compares A and B per block:
   - **Equivalent** (meaning the same): keep A, which is the office's normal style and memory-consistent.
   - **Different:** decide which is correct against the source, or merge. Output
     `{block_id, verdict: "A" | "B" | "merged", text, reason}`.
3. **Decisions:** B or merged texts replace A with a `HistoryEntry(actor="adjudicator")` and a minor flag
   `adjudicated` (major if the meaning changed), so the reviewer sees each one.
4. **Then** the normal QA and back-translation check run on the result.

**Cost:** roughly one extra translation plus the adjudication, so a document costs about 2–2.5× the normal
translation step. Show this in the estimate.

### 5.4 Second reviewer (four eyes)
- **For high-stakes jobs,** release needs **two approvals by two different users** with the release permission
  (certified translator or admin).
  1. The first approval moves the job to `awaiting_second_review`.
  2. The second reviewer sees all flags, the decisions of the first reviewer, and the edits made since, highlighted.
- **Edits by the second reviewer** are allowed. If they change content, the first reviewer is notified, but a third
  approval is not required (setting `high_stakes.reapprove_on_edit`, default `false`).
- **The audit log** records both approvers. The release disclosures can name both
  (`high_stakes.disclose_reviewers`, default `false`).

### 5.5 Cost estimate (`certiflow/highstakes/estimate.py`)
- **Formula:** an estimate before starting, from the page count and the averages of past jobs in the audit log (cost
  per page per agent, per language pair). With no history, use the configured defaults.
- **Shown as:** "Normal checks ≈ $X · High-stakes standard ≈ +$Y · Maximum ≈ +$Z", on the new-job screen and the job
  page. The actual cost is shown after release.

---

## 6. Pipeline integration
```
create job (scan precheck results, high_stakes level)
→ [scan.metrics + enhance] per page → intake (on enhanced copies) → [scan.grade incl. unreadable share]
→ [scan_check gate: only if unusable/poor-stop] → [double_read]
→ glossary → confirm_glossary
→ per document: translate (+ translation B when maximum → adjudicate) → proofread → qa → fix loop
               → [back_translate → meaning_check → fix loop (max 1)] → format
→ review (first approval) → [second review when high-stakes] → release
```

**Rules for the new steps**
- Each new step is resumable through stage files:
  - `pages/<doc>-<page>.scan.json`
  - `docs/<doc>.double_read.json`
  - `docs/<doc>.back.json`
  - `docs/<doc>.meaning.json`
  - `docs/<doc>.dual.json`
- The new interrupts follow the pattern of the existing glossary and review gates.
- **The job status gains** `scan_check` and `awaiting_second_review`. Add them to the status enum, the SSE events and
  the i18n `sd_*` keys.

---

## 7. Data and storage
- **No new tables are required.** Grades, decisions and high-stakes results live in the job's stage files and the
  audit log.
- **Jobs table additions** (migration):
  - `high_stakes_level` (null / standard / maximum)
  - `scan_worst_grade`
  - `second_approver_id`
  - `second_approved_at`

  These are for filtering and the dashboards.
- **Storage:** enhanced images and crops are job files and are deleted with the job.

---

## 8. Settings (`config/agents.json`)

```json
"scan": {
  "enabled": false,
  "stop_on_poor": false,
  "double_read": "all",
  "max_zoom_calls_per_page": 40,
  "thresholds": {
    "dpi_poor": 150, "dpi_unusable": 100,
    "blur_poor": 60, "blur_unusable": 25,
    "ocr_conf_poor": 70, "ocr_conf_unusable": 45,
    "glare_poor": 0.05,
    "unreadable_poor": 0.10, "unreadable_unusable": 0.30
  }
},
"high_stakes": {
  "enabled": false,
  "level": "standard",
  "min_confidence": 0.6,
  "max_loops": 1,
  "second_translator_model": null,
  "reapprove_on_edit": false,
  "disclose_reviewers": false,
  "auto_pages": null,
  "default_cost_per_page": {"back_translator": null, "meaning_checker": null, "translator_b": null, "adjudicator": null}
}
```

**New agents in `agents`**

| Agent | Model | Prompt |
|---|---|---|
| `zoom_figure` | vision, cheap | `zoom_figure/v1.md` |
| `back_translator` | strong | `back_translate/v1.md` |
| `meaning_checker` | strongest | `meaning_check/v1.md` |
| `translator_b` | as configured | `translator_independent/v1.md` |
| `adjudicator` | strongest | `adjudicate/v1.md` |

---

## 9. API and screens

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST | `/api/scan/precheck` | user | multipart files → per page metrics, grade, reasons (no model calls, nothing stored) |
| POST | `/api/jobs` (change) | as today | `high_stakes_level` (null / standard / maximum), `scan_policy` (gate / continue) |
| GET | `/api/jobs/{id}/estimate` | job access | cost estimate per level |
| GET | `/api/jobs/{id}/scan` | job access | per page grades, reasons, enhancement steps, decisions |
| GET | `/api/jobs/{id}/pages/{doc}/{page}/image?variant=original\|enhanced` | job access | page images for the gate |
| POST | `/api/jobs/{id}/pages/{doc}/{page}/replace` | job access | upload a replacement page |
| POST | `/api/jobs/{id}/pages/{doc}/{page}/decision` | job access | `continue` (reason) / `illegible` |
| POST | `/api/jobs/{id}/scan/continue` | job access | resume the job once every unusable page has a decision |
| GET | `/api/jobs/{id}/documents/{doc}/meaning` | job access | back-translations and meaning issues for the review editor |
| POST | `/api/jobs/{id}/approve` (change) | as today | first or second approval; rejects a second approval by the same user |

**Screens** (EN and AR strings; RTL-safe)
- **New job:**
  - per-file scan warnings from the precheck, with a "replace file" option
  - the **High-stakes checks** toggle and level, with the estimate; on by default when a playbook or authority says
    so, and switching it off needs a reason
- **Scan check gate:**
  - a page grid with grade colours and reasons
  - an original vs enhanced view, with problem regions outlined
  - the per-page actions (replace, continue with a reason, mark illegible)
- **Review editor:**
  - `figure_uncertain` flags show the three readings and the crop, with one click to choose a reading or type the
    value
  - meaning issues show the source span, the back-translation span and the explanation, with actions "fixed",
    "not an issue" (with a reason) and "re-translate block"
  - adjudicated blocks show A vs B and the decision
  - a toggle to show the back-translation under each block
- **Job page:**
  - the scan summary (worst grade, decisions)
  - the high-stakes summary (issues found and resolved, cost)
  - the second-review status
- **Phase 7 dashboard** (if present): metrics grouped by scan grade and by high-stakes level.

---

## 10. Implementation order (one commit each; tests after each)

1. **Settings and flags;** add `opencv-python-headless` to the dependencies and the Docker image.
2. **Page metrics** (section 3.1), with synthetic test images: a sharp text page, then blurred, rotated, low-contrast,
   cut-off and low-resolution versions.
3. **Grades and calibration CLI.** Calibrate on office scans labelled by the office; record the chosen thresholds.
4. **Enhancement for reading;** wire Intake to the enhanced copies. Test that the PDF's appended source pages are
   unchanged.
5. **The `scan_check` gate:** interrupt, API, decisions, page replacement (re-intake of one page), illegible
   disclosure, and the precheck endpoint and new-job warnings.
6. **Double reading,** with the `zoom_figure` prompt and the 2-of-3 vote. Tests with the mock client and synthetic
   digit images.
7. **High-stakes settings,** the job field, the estimate endpoint and the toggle.
8. **Back-translation and meaning check,** with the fix loop limited to one extra round.
9. **Second independent translation and adjudication** (`maximum`).
10. **Second reviewer:** status, approvals, UI and audit.
11. **Review editor views** for uncertain figures, meaning issues and adjudications; the job page summaries.
12. **Docs:** `docs/SPEC.md` (status row and a section), README, developer guide; update this file with final names.

---

## 11. Tests and acceptance criteria

**Unit tests**
- **Metrics and grades:**
  - the synthetic sharp page → `good`
  - Gaussian blur σ=3 → `poor` or worse
  - 4° rotation → `skew_deg` ≈ 4 and, after enhancement, |skew| < 0.5
  - upside-down → OSD 180 fixed
  - text cut at the right edge → `cut_off` reason "right"
  - 72 DPI → `unusable`
- **Enhancement:** never writes to the original file; parameters are recorded.
- **Double reading:**
  - agree → no flag
  - A ≠ B and the zoom equals B → the block is corrected, with a minor flag
  - all three differ → a `figure_uncertain` major flag with the three readings
  - the per-page cap is respected
- **Meaning-check handling:**
  - confidence below threshold → no flag
  - critical → blocker
  - the fix loop runs once at most

**Pipeline tests** (mock client)
1. **An unusable page stops at `scan_check`.** "Replace page" re-reads only that page; "illegible" adds the
   disclosure line; "continue" records the reason. With `scan_policy=continue` the gate is skipped and the warnings
   are recorded.
2. **Original pages:** the appended source pages in the certified PDF are identical with `scan.enabled` on and off.
3. **High-stakes standard:**
   - an injected negation loss (the mock Translator drops "not") produces a critical meaning issue
   - the fix loop sends it back, and the fixed translation passes
   - release needs two different approvers; the same user approving twice is rejected
4. **High-stakes maximum:** translation B differs on one block; the adjudicator picks B. The block shows the decision,
   and QA and the meaning check run on the result.
5. **Flags off:** the existing suite and `golden run` are unchanged.

**Acceptance criteria**
- No job proceeds past Intake with an `unusable` page without a recorded decision.
- Every figure disagreement between the two readings is either resolved by a majority or shown to the reviewer.
- High-stakes jobs cannot be released without two different approvers.
- The original source pages in the certified PDF are never altered.
- The cost estimate is shown before a high-stakes job starts. Actual costs per check are in the audit log and the
  dashboard.

---

## 12. Out of scope
- Restoring unreadable content by guessing. Illegible stays illegible and is marked.
- Handwriting recognition beyond what the vision model already reads.
- Detecting forged or altered source documents.
- Automatic switching to a different model provider.

## 13. Definition of done
- [ ] All steps of section 10 merged behind the two flags.
- [ ] The existing suite passes with the flags off; new tests pass; frontend build passes.
- [ ] Original source pages verified unchanged; `golden run` unchanged with the flags off.
- [ ] Thresholds calibrated on office scans, with the values recorded in the report.
- [ ] EN and AR strings for all new UI; RTL checked in the browser.
- [ ] Docs updated.
- [ ] **A final report:**
  - deviations from this design
  - the calibration results
  - the measured cost of high-stakes checks per page for the main pairs
  - the precision of meaning flags on a test set
  - what remains
