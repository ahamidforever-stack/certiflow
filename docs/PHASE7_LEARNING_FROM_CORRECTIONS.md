# Phase 7 handover: learning from corrections (quality feedback loop)

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:** turn every correction a certified translator makes in review into measurable quality data, and into
reviewed, tested improvements to glossaries, style guides, playbooks and prompts. This file is self-contained.

**Depends on**
- **Phase 4:** the review editor, where corrections are made and recorded as history.
- **Phase 5:** the admin screens and the cost dashboard, whose patterns are reused.
- **Phase 6 (optional):** proposals can write to the termbase. **Phase 8 (optional):** proposals can target
  playbooks. Build so both are optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** Phases 1–6 are running. This phase adds:
   - a package `certiflow/quality/`
   - a migration
   - one pipeline hook at release
   - a background analysis job
   - API endpoints and admin screens
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   list every difference in your final report.
3. **Feature flag `quality.enabled`** (default `false`). With it off, nothing changes and all existing tests pass
   unchanged.
4. **Nothing changes production behaviour automatically.** The system **measures** and **proposes**. A person
   approves each change, and prompt or rule changes go live only after an **evaluation gate** (section 7) shows they
   are not worse.
5. **Work on a branch** (`feature/quality-loop`), one commit per step of section 10, and open a PR at the end.
6. **Confidentiality:** corrections contain client text. Treat them like documents (encryption at rest, retention,
   access control). Never commit confidential files; no correction text in application logs.

---

## 1. Goal

- **Measure quality** in numbers that are comparable over time and across versions: corrections per page, share of
  text changed by the reviewer, and correction counts by category and severity. Group by language pair, document type
  (Phase 8), client, agent, prompt version and model.
- **Find recurring problems:** the same term corrected the same way again and again, a register problem in one
  language pair, stamps described too briefly, names transliterated inconsistently.
- **Turn them into improvements**, approved by a person and proven by tests:
  - glossary or termbase entries
  - style-guide rules for a language profile or pair
  - playbook rules
  - a new prompt version
- **Grow the test set** with real approved jobs, so the evaluation gets stronger over time.

**Success metric:** the corrections-per-page trend going down for the main language pairs and document types,
without the golden score going down.

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Review edits (Phase 4) | review editor API + `docs/<doc>.reviewed.json`; `Block.history` | how a reviewer edit is stored: `HistoryEntry.actor` = user id? `field`? old/new text? Are rejected proofreader changes and resolved flags recorded? |
| Agent history | `certiflow/agents/steps.py` | actors `translator`, `proofreader`, `tm` (Phase 6), `intake_zoom`; reasons |
| Release | `certiflow/pipeline/job.py` → `n_release` | where to hook after a successful release (next to Phase 6 `tm_update`) |
| Audit log | `jobs/<id>/audit.jsonl` | prompt version, model and cost per call; used for grouping |
| Golden tools | `certiflow/golden.py`, the CLI `golden run` / `golden score` | case folder layout `inputs/golden_set/<pair>/<case>/`; the scoring function |
| Settings / prompts | `config/agents.json`, `certiflow/agents/prompts/` | active prompt versions; how `CERTIFLOW_SETTINGS` selects a config |
| Profiles | `certiflow/profiles/data/*.json` | the `style_guide` field (target of style-rule proposals) |
| Termbase (Phase 6) | `term_entries` | if present, used by glossary proposals |
| Playbooks (Phase 8) | `playbooks/` | if present, used by playbook proposals |
| Admin UI and dashboard (Phase 5) | `web/src/pages/admin/*` | chart and table components to reuse |
| Background jobs | Celery app `certiflow/web/tasks.py` | add periodic tasks (Celery beat) or a CLI run by cron |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. What a "correction" is

A **correction** is a difference between what the pipeline delivered for review and what the certified translator
released, at block or cell level. Capture it at release, from the released model compared with the pre-review model:
- **pre-review:** the `formatted` stage, or whatever the review editor loaded
- **released:** `reviewed`, or the release model

**Kinds captured**

| Kind | Source | Example |
|---|---|---|
| `text_edit` | reviewer changed a block's or cell's translated text | wrong term replaced |
| `structure_edit` | block type, heading level, table shape, order changed | paragraph turned into kv_table |
| `added_block` / `removed_block` | reviewer added or removed content | missing stamp note added |
| `flag_resolved` | a QA/proofreader flag resolved, with the action (accepted as is, edited, dismissed) | false positive "number mismatch" |
| `proofread_rejected` | a Proofreader tracked change rejected in review | the proofreader made it worse |
| `tm_wrong` (Phase 6) | "memory entry is wrong" | outdated TM entry |

