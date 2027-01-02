# Developer guide

Start with `docs/SPEC.md`, which covers what exists, how it fits together, and what is open. This guide covers how to
work on the code.

## 1. Getting the code

```bash
git clone https://github.com/ahamidforever-stack/certiflow.git
cd certiflow
git checkout claude/phase3-web-app     # Phase 3 (web app); main has Phases 1–2 until this branch is merged
```

**Confidential office files** (template, stamps, signature, licensed font, approved samples) are **not in git**. You
can do almost all development with the generated placeholder samples (`certiflow samples samples`). If the office
gives you its files, unpack them so they create `assets/` and `inputs/` in the repo root. Both folders are
git-ignored. Never commit them.

## 2. Local setup (Linux, macOS or WSL)

**System packages** (Ubuntu names):
```bash
sudo apt-get install -y libreoffice-writer-nogui poppler-utils fontconfig \
  tesseract-ocr tesseract-ocr-ara tesseract-ocr-eng tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa tesseract-ocr-rus \
  fonts-liberation fonts-hosny-amiri fonts-noto-core fonts-noto-cjk postgresql redis-server
```

**Python 3.12+ and Node 22:**
```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[web,dev]"
(cd web && npm ci)
certiflow samples samples                    # placeholder template, stamps, signature, source scans
certiflow fonts install assets/fonts         # only if you have the office's licensed fonts
```

## 3. Running

**Engine only (CLI):**
```bash
certiflow build samples/models/en_ar_good_standing.json --source samples/sources/en_good_standing.pdf \
  --stamp certified --user translator1 --library samples/assets/library.json --out out/demo
certiflow translate samples/sources/en_good_standing.pdf --from en --to ar --stamp office --user translator1 \
  --library samples/assets/library.json --job-dir out/jobs/J1 --mock      # --mock = offline pseudo-translation
certiflow job confirm-glossary out/jobs/J1 --by translator1 --mock
certiflow job approve out/jobs/J1 --by translator1 --mock
```

**Web app (dev):** SQLite, in-process runner, mock model:
```bash
export CERTIFLOW_LIBRARY=samples/assets/library.json CERTIFLOW_LLM=mock
certiflow web init-db
certiflow web create-user translator1 --role certified_translator --name "J. Doe"
certiflow web serve --port 8000              # API + built frontend (run `cd web && npm run build` first)
# frontend hot reload: cd web && npm run dev   (proxies /api to :8000) → http://localhost:5173
```
For real translations, set `CERTIFLOW_LLM=anthropic` and `CERTIFLOW_ANTHROPIC_API_KEY=...`.

**Production-like stack:**
- Locally: PostgreSQL + Redis + `celery -A certiflow.web.tasks worker` with `CERTIFLOW_QUEUE=celery`.
- In Docker: `docker compose up -d --build` (see `docker-compose.yml`, `.env.example`, SPEC §10).

## 4. Tests

```bash
pytest -q                       # 65 tests, ~5 min, offline (needs LibreOffice + Tesseract)
pytest -q tests/test_web.py     # web API only
                                # running several pytest processes at once: export OMP_THREAD_LIMIT=1 first
                                # (Tesseract starts 4 threads per process and they slow each other down)
(cd web && npm run build)       # strict TypeScript check + production build
(cd web && npm run e2e)         # Playwright walkthrough: upload → glossary → review editor → approve → audit
                                #   (own server on :8765, mock LLM, throw-away data; first time: npx playwright install chromium)
certiflow golden run inputs/golden_set --library assets/shoreline/library.json --user amir.gomaa      # exact rebuild check (office files)
certiflow golden score inputs/golden_set --library assets/shoreline/library.json --user amir.gomaa   # real pipeline vs approved (API key, costs money)
```

**Skipped tests:** tests that need the confidential office files skip themselves when the files are absent.

## 5. Code map

