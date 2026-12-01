# 01. Current state (AS-IS)

Everything here was checked in the code on 2026-11-30. Where documentation and code differ, the code wins and the
difference is noted.

## 1. System context

```mermaid
flowchart LR
  T[Certified translator] -->|browser EN/AR| W[CertiFlow web app]
  R[Reviewer] -->|view only| W
  A[Admin] -->|users, stamps, models, languages, storage| W
  W -->|text + page images, structured JSON| C[Anthropic Claude API]
  W --> D[(PostgreSQL)]
  W --> F[/Shared volume /data: job folders, audit.jsonl, release files/]
  W --> L[Asset Library JSON manifest: template, stamps, signatures]
  W --> O[LibreOffice, Tesseract, Poppler: local tools]
```

## 2. Backend components

```mermaid
flowchart TB
  subgraph API["FastAPI certiflow/web/app.py (1471 lines)"]
    AUTH[auth.py: scrypt, signed cookie, sessions]
    JOBS[jobs, glossary, review, rerun, assist, preview, approve, files]
    ADM[admin: users, assets_admin.py, settings_admin.py, languages_admin.py, storage.py, usage.py]
  end
  API --> RUN[runner.py: advance / rerun, thread or Celery]
  RUN --> JOB[pipeline/job.py: LangGraph graph + stage files]
  JOB --> STEPS[agents/steps.py: intake, glossary, translate, proofread, qa, format, assist]
  STEPS --> BASE[agents/base.py: prompt load, placeholders, call_agent, AuditLog]
  BASE --> LLM[llm/client.py: LLMClient, AnthropicClient, MockClient, RecordingClient]
  STEPS --> QA[qa/scan.py: figures, identifiers, script, punctuation]
  STEPS --> OCR[ocr.py: pdftoppm + Tesseract + text layer]
  JOB --> REV[review.py: edit, accept/reject, resolve flag]
  JOB --> BLD[builder/: docx_builder, seal_docx, pdf_builder, package]
  BLD --> GATE[verify_certified_pdf: release gate]
  GOLD[golden.py: golden run / score] --> BLD
  GOLD --> JOB
```

## 3. AI workflow and document lifecycle

```mermaid
flowchart LR
  U[Upload PDF/image/Word] --> I[Intake per page: Tesseract draft + Sonnet vision]
  I --> Z[Zoom re-read of uncertain regions, max 12 per page]
  Z --> G[Glossary: Opus, whole batch + client memory]
  G --> H1{{Human: confirm glossary}}
  H1 --> TR[Translator: Opus, units of 40 blocks]
  TR --> PR[Proofreader: Opus, tracked changes]
  PR --> DQ[Deterministic QA]
  DQ --> MQ[Model QA: Opus]
  MQ -->|blockers, max 2 loops| TR
  MQ --> FM[Formatter: Sonnet]
  FM --> H2{{Human review: edit, accept/reject, resolve flags, re-run, ask helper, preview}}
  H2 --> AP{{Approve: signer or admin, no open blockers}}
  AP --> B[Builder: Word + PDF + seal]
  B --> V[verify_certified_pdf]
  V --> REL[Release: downloads, disclosures, zip]
```

Stage files per document: `docs/<id>.intake|translated|proofread|qa|formatted|reviewed.json` (`pipeline/job.py`).
Job status in DB: `queued → running → waiting_glossary → … → waiting_review ⇄ reworking → releasing → released | failed`.

## 4. Frontend

`web/src`: React 18 + TS + Vite + Tailwind, EN/AR with RTL. Shell `components/AppShell.tsx`; pages `Home`, `Jobs`,
`NewJob`, `JobView`, `Review` (+ `components/review/*`: `SourcePane` draws `bbox` boxes on the page image,
`BlockRow`, `Checklist`, `Helper`, `Dialogs`), `Audit`, `Glossaries`, `Clients`, admin pages (`Users`, `Assets`,
`Models`, `Languages`, `Storage`, `Usage`). Strings in `i18n*.ts`.

## 5. Infrastructure