**Not a correction:** whitespace-only or bidi-mark-only changes. Record them with category `noise`, excluded from
metrics.

### 3.1 Diff and deterministic categories (`certiflow/quality/diff.py`)

For each `text_edit`, compute:
- word-level and character-level edit distance; `change_ratio` = changed characters / max(len(before), len(after))
- **figures:** numbers, dates and identifiers before and after (reuse the `qa.scan` / `textdir` token patterns)
- **names:** glossary names and capitalised Latin name sequences before and after

Assign **deterministic categories** first; they need no model:

| Category | Rule |
|---|---|
| `figure` | a number, date or identifier differs |
| `name` | a glossary name or a name-like token differs (spelling or transliteration) |
| `punctuation` | only punctuation differs |
| `formatting` | only structure differs (structure_edit) |
| `omission` | the reviewer added text with no counterpart (after ⊃ before; ratio > 0.2 added) |
| `addition` | the reviewer removed text that was not in the source |
| `untranslated` | the before text had leftover source script (`leftover_source_script`) and after has not |
| `stamp_note` | the block is a `note` of kind stamp, seal or signature |

### 3.2 Model classification for the rest (`certiflow/quality/classify.py`)

When the deterministic step cannot decide, or to refine the category, call a **cheap model**: a new agent setting
`quality_classifier` (Sonnet or Haiku in `config/agents.json`) with the prompt `quality_classify/v1.md`.

**Input:** source text, before, after, pair, document type, block type. **Output contract:**

```python
class CorrectionClass(BaseModel):
    category: Literal["terminology", "meaning", "register", "grammar", "omission", "addition",
                      "name", "figure", "stamp_note", "untranslated", "punctuation", "formatting", "preference"]
    severity: Literal["critical", "major", "minor", "preference"]
    summary: str              # one line, e.g. "'medical report' should be 'تقرير طبي' not 'بيان طبي'"
    pattern: Optional[str]    # reusable rule if any, e.g. "translate 'hereby certify' as 'نشهد بموجبه'"
    term_pair: Optional[list[str]]   # [source term, preferred target term] when it is a terminology fix
```

**Severity meaning:**

| Severity | Meaning |
|---|---|
| `critical` | wrong fact or meaning that would make the certified translation incorrect |
| `major` | wrong term, name or register |
| `minor` | grammar, punctuation, style |
| `preference` | both versions correct; the office prefers one |

**Rules for the classifier calls:**
- Batch up to 30 corrections per call, as one structured output with a list.
- Run asynchronously after release (section 6), never in the release path.

---

## 4. Data model (Alembic migration)

| Table | Columns |
|---|---|
| `quality_corrections` | `id`; `job_id`, `doc_key`, `block_id`, `row`, `col`; `kind`; `origin_actor` (translator / proofreader / tm / formatter / intake); `source_text`, `before_text`, `after_text` (nullable when `quality.store_text=false`); `change_ratio` real; `category`, `severity`, `summary`, `pattern`, `term_source`, `term_target`; `classified_by` (rule / model / human); `source_lang`, `target_lang`, `document_type`, `client_id`; `prompt_versions` JSON (agent → version at time of the job); `models` JSON; `reviewer_id`; `created_at`; `excluded` bool (admin can exclude) |
| `quality_job_metrics` | `job_id` PK; `pages`, `segments`, `words`; `corrections`, `corrections_by_severity` JSON, `corrections_by_category` JSON; `chars_changed`, `edit_rate` (= chars_changed / target chars); `qa_blockers_initial`, `qa_loops`; `review_minutes` (if the editor records time); pair, document_type, client_id, prompt_versions JSON; `created_at` |
| `quality_proposals` | `id`; `type` (glossary_term / style_rule / playbook_rule / prompt_change); `scope` JSON (pair, document_type, client_id, agent); `title`; `body` (the proposed text or rule); `evidence` JSON (correction ids, counts, examples); `status` (proposed / accepted / rejected / evaluating / live / rolled_back); `created_at`, `decided_by`, `decided_at`, `decision_note`; `evaluation_id` |
| `quality_evaluations` | `id`; `candidate_config` JSON (the changed settings/prompts/rules); `baseline_ref`; `case_set` (golden / replay / both); `results` JSON (per case: figure recall, identifier recall, length ratio, leftover, blockers, cost; plus a model-judged comparison if enabled); `verdict` (better / equal / worse); `created_at`, `run_by` |
| `quality_learned_rules` | `id`; `scope` JSON; `target` (translator / proofreader / qa / formatter); `text`; `source_proposal`; `active` bool; `created_at`, `retired_at` |