```
certiflow/
  model.py               document model + JobSpec (Pydantic)            ← the contract between everything
  profiles/              Language Profiles (data/*.json), Pair Settings, seed.py
  house.py               office house style (data)
  textdir.py             scripts, run segmentation, bidi isolation
  assets.py              Asset Library + stamp rights
  imageprep.py           stamp/signature background removal
  templates.py           template import: baked seal, seal layout, footer graphic alignment, source band
  office_setup.py        `setup-office` (raw scans + template + approved reference → library.json)
  fonts.py               licensed font install/availability
  ocr.py                 page rendering + Tesseract
  builder/
    docx_builder.py      model → .docx (RTL/LTR, house style, tables, notes, numbering)
    seal_docx.py         signature + stamp in footers (anchored / inline)
    pdf_builder.py       LibreOffice, source pages (band/overlay), merge, marker, verification gate
    package.py           one certified package per document; disclosures; zip
  qa/scan.py             automated QA checks (figures, identifiers, scripts, punctuation)
  agents/
    contracts.py         agent output schemas
    base.py              prompt loading, language placeholders, model call + audit record
    steps.py             intake, glossary, translate, proofread, qa, format_document
    prompts/             versioned prompt files
  llm/
    client.py            LLMClient interface, AnthropicClient, MockClient, RecordingClient, strict_schema
    mock_agents.py       deterministic offline agents (tests)
  pipeline/job.py        LangGraph job graph, stages, gates, release, status
  golden.py              approved .docx → model, formatting-aware compare, golden run/score
  settings.py            config/agents.json loader (models, effort, pricing, pipeline knobs)
  web/
    config.py            environment settings
    db.py                SQLAlchemy models
    auth.py              scrypt + signed cookie
    app.py               FastAPI app (API + static frontend)
    runner.py            advance(job, resume) on thread pool or Celery
    tasks.py             Celery app
  migrations/            Alembic (ships inside the package)
  cli.py                 the `certiflow` command
web/                     React + TypeScript + Vite + Tailwind frontend (src/pages, src/i18n.tsx, src/api.ts)
config/agents.json       models per agent, effort, pricing, pipeline settings
docs/                    BRIEF, SPEC, ARCHITECTURE, PROMPT_VERSIONING, DEVELOPER_GUIDE, openapi.json, schema
tests/                   pytest suites
Dockerfile, docker-compose.yml, docker/entrypoint.sh, .env.example
```

## 6. Conventions

**Language-neutral code**
- Never write a language, model name or font in code. They live in profiles, `config/agents.json` and assets.
- A new language is data: a profile JSON, the font and the OCR pack.

**Models and the Builder**
- **The model never edits the Document.** Agents return their contract, code applies it, and every change appends a
  `HistoryEntry`.
- **The Builder is deterministic.** No model output goes into XML or binaries directly.

**Prompts and stages**
- **Prompts are versioned files.** Never edit a used version; add `v2.md` and switch it in `config/agents.json`.
  Promote a version only after `golden score` (`docs/PROMPT_VERSIONING.md`).
- **Pipeline stages are idempotent:** read the stage file if present, write it when done.

**Confidentiality**
- No document text in logs or in SSE events.
- Audit files and job folders are confidential data.
- Before every push, check that `git status` shows no `assets/`, `inputs/`, `office/`, `.env` or `*.ttf` files.

**UI**
- Use logical Tailwind classes (`ms-`, `pe-`, `text-start`), never `left` or `right`.
- Any user-entered or document text gets `dir="auto"`.
- All strings go through `t()` in `i18n.tsx`, with both English and Arabic.

**Database**
- Schema changes need a migration:
  `CERTIFLOW_DATA_DIR=/tmp/x alembic revision --autogenerate -m "..."`, then `certiflow web init-db`.
- `alembic check` must report no pending changes.

**Commits:** small and descriptive. Keep `main` releasable and work on feature branches with PRs.

## 7. Phase 4: review editor (done)

- **Review logic:** `certiflow/review.py` (edit a block, accept/reject an agent change, resolve a flag). Pure functions;
  every text change appends a `HistoryEntry`. The API saves the result as `docs/<doc>.reviewed.json`.