`docker-compose.yml`: `postgres:16`, `redis:7`, `api`, `worker` (same image), volumes `pgdata`, `data`, `./office`
(read-only). CI `.github/workflows/ci.yml`: pytest, ruff, `alembic check`, `tsc`, build, Playwright walkthrough.
Dev: SQLite + thread runner (`./dev.sh`).

## 6. Data

- **Database** (`web/db.py`, migrations 0001-0007): `users`, `jobs`, `job_documents`, `job_events`, `llm_usage`,
  `client_terms`, `client_members`, `login_attempts`, `user_sessions`, `admin_events`.
- **Files**: job folder (`job.json`, stage JSONs, `glossary*.json`, `audit.jsonl`, `approval.json`, `pages/`,
  `preview/`, `release/`); settings overlays in `<data>/settings/`; asset manifest `assets/<office>/library.json`.
- **Document content lives only in files**, never in the database. This matters for Translation Memory (ADR-04).

## 7. Measured AI cost [Measured]

From `data/jobs/*/audit.jsonl` on this machine (numbers only). Prices from `config/agents.json`.

| Job | Pages | Total | Translator | Proofreader | QA | Intake + zoom | Formatter | Glossary | QA loops |
|---|---|---|---|---|---|---|---|---|---|
| J20261127-e7e292 | 6 | $0.50 | 26 % | 16 % | 12 % | 29 % | 8 % | 9 % | 0 |
| J20261128-663382 | 5 | $0.73 | 36 % | 11 % | 16 % | 18 % | 5 % | 13 % | 0 |
| J20261127-356b1c | 6 | $2.44 | 42 % | 17 % | 18 % | 15 % | 4 % | 4 % | 2 |

Observations:
- **Output tokens dominate.** On the $2.44 job the translator produced 44,911 output tokens at $20/Mtok
  (≈ $0.90 of $1.04). Prompt caching works (cache reads present) but only the system prompt is cached.
- **QA loops multiply cost** and, on this job, did not clear the blockers: 25 blockers stayed open after 2 loops.
  The loop sends the fixes back to Opus translator + proofreader + QA each time. **Investigated in 08:** all 39
  blockers were false positives of the old checks (the job ran on a branch without the fixes); loops cost $0.87.
- **Formatter + glossary** are 9-18 % together. Much of the Formatter's work is deterministic.
- Sample is tiny (3 real jobs). Golden runs in HANDOFF: case 02 $1.33, case 03 $0.47.

**Not measured yet:** reviewer time and number of human edits per job. This is the largest real cost for the office
and the main gap of the current measurements (see 05).

## 8. Capability maturity

Legend: ✅ Fully implemented · 🟢 Implemented, needs improvement · 🟡 Partial · 📄 Planned, not implemented ·
❌ Missing · 🔍 Needs investigation.