**Notes**
- `quality_learned_rules` is the **data** the prompts read through a new placeholder (section 7.2). It lets rules go
  live without editing prompt files.
- Indexes on (`source_lang`, `target_lang`, `document_type`, `created_at`), and on `category`.

---

## 5. Metrics and dashboard

**Per job, at release** (`quality_job_metrics`):
- corrections per page
- edit rate (changed target characters / total target characters)
- corrections by category and severity
- initial QA blockers and QA loops
- review time, if the Phase 4 editor records active editing time (add it if missing: start/stop on focus, idle
  timeout)

**Dashboard** (admin, new tab next to the Phase 5 cost dashboard):
- **Trend:** corrections per page and edit rate by month, with filters (pair, document type, client, agent).
- **Breakdown:** corrections by category and severity, with the share caused by each agent (`origin_actor`). Shows
  whether the proofreader or the translator produces most of what reviewers fix.
- **Top recurring corrections:** grouped by `term_pair` or `pattern`, with counts and examples, linked to proposals.
- **Version comparison:** metrics per prompt version and model, so a change can be seen in production numbers.
- **Critical corrections list:** every `critical` correction, with a link to the job. These deserve a human look each
  week.

Every number links down to the corrections behind it. Reviewers see their own jobs; admins see everything.

---

## 6. Pipeline and background work

### 6.1 Capture at release (`certiflow/quality/capture.py`)
- **Hook:** in `n_release`, after a successful release (and after Phase 6 `tm_update` if present), when
  `quality.enabled`.
- **Steps:**
  1. Load the pre-review and released models; compute the corrections (section 3) and the deterministic categories.
  2. Write `quality_corrections` and `quality_job_metrics`.
  3. Enqueue the classification task.
- **Must never fail the release:** on error, log, write an audit event `quality_capture_failed`, and continue.
- **Idempotent:** re-running for the same job replaces that job's rows.

### 6.2 Classification task (Celery `certiflow.quality.classify_job`)
- Classifies the job's unclassified corrections with the cheap model.
- Records cost in the audit log as agent `quality_classifier`.
- Retries with backoff.

### 6.3 Analysis task (Celery beat, weekly, plus admin "run now")
`certiflow/quality/miner.py` groups corrections from the last N days (setting `quality.window_days`, 90), excluding
`excluded` and `noise`:

| Group | Rule | Proposal type | Evidence threshold |
|---|---|---|---|
| Same `term_pair` (normalised) in the same pair | ≥ `quality.min_term_repeats` (3) corrections, ≥ 2 jobs | `glossary_term` (Phase 6 termbase entry for the client, or shared if across ≥ 2 clients; else job-glossary preset) | counts + 3 examples |
| Same category + similar `pattern` (string similarity ≥ 0.8 on normalised patterns) | ≥ `quality.min_pattern_repeats` (5), ≥ 3 jobs | `style_rule` for the profile/pair, or `playbook_rule` when concentrated in one document type (Phase 8) | counts + examples |
| One agent's share of critical/major corrections above `quality.agent_alert_share` (0.5) in a pair or document type | — | `prompt_change` for that agent | metrics + examples |

**Turning groups into proposals.** For each group above its threshold, a **summariser** call with the strongest model
(`quality_summarizer`, prompt `quality_propose/v1.md`) turns the evidence into:
- one concrete, short rule in the office's terms, written to be added to a prompt or style guide (never a vague
  instruction like "be more accurate")
- for `prompt_change`, a **diff** proposal against the current prompt version

Proposals are written with `status=proposed`. Nothing goes live automatically.

### 6.4 Growing the test set (`certiflow/quality/replay.py`)
- **Replay cases:** released jobs with corrections become **replay cases**. Stored: the source document reference,
  the released translation (as the "approved" reference) and the job's language pair and document type.
- **Storage:** confidential storage `data/quality/replay/<pair>/<job>/`, never git.
- **Selection:** up to `quality.replay_per_month` (30) cases per pair and month, preferring jobs with major or
  critical corrections (they test what matters).
- **Retention:** follows the document retention policy. When a job is deleted, its replay case is deleted.
- **Client opt-out:** a client setting "exclude from quality learning". Excluded clients' jobs produce metrics only,
  with no stored text and no replay cases.