- **API** (`certiflow/web/app.py`), all only while the job is `waiting_review`:
  - `PUT …/documents/{dNN}/blocks/{block}`, `POST …/blocks/{block}/changes/{n}/{accept|reject}`,
    `POST …/blocks/{block}/flags/{n}/resolve` (a blocker needs a comment)
  - `GET …/documents/{dNN}/pages/{n}.png` (source page, rendered once into `pages/`)
  - `POST …/documents/{dNN}/rerun` (translator, proofreader or QA on chosen blocks; job status `reworking` meanwhile)
  - `GET …/documents/{dNN}/preview.pdf` (stamped, watermarked; only the watermarked file is kept, in `preview/`)
  - `GET /api/jobs/{id}/audit` (whitelisted fields only: never prompts, responses or instructions)
  - Approval is refused (409) while a blocker is open.
- **Block positions:** `Block.bbox` (0-1000 grid) from the intake contract. The prompt `intake/v2.md` asks for it, but
  v1 stays active until `golden score` passes with v2 (`docs/PROMPT_VERSIONING.md`).
- **UI:** `web/src/pages/Review.tsx` (side-by-side editor), `Audit.tsx`, the approval confirmation in `JobView.tsx`.
- **Tests:** `tests/test_web.py` (review, re-run, preview, audit) and `web/e2e/walkthrough.spec.ts`.

## 8. Phase 5: hardening (done, branch `claude/phase5-hardening`)

- **Step 1, sign-in limits and sessions (done):** `login_attempts` and `user_sessions` tables (migration 0002).
  The cookie carries a session id; `_session()` in `web/app.py` checks the row on every request. Endpoints:
  `GET /api/me/sessions`, `POST /api/me/sessions/revoke-others`. Screen: `web/src/pages/Account.tsx`.
  Rules: SPEC §8. After upgrading, everyone signs in once again (old cookies have no session id).
- **Step 2, user administration (done):** admins only. `GET/POST /api/admin/users`, `PATCH /api/admin/users/{id}`
  (name, role, active), `POST …/{id}/password`, `…/{id}/unlock`, `…/{id}/sessions/revoke`, `GET /api/admin/events`.
  Every change is written to `admin_events` (migration 0003; never a password). Guards: an admin cannot change their
  own role or deactivate themselves, and the last active admin cannot be removed. Deactivating a user or setting a new
  password signs them out everywhere. Screen: `web/src/pages/Users.tsx` (menu "Users", admins only).
- **Step 3, usage and cost dashboard (done):** `web/usage.py`. `sync_job()` copies a job's `llm_call` records (numbers
  only) from `audit.jsonl` into the `llm_usage` table and stores the job's page count (`jobs.pages`, from Intake);
  the runner calls it whenever it updates `jobs.cost_usd`. `certiflow web init-db` backfills older jobs once
  (migration 0004). `GET /api/admin/usage?days=7|30|90|365` returns tiles (today, 7 days, this month), per day, per
  agent, per model, per user (job creator), top jobs and the average cost per page. Days follow
  `CERTIFLOW_TIMEZONE` (default `Asia/Dubai`). Screen: `web/src/pages/Usage.tsx` (menu "Costs", admins only).
- **Step 4, Asset Library administration (done):** `web/assets_admin.py`. Admins upload certified stamps and
  signatures (per translator), the office stamp and Word templates on the "Stamps & templates" screen
  (`web/src/pages/Assets.tsx`). Endpoints: `GET /api/admin/assets`, `GET /api/admin/assets/{id}/file`,
  `POST /api/admin/assets/image` (kind, file, owner, width_mm), `POST /api/admin/assets/template` (file, language,
  pair, optional `reference_docx`/`reference_pdf`), `PATCH /api/admin/assets/{id}` (active, name, width_mm).
  Same processing as `setup-office` (background removal; template import with an optional approved sample).
  Files are never overwritten: each upload gets a new file and id, and the asset it replaces is switched off but
  kept. The manifest is written atomically under a lock. The bundled `samples/` library is read-only. The library's
  user list follows the web accounts (create/rename/role change, and when a stamp is assigned).
  **Decision:** the manifest stays a JSON file on the shared volume rather than moving to the database, so workers
  and the CLI keep reading one source; revisit together with S3/MinIO storage.