| Capability | Status | Evidence |
|---|---|---|
| Structured document model with history | ✅ | `model.py` `Block`, `HistoryEntry`, `Flag` |
| Typed agent contracts, validation retry | ✅ | `agents/contracts.py`, `llm/client.py` (`validation_retries`) |
| Native PDF text extraction | 🟢 | `ocr.PageScan.text_layer` used as draft; vision still called for every page |
| OCR + selective zoom | ✅ | `ocr.py`, `steps._zoom_uncertain` (max 12 regions/page) |
| Language detection, mixed languages | 🟡 | `IntakePageOut.languages`; auto mode OCRs with 6 fixed packs (SPEC §12) |
| Stamps, signatures, handwriting, unreadable | ✅ | `NoteKind`, `UnreadableReason`, `common_rules.v1.md` "never guess" |
| Source bounding boxes | 🟢 | `Block.bbox` + `SourcePane.tsx`; asked by intake v2/v4, **active intake is v3** (no bbox) |
| Table structure reading | 🟢 | Works; layout varies between runs (HANDOFF "Known layout gap") |
| Document classification | ❌ | `document_type` is a free text field on the job, never used by agents |
| Glossary per batch, human confirmed | ✅ | `steps.glossary`, `n_confirm_glossary` interrupt |
| Client glossary memory | ✅ | `client_terms` table, `Job.remembered_terms()` |
| Translation Memory (segments) | ❌ | Nothing stores approved segments for reuse |
| Knowledge base / office rules | 🟡 | Language profiles + pair conventions (`profiles/data`), house style; no office/client rule store |
| Job instructions before translation | ❌ | `jobs.notes`, `jobs.document_type` saved (`app.py:912`) but no agent reads them |
| Deterministic validation | 🟢 | `qa/scan.py`: figures missing/added, identifiers, script, punctuation, empty, table shape |
| Re-validation after human edit / re-run | ❌ | `review.edit_block` and `Job.rerun(translator/proofreader)` do not re-run checks |
| Glossary adherence check | ❌ | Glossary only used as allow-list in `leftover_source_script` |
| Semantic QA (model) | ✅ | `steps.qa` with structured `QAIssue`, severity, loop max 2 |
| Risk-based processing | ❌ | All blocks get the same agents and models |
| Model routing | 🟡 | Per agent and per language pair (`pairs.json` agent models); not per content |
| Human review editor | ✅ | `review.py`, `Review.tsx`, accept/reject, flags, re-run, preview |
| Copilot / AI helper | 🟡 | `assist` (read-only, one block); `rerun` with instruction (blocks, ≤ 2000 chars) |
| Approval gate | 🟢 | Blocks on open blockers; signer or admin; **not bound to a content hash**; worked on the $2.44 job (never released, 08) |
| Personal stamp rights | 🟢 | Owner check exists, but admins may use any asset (`AssetLibrary.can_use`, `stamp_for` fallback, `approve`) |
| Per-unit checkpoint in translation | ❌ | `steps.translate` saves after all units; **SPEC §5.5 claims finished units are kept** (doc/code mismatch) |
| Release integrity (seal on every page) | ✅ | `verify_certified_pdf`, `ReleaseBlocked` |
| Re-approval after release blocked | 🔍 | After `ReleaseBlocked`, edits are allowed and a new approve resumes the graph at `release`, which reuses the first `approval.json`. Needs a test to confirm the exact behaviour |
| Traceability block → source | 🟢 | `source_page`, `bbox`, history; no model/prompt version per block (only in audit by unit) |
| Audit log | ✅ | `audit.jsonl` per call; `job_events`; `admin_events`; audit view whitelists fields |
| Cost tracking | ✅ | `llm_usage`, `/api/admin/usage`, Costs page |
| Evaluation harness | 🟢 | `golden.py` run/score; 2 usable cases, 1 pair, no human-effort metric, no chat baseline |
| Prompt versioning | ✅ | `docs/PROMPT_VERSIONING.md`, `config/agents.json` |
| Prompt-injection defence | ❌ | No rule that document text is data; reviewer instruction appended as plain text |
| Provider abstraction | ✅ | `LLMClient` interface (`llm/client.py`) |
| Authn / authz / sessions / lockout | ✅ | `auth.py`, `user_sessions`, `login_attempts`, `_may_see()` / `_job_for()` |
| Client isolation | ✅ | `client_members` access groups |
| Multi-tenant | ❌ | Single office by design |
| Retention, legal hold, encrypted backups | ✅ | `web/storage.py` |
| Encryption at rest (live data) | 📄 | Delegated to disk encryption (SPEC §9) |
| Batch API | 📄 | Deferred in SPEC §12 |
| Langfuse | 📄 | Deferred; own audit log used |
| MinIO/S3 | 📄 | Shared volume today |

## 9. Technical debt found

1. `pipeline/job.py` mixes orchestration, review, preview and assist (407 lines). Fine today; split when Copilot
   grows (`copilot/` module, 03).
2. `web/app.py` is 1471 lines with all routes. Split into routers when new endpoints are added (no behaviour change).
3. The QA loop and per-document parallelism are inside one graph node (SPEC §12). Acceptable; keep.
4. Intake prompt v4 (v3 + bbox) is written but not activated: the source highlighting in the editor has no boxes for
   jobs run with v3. Needs one paid `golden score` run.
5. Golden case 01 has no source; only one language pair in the golden set.
6. Untracked `web/.vite/` in the working tree (should be git-ignored).