---

## 7. Approve → evaluate → go live

### 7.1 Proposal workflow (admin screen "Quality proposals")
- Each proposal shows the rule, its scope, the evidence (counts, examples with before/after/source), and the affected
  agents.
- **Actions:**
  - **Reject**, with a note.
  - **Edit**, then **Accept**.
  - **Accept and evaluate.**
- **Accepted `glossary_term`:** written to the termbase (Phase 6) or to a scoped preset glossary. These are low-risk
  data and go live directly, recorded in `quality_learned_rules` for traceability.
- **Accepted `style_rule` / `playbook_rule` / `prompt_change`:** go to **evaluation** first.

### 7.2 How rules reach the agents
- **New placeholder `{learned_rules}`** in the next version of the Translator, Proofreader and QA prompts (for example
  `translator/v3.md`). At call time it is filled with the active `quality_learned_rules` matching the job's scope.
  Scope precedence is specific to general: client + document type, then document type, then pair, then global.
  At most `quality.max_rules_per_prompt` (30) rules.
- **Caching:** the rule text goes in the **system prompt** after the stable rules, so it stays a cacheable prefix per
  scope. Keep the order deterministic: by scope, then id.
- **Deeper changes:** `prompt_change` proposals become a **new prompt file version** (immutable files, as in
  `docs/PROMPT_VERSIONING.md`) and a candidate config.

### 7.3 Evaluation gate (`certiflow/quality/evaluate.py`; CLI `certiflow quality evaluate <proposal>`)
1. **Build a candidate config:** current settings plus the proposal (a rule activated in a temporary rules set, or a
   new prompt version in a copy of `config/agents.json` via `CERTIFLOW_SETTINGS`).
2. **Run both configs on the same case set:**
   - the golden set for the scope's pair
   - replay cases for the scope (pair / document type), up to `quality.eval_cases` (20)

   Use the existing `golden score` metrics: figure recall, identifier recall, length ratio, leftover script, open
   blockers, cost.
3. **Optional (`quality.eval_judge=true`):** a model judge compares baseline and candidate outputs against the
   approved reference per block (prompt `quality_judge/v1.md`, strongest model): which is closer to the approved
   translation, or a tie. It reports win/tie/loss counts. The judge sees the reference, so it measures closeness to
   the office's approved wording.
4. **Verdict:**
   - **`better`:** no metric worse beyond its tolerance, and either a judge win rate above `quality.min_win_rate`
     (0.55) or fewer blockers.
   - **`equal`:** within tolerances.
   - **`worse`:** otherwise.

   Show the results next to the proposal.
5. **Go live:**
   - **`better` or `equal`:** the admin can switch it live. The rule becomes `active`, or the new prompt version is
     made active in `config/agents.json`, through the Phase 5 admin settings with versioning.
   - **`worse`:** live only with an explicit override and a note.
6. **Watch and roll back:** for 30 days after going live, the dashboard compares production metrics for the scope
   before and after. One click retires the rule or reverts the prompt version (`status=rolled_back`).

**Evaluation runs cost money.** The screen shows the estimated cost before starting, from average cost per case.
Runs use the Batch API when Phase 5 added it.

---

## 8. Settings (`config/agents.json` → `quality` block)

```json
"quality": {
  "enabled": false,
  "store_text": true,
  "window_days": 90,
  "min_term_repeats": 3,
  "min_pattern_repeats": 5,
  "agent_alert_share": 0.5,
  "replay_per_month": 30,
  "eval_cases": 20,
  "eval_judge": true,
  "min_win_rate": 0.55,
  "max_rules_per_prompt": 30,
  "tolerances": {"figure_recall": 0.0, "identifier_recall": 0.0, "length_ratio": 0.05, "leftover": 0, "blockers": 0}
}
```

**New agents in `agents`:**
- `quality_classifier` (cheap model, low effort)
- `quality_summarizer` (strongest model)
- `quality_judge` (strongest model)

Each gets its own prompt file under `certiflow/agents/prompts/`.

---