- **Step 5, glossary memory, model settings, languages (done):**
  - *Glossary memory per client:* `jobs.client` and the `client_terms` table (migration 0005). New job takes an
    optional client name; the API writes that client's terms for the job's target language(s) to
    `glossary.memory.json` in the job folder. `Job.remembered_terms()` seeds the glossary step with the terms whose
    source text occurs in the batch (pre-confirmed); the agent only adds new ones (no prompt change). Confirming a
    glossary upserts its terms for the client and the pair Intake detected. Client names match case- and
    space-insensitively (`client_key`). API: `/api/clients`, `/api/glossary-memory[/terms]`. Screen: "Glossaries"
    (certified translators and admins).
  - *Model settings:* admin changes are written to `<data>/settings/agents.json`, laid over `config/agents.json` by
    `settings.load()` (re-read when the file changes). Model (must have a price), effort, prompt version (files in
    `agents/prompts/<agent>/`), max tokens; QA rounds and documents in parallel. Screen: Admin → AI models.
  - *Languages and pairs:* admin changes go to `<data>/settings/languages.json`, laid over
    `profiles/data/*.json` (fonts, sizes, digits, quote marks, style guide, name rule, transliteration, scan notes;
    pair rules, template, source-script rule). The log records which prompt-facing texts changed, never their text.
    Screen: Admin → Languages (shows whether each PDF font is installed).
  - Admin pages are grouped under one "Admin" menu entry with tabs. Pipeline stage files are written atomically.
- **Step 6, retention, backups, encryption (done):** `web/storage.py`. Settings in `<data>/settings/storage.json`
  (retention off by default). `jobs.keep` (legal hold) and `jobs.purged_at` (migration 0006). `purge_job()` deletes a
  job folder but rewrites `audit.jsonl` with the audit-view keys only. Backups: `create_backup()` (SQLite online copy
  or `pg_dump`; the image now has `postgresql-client-16`), AES-256-GCM chunked encryption with an scrypt key from
  `CERTIFLOW_BACKUP_KEY` (`cryptography` dependency), rotation to the newest N. A daemon thread in the API process runs
  retention and the daily backup (`fcntl` lock so several workers do not collide; `CERTIFLOW_SCHEDULER=0` turns it
  off; tests pass `scheduler=False`). CLI: `certiflow web backup [--no-jobs]`, `decrypt-backup --file F --out O`,
  `purge`. API: `/api/admin/storage[...]`, `PUT /api/jobs/{id}/keep`. Screen: Admin → Storage; job page shows the
  hold switch (admins) and a banner when files were deleted. Live data encryption is the disk's job (see SPEC §10).
- **Step 7, client access groups and CI (done):**
  - *Access groups:* `client_members` (migration 0007). A client with members is restricted: only members and admins
    start jobs for it (403 otherwise), see its jobs (members see all of them, also as reviewers) and its glossary
    memory. A client without members is open (each person sees their own jobs, as before). All job access goes
    through `_may_see()` / `_job_for()` in `web/app.py`. API: `GET /api/admin/clients`,
    `PUT /api/admin/clients/members` (an empty list opens the client again). Screen: Admin → Clients.
  - *CI:* `.github/workflows/ci.yml` runs on every pull request and push to `main`: Python tests (with LibreOffice,
    Poppler, Tesseract), error-level ruff, `init-db` + `alembic check`, web `tsc` + build, and the Playwright
    walkthrough (traces kept as an artifact when it fails). Offline, no secrets; office-file tests are skipped there.

## 8b. Phase 6: redesign and AI helper (branch `claude/phase6-redesign`)

- **Design system:** colours are CSS variables (`web/src/theme.css`, generated by `web/scripts/gen-theme.mjs`) mapped
  in `web/tailwind.config.js`, so every page has light and dark mode with the same class names. `slate` is the warm
  "paper" neutral, `brand` the office navy, `seal` the certification gold (only for certify moments). Shared classes
  in `web/src/index.css` (`.card`, `.btn-*`, `.input`, `.skeleton`, `.page-title`). Theme: `web/src/theme.tsx`.
- **Shell:** `components/AppShell.tsx` (sidebar with Needs you / In progress / Today…, collapsible rail, mobile drawer,
  user menu, Ctrl+K command menu). One polled job list for all of them: `lib/useJobs.tsx`. Journey logic (seven
  steps, buckets, next action): `lib/jobs.ts`; the seal ring: `components/Seal.tsx`.
- **Screens:** `Home.tsx` (desk), `Jobs.tsx` (search + filters in the URL), `NewJob.tsx` (composer; files can be
  dropped on the page or on the home card), `JobView.tsx` (journey rail, one card per state, approval dialog),
  `Review.tsx` + `components/review/*` (three resizable panes, checklist, follow-scroll, J/K/A/R/H shortcuts),
  `Audit.tsx` (timeline grouped by step), `Glossaries.tsx`, settings pages. Pages load on demand (`React.lazy`).
- **Strings:** new texts live in `i18n.shell.ts`, `i18n.editor.ts`, `i18n.job.ts` (both `en` and `ar`), merged in
  `i18n.tsx`.
- **AI helper:** agent `assistant` (`config/agents.json`, prompt `agents/prompts/assistant/v1.md`, contract
  `AssistOut`), `steps.assist()`, `Job.assist()`, endpoint `POST /api/jobs/{id}/documents/{dNN}/assist`. It never
  changes the document: "Use this" in the editor only fills an unsaved draft. The audit gets the model call and an
  `assist` event with ids only (no question or answer text). Mock handler in `llm/mock_agents.py`.
- **Tests:** `tests/test_web.py::test_assist_helper_is_read_only`, the Playwright walkthrough follows the new screens.
  Screenshots: `node web/scripts/shot.mjs /path --lang ar --mobile --dark`.


## 9. Phase 7: release safety and exception-based review (branch `claude/phase7-release-safety`)

Plan and reasons: `docs/evolution/04-roadmap.md` (Phase 7) and `docs/evolution/09-exception-based-review.md`.

**7.1 Release safety**
- `certiflow/validation/`: `run(doc, blocks=None, cause="user"|"auto")` wraps the existing checks
  (`steps.deterministic_qa`, rules unchanged). Deterministic findings are *state*: open while the check fails; when it
  passes they close with `outcome` `fixed` (a person changed the text) or `auto_resolved`. A human override (or a
  pre-7.2 resolution) is not raised again for the same code and detail. `ValidationFailed` = fail closed.
- Called after every review edit and accept/reject (`_revalidate` in `web/app.py`), after `Job.rerun`, in the approve
  endpoint (all blocks) and in `n_release`. Switch: `pipeline.revalidate_on_edit`.
- Approval binding: `pipeline/job.py: content_hash(doc)` = SHA-256 of the document without flags and history.
  The approve endpoint stores one `approvals` row per document (migration 0008) and writes `approval.json
  {approved_by, at, docs: {dNN: sha256}}`; `n_release` refuses a mismatch (`approval_superseded` event). A text
  change after an approval marks it superseded. A blocked release that is approved again resumes at `release`, so
  `Job._run` records the new approval there (the CLI path too). Switch: `pipeline.require_approval_hash`.
- Stamp policy (D3): `AssetLibrary.can_use` and `stamp_for` give a personal certified stamp and a signature to
  their owner only, admins included; the approve endpoint and `n_release` check the same (`_may_approve`). The job
  detail returns `may_approve` for the current user.
- `HistoryEntry.source = "call:<request id>"` links an agent change to its audit record (model, prompt version).
  `Flag.rule/expected/actual/outcome` are optional; `SCHEMA_VERSION` 1.1 (1.0 files load unchanged).