## 9. API and screens

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/quality/metrics` | admin; certified translator (own jobs) | aggregated metrics with filters (from, to, pair, document_type, client, agent, prompt_version), grouped by month |
| GET | `/api/quality/corrections` | admin | list with filters; includes texts when stored |
| PATCH | `/api/quality/corrections/{id}` | admin | fix the category/severity (`classified_by=human`) or exclude |
| GET | `/api/jobs/{id}/quality` | job access | that job's metrics and corrections |
| GET | `/api/quality/proposals` · GET `/{id}` | admin | list and detail with evidence |
| POST | `/api/quality/proposals/{id}/accept` · `/reject` · PATCH (edit) | admin | decisions |
| POST | `/api/quality/proposals/{id}/evaluate` | admin | start an evaluation (returns estimated cost first with `?dry_run=1`) |
| GET | `/api/quality/evaluations/{id}` | admin | status and results |
| POST | `/api/quality/proposals/{id}/go-live` · `/rollback` | admin | activate or roll back |
| GET/PATCH | `/api/quality/rules` | admin | active learned rules; retire |
| POST | `/api/quality/analyze` | admin | run the analysis now |

**Screens** (EN and AR strings; logical Tailwind classes; `dir="auto"` on texts):
- **Quality dashboard:** the trends and breakdowns of section 5.
- **Corrections:** a list with before/after diff highlighting, filters, and fix-category / exclude actions.
- **Proposals:** cards with evidence, edit, accept, reject, evaluate, and a results panel.
- **Job page:** a "Quality" line: corrections per page and the categories, after release.

---

## 10. Implementation order (one commit each; tests after each)

1. **Settings and flag**, plus the new agent entries and prompt files (`quality_classify/v1.md`,
   `quality_propose/v1.md`, `quality_judge/v1.md`).
2. **Migration and models** (section 4).
3. **Diff and deterministic categories,** with unit tests.
4. **Capture at release,** idempotent, never failing the release. Pipeline test with the mock client and a simulated
   reviewer edit.
5. **Classification task,** with the mock client and the structured contract.
6. **Metrics API** and the **Quality dashboard** screen.
7. **Corrections list** API and screen.
8. **Miner and proposals,** with the summariser.
9. **Learned rules:** the `{learned_rules}` placeholder in new prompt versions, scope resolution, caching order.
10. **Replay cases** storage and selection, with the client opt-out.
11. **Evaluation gate:** CLI and API, judge, verdict, cost estimate.
12. **Go-live and rollback,** with the 30-day before/after comparison.
13. **Docs:** `docs/SPEC.md` (status row, section), README, developer guide; update this file with final names.

---

## 11. Tests and acceptance criteria

**Unit tests**
- **Diff:** whitespace or bidi only → `noise`; a number change → `figure`; a glossary name change → `name`; an added
  sentence → `omission`; structure → `formatting`.
- **Scope resolution and rule ordering:** most specific first; a deterministic order, so the cache prefix is stable.
- **Miner thresholds:** 2 repeats → no proposal; 3 repeats in 2 jobs → a `glossary_term` proposal with evidence.

**Pipeline and API tests** (mock client)
- **Release with reviewer edits:**
  - the corrections and metrics rows are correct
  - classification fills categories
  - re-running capture creates no duplicates
- **Capture errors** do not fail the release.
- **Learned rules in prompts:** an active rule appears in the Translator's system prompt for a job in its scope, and
  not for other pairs or document types.
- **Evaluation:**
  - a candidate that breaks figures gets the verdict `worse` (inject it via the mock)
  - an identical candidate gets `equal`
- **Access:** reviewers cannot read other people's corrections; with `store_text=false` no correction text is stored.
- **Flag off:** the existing suite passes unchanged, and no quality tables are touched.

**Acceptance criteria**
- After a month of use, the dashboard shows corrections per page and edit rate per pair and document type, with
  drill-down to examples.
- A recurring terminology correction produces a proposal. Once accepted, the next job in scope uses the preferred
  term, and the correction stops recurring.
- No rule or prompt change goes live without a recorded decision and an evaluation result, or an explicit override
  with a note.
- No correction text appears in application logs, and retention deletes correction texts and replay cases with their
  jobs.

---

## 12. Out of scope
- Automatic go-live without human approval.
- Fine-tuning models on the office's corrections.
- Measuring individual reviewers' performance. The data is about the system's output, not people. Keep reviewer ids
  for access and traceability only, with no per-reviewer rankings.

## 13. Definition of done
- [ ] All steps of section 10 merged behind `quality.enabled`.
- [ ] The existing suite passes with the flag off; new tests pass; frontend build passes.
- [ ] An end-to-end demo on the mock client: release with edits → dashboard → proposal → evaluation → go live → the
      rule is used in the next job → rollback.
- [ ] Docs updated.
- [ ] **A final report:** deviations from this design, how to enable it, the costs of classification and evaluation
      runs, and what remains.