- Prompt versions with the prompt-injection rule (document text is data): `translator/v3`, `proofreader/v2`,
  `qa/v2`. **Not active**: activation needs a paid `golden score` (owner's approval).

**7.2 Exception-based review**
- `certiflow/issues/` (pure code) + `config/issue_policy.json`: tier per finding code (blocker / decision /
  info; blocker severity always wins), grouping (per page for source-reading findings, per check for decision and
  info codes, per check and value for blockers), `decide_group` (override with reason; required for blockers),
  `autofix` (space before `, . ، ؛` and doubled punctuation only, never a letter or digit: guarded by a skeleton
  check), `material_reasons` / `auto_accept` (AI changes touching figures, identifiers, glossary names, negation
  words from the language profile `negation_words`, category accuracy/omission, or a large rewrite stay for review;
  the rest are accepted as `policy:low_risk` and can still be rejected), `summary`, `workload`.
- Pipeline: after QA, `autofix` + re-check (`autofix` event); after formatting and after a re-run, `auto_accept`
  (`changes_auto_accepted` event). `steps.qa` keeps findings that disappear as `auto_resolved` records and drops AI
  findings that repeat an automated one on the same block. Switch: `pipeline.exception_review`.
- API: document GET and every review response carry `summary`; `issues/decide`, `changes/decide`, `activity`.
- UI: `components/review/Summary.tsx` replaces the checklist panel (the old list stays under "Show everything");
  the toolbar "Accept all" is gone (material changes are accepted per group); the approval dialog lists open
  decisions and needs one confirmation (D11). Strings `qs*`, `qc_*`, `qr_*` in `i18n.editor.ts`.
- Offline replay: `certiflow lab replay data/jobs/*` prints what the review screen showed before and after the policy.
- Tests: `tests/test_phase7.py`, `tests/test_phase7_web.py`.

## 10. Phase 8.1: the fix loop stops when it does not help (branch `claude/phase8-loop-stop`)

Why: on the $2.44 job, $0.87 went to two correction rounds for findings that were false alarms
(`docs/evolution/08-investigation-and-cost.md`).

- `certiflow/issues: FixLoop`, used by `Job.process_document`. A finding is sent back to the translator only if its code
  has `"ai_fix": true` in `config/issue_policy.json` and the automatic checks raised it. Blockers of the AI reviewer
  (agent `qa`, meaning) are never rewritten automatically: they wait for the translator.
- One attempt per finding. A block stays in the loop only with progress: no earlier finding came back **and** it has
  fewer blockers than before. Otherwise event `qa_loop_stopped {document, blocks}`; the blocker stays open and still
  blocks approval. `pipeline.qa_max_loops` is the upper limit. Switch: `pipeline.fix_loop_policy` (false = old loop).
- A `table_shape` finding is judged again on every new translator answer.
- Cost: audit `llm_call` records carry `loop` (0 = first pass); column `llm_usage.loop` (migration 0009). For older logs
  the round follows from the event order; `certiflow web init-db` fills in existing rows. Costs page: tile and column
  "AI correction rounds".
- Tests: `tests/test_phase8.py` (fast: no OCR, no LibreOffice).

### 8.2 Measurements (free, offline)
- `certiflow/evaluation/effort.py`: text changed between the `formatted` stage and the final text, actions by people, and
  how each automatic finding ended. Stored at release in `job_quality` (migration 0010, numbers only, survives file
  deletion); `init-db` fills in older released jobs. Shown on the Costs page ("Review work").
- Active review time: the review screen reports seconds with the tab visible and input in the last 60 s, in the
  `review_activity` event. Stored per job **without the user name**; the screen tells the reviewer. Switch:
  `pipeline.measure_review_time`.
- `certiflow lab effort data/jobs/*` and `certiflow lab calibrate data/jobs/*` (false alarms, and errors put in on
  purpose that the checks miss). Read-only, numbers only.
- `certiflow web recheck [--job ID] [--dry-run]`: today's checks on jobs that wait for review. Changes findings, never the
  text. Run it when nobody is reviewing.
