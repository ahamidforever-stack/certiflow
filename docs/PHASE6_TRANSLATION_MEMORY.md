# Phase 6 handover: translation memory and client terminology

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:** add a translation memory (TM) and a client termbase to CertiFlow, so approved translations are reused
instead of paid for again. This file is self-contained; `docs/SPEC.md` §12.1 is the shorter summary of the same
design.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** Phases 1–5 are done and the app is running in production. This phase adds
   a package, a migration, two pipeline steps, a few API endpoints and some screens. Everything else stays as it is.
2. **Check the current code first** (section 2). The code may have changed since this design was written. Where a
   name or path here differs from the repo, follow the repo and keep the intent of this design. Note every difference
   in your final report.
3. **Feature flag.** Build everything behind `tm.enabled` (default `false`). With the flag off, behaviour, outputs and
   all existing tests must be exactly as before.
4. **Work on a branch** (for example `feature/translation-memory`), in small commits, one per step of section 10.
   Open a PR when done.
5. **Never commit confidential files:** `assets/`, `inputs/`, `office/`, `.env`, `*.ttf`, client documents, TM
   exports. Check `git status` before every push.
6. **Run the tests after every step**, and the golden checks at the end (section 11). Report what passed, what was
   skipped and why.

---

## 1. Goal and principles

**Goal.** The office translates the same kinds of documents repeatedly: hospital forms, certificates, standard
contracts, letterheads, stamp wording. The TM should make sure that:
- text translated and approved before is reused exactly as approved, at no model cost
- text that is almost the same (only numbers, dates, IDs or names differ) is reused with the new values filled in
- similar text is translated by Claude using the approved version as a reference
- every approved job makes the memory better, and reviewer corrections take priority

**Principles**
- **The TM is not an AI agent.** It is a database plus deterministic code: fast, free to query, predictable and
  auditable. Every reused text points to the TM entry and job it came from.
- **Quality checks still run on everything.** QA (automated checks and the QA agent) checks every block, including
  TM blocks. The certified translator still reviews and approves.
- **Confidential by default.** TM entries are client data. They are scoped per client, follow the document retention
  rules, and personal data is replaced with placeholders where possible.

---

## 2. Before you start: map the current code

Read these and confirm where each part lives today. The expected locations are from the code at the time of writing.

| Concern | Expected location | What to confirm |
|---|---|---|
| Document model | `certiflow/model.py` | `Block`, `TableCell`, `HistoryEntry`, `GlossaryEntry`, `Document`; JSON schema export |
| Agent steps | `certiflow/agents/steps.py` | `translate()`, `proofread()`, `qa()`, `deterministic_qa()`, `units()`, `_src_payload()`, `_pair_payload()`, `translatable()` |
| Agent call + audit | `certiflow/agents/base.py` | `call_agent()`, `AgentContext`, `AuditLog` |
| Prompts | `certiflow/agents/prompts/<agent>/vN.md` | current active versions in `config/agents.json` |
| Pipeline | `certiflow/pipeline/job.py` | `Job.process_document()`, `n_glossary`, `n_confirm_glossary`, `n_release`, stage files `docs/<doc>.<stage>.json` |
| Token patterns | `certiflow/textdir.py`, `certiflow/qa/scan.py` | the regexes for numbers, dates, identifiers, emails, URLs (`_TOKEN_PATTERNS`, `_IDENT`, `_FIG`) |
| Settings | `certiflow/settings.py`, `config/agents.json` | `Settings`, `PipelineSettings` |
| Web DB | `certiflow/web/db.py`, `certiflow/migrations/` | current Alembic head; `Job` table; whether a `clients` table already exists |
| Web API | `certiflow/web/app.py` | auth helpers (`current_user`, `csrf`), job access (`_job_for`), admin routes from Phase 5 |
| Review editor (Phase 4) | `web/src/pages/` (e.g. `Review.tsx`) and its API | how blocks are rendered, edited and saved (`<doc>.reviewed.json`?), where history is written |
| Admin screens (Phase 5) | `web/src/pages/admin/*` | layout and patterns to reuse for the TM and Terms screens |
| i18n | `web/src/i18n.tsx` | add EN and AR strings for every new label |
| Golden tools | `certiflow/golden.py` | `import_docx()`, `compare()`, the `golden run` and `golden score` commands |

**Expected results:**
- `pytest -q` passes before you change anything; record the count.
- `cd web && npm run build` passes.

---

## 3. What gets stored

### 3.1 Segments (`certiflow/tm/segment.py`)
A **segment** is one translatable unit of the document model:

| Source of the segment | `segment_type` |
|---|---|
| Heading block text | `heading` |
| Paragraph / signature line | `paragraph` |
| Numbered item text **without** its label | `numbered_item` |
| Bullet text | `paragraph` |
| Each table cell (kv label and value separately; rich cells per inner block) | `label` for kv label cells, `cell` for all other cells |
| Note text (stamp, seal, signature, photo descriptions) | `note` |

**Never stored:** `unreadable` blocks, `page_break`, blocks with `multilingual_duplicate=true`, empty text.

```python
@dataclass
class Segment:
    block_id: str
    row: int | None          # table cell position, else None
    col: int | None
    segment_type: str        # heading | paragraph | numbered_item | label | cell | note
    source_text: str
    target_text: str         # empty at lookup time; the approved text at update time

def segments(doc: Document) -> list[Segment]: ...
```

**Long paragraphs:** whole paragraphs by default. A setting `tm.sentence_split` (default `false`) may later split
paragraphs into sentences; keep the interface ready, don't implement the split now.

### 3.2 Normalisation and placeholders (`certiflow/tm/normalize.py`)

```python
def normalize(text: str, lang: str) -> str: ...
def to_template(text: str, lang: str, names: list[str]) -> tuple[str, list[Placeholder]]: ...
def fill_template(template: str, values: list[Placeholder]) -> str: ...
def source_hash(normalized: str) -> str: ...      # sha256 hex of the normalised text

@dataclass
class Placeholder:
    key: str        # "N1", "D1", "ID1", "E1", "U1", "NAME1"
    value: str      # the exact original text
```

**`normalize()` steps, in order:**
1. Unicode NFKC.
2. Remove bidi marks and isolates (LRM, RLM, LRI, RLI, FSI, PDI, LRE, RLE, PDF, LRO, RLO).
3. Unify quotes (`“ ” « » „ ‘ ’` → `"` or `'`) and dashes (`– — −` → `-`).
4. Collapse whitespace; strip.
5. Case-fold Latin, Cyrillic and Greek.
6. **Arabic-script languages** (ar, fa, ur): remove tatweel (U+0640) and harakat (U+064B–U+065F, U+0670); normalise
   alef forms (أ إ آ ٱ → ا), alef maqsura (ى → ي), teh marbuta (ة → ه), and Persian/Urdu variants (ک → ك, ی → ي) for
   matching only.
7. Convert Eastern Arabic and Persian digits to ASCII digits.
8. **Hebrew:** remove niqqud (U+0591–U+05C7).

The normalised text is for **matching only**; it is never shown or rendered.

**`to_template()`:** replace tokens with numbered placeholders, in reading order, using the existing token regexes
(do not write new ones; import them from `textdir`/`qa.scan` and keep a single source of truth):

| Token | Key |
|---|---|
| email | `{E1}` … |
| URL | `{U1}` … |
| date | `{D1}` … |
| identifier (letters + digits, codes, references) | `{ID1}` … |
| number (incl. amounts, percentages) | `{N1}` … |
| a name from the job's confirmed glossary (kind name, organisation, place); longest first | `{NAME1}` … |

The source template is normalised after the replacement (so `normalize(to_template(...))` is the matching key).

**Target template at save time:**
- Find the same values in the approved target text and replace them with the same keys.
- Numbers and IDs must appear verbatim in the target (CertiFlow keeps identifiers as written).
- Names appear as their glossary **target** rendering; look up the target form of each `{NAMEk}` in the glossary.
- If any source placeholder cannot be found in the target, store the entry **without** a template (exact-text reuse
  only).

**`fill_template()`:** replace each key with this document's value: numbers and IDs copied exactly, names as the job
glossary's target form. If a name has no glossary target, the match is downgraded to `fuzzy`.

### 3.3 Personal data
- Placeholders keep IDs, numbers, dates, emails and glossary names out of the reusable template.
- **Personal-looking leftovers:** a segment whose source still contains tokens that look personal after templating
  (capitalised name-like sequences not in the glossary, or anything the existing leftover-script scan flags) is
  marked `personal=true`. It is stored **client-scoped only** and never shared across clients.
- **`tm.store_raw_text=false`:** for `personal=true` entries, store only `source_norm`, `source_hash` and the
  templates, not the raw source and target texts.

---

## 4. Data model (PostgreSQL; Alembic migration)

Create one migration on top of the current head. If a `clients` table already exists (Phase 5), reuse it; add only
what is missing.

| Table | Columns |
|---|---|
| `clients` | `id` serial PK, `name` text unique, `active` bool default true, `created_at` |
| `jobs` (alter) | `client_id` int FK → clients, nullable, indexed |
| `tm_entries` | `id` bigserial PK; `client_id` FK nullable (null = shared); `source_lang`, `target_lang` varchar(10); `segment_type` varchar(20); `source_text` text null; `target_text` text null; `source_norm` text; `source_hash` char(64); `source_template` text null; `target_template` text null; `placeholder_keys` JSON (list of keys); `personal` bool; `document_type` varchar(100) null; `created_from_job` FK jobs null; `created_by` FK users null; `created_at`, `last_used_at` timestamptz; `use_count` int default 0; `status` varchar(10) (`active`/`retired`); `quality` varchar(10) (`approved`/`corrected`); `replaces_entry` FK tm_entries null |
| `tm_usage` | `id` bigserial; `job_id` FK; `doc_key` varchar(10); `block_id` varchar(40); `row`, `col` int null; `entry_id` FK; `match_kind` varchar(12); `score` real; `accepted` bool null; `edited` bool null; `created_at` |
| `term_entries` | `id` bigserial; `client_id` FK null; `source_lang`, `target_lang`; `source_term`, `target_term` text; `kind` varchar(20); `note` text null; `created_from_job` FK null; `confirmed_by` FK users null; `created_at`; `status` (`active`/`retired`) |

**Indexes**
- `tm_entries`: unique `(coalesce(client_id, 0), source_lang, target_lang, segment_type, source_hash)` where
  `status='active'`. Also `(source_lang, target_lang, client_id)`.
- **PostgreSQL only:** `CREATE EXTENSION IF NOT EXISTS pg_trgm;` and a GIN index
  `gin (source_norm gin_trgm_ops)`.
- `term_entries`: unique `(coalesce(client_id, 0), source_lang, target_lang, lower(source_term))` where
  `status='active'`.

**SQLite (dev/tests):** no `pg_trgm`. The store falls back to Python matching (section 5.3). The migration must run
on both; guard the extension and GIN index with `if op.get_bind().dialect.name == "postgresql"`.

---

## 5. Lookup (`certiflow/tm/store.py`, `certiflow/tm/lookup.py`)

### 5.1 Match kinds

| Kind | Rule | Effect |
|---|---|---|
| `exact` | same pair, same `segment_type` family, same `source_hash` of the **raw normalised** text (no templating), client entry or shared entry | Reuse `target_text` exactly |
| `placeholder` | same normalised **template**; values differ; entry has a `target_template`; every `{NAMEk}` has a glossary target | `fill_template(target_template, this document's values)` |
| `fuzzy` | trigram similarity of normalised templates ≥ `tm.fuzzy_min` (0.75); up to `tm.fuzzy_candidates` (3) | The candidates go to the Translator as references |
| `none` | nothing found | Normal translation |

**Segment-type families** (what may match what): `label` ↔ `label`; `note` ↔ `note`; `heading` ↔ `heading`;
`paragraph`, `numbered_item`, `cell` ↔ each other.

**Short-segment rule:** a segment of ≤ `tm.min_words_auto` (3) words is used as `exact`/`placeholder` only within
the **same** `segment_type`; otherwise it is demoted to `fuzzy`. This stops "Total" or "Name" from being reused out of
context.

### 5.2 Ranking (best first)
1. Same client before shared (`client_id IS NULL`).
2. Higher score (`exact` = 1.0, `placeholder` = 0.99, `fuzzy` = trigram similarity).
3. `quality='corrected'` before `approved`.
4. Lower correction rate: `edited` / uses in `tm_usage`, over the last 90 days.
5. More recent `last_used_at`, then higher `use_count`.

Only `status='active'` entries match. Shared entries are used only when `tm.share_across_clients=true`, and only if
`personal=false`.

### 5.3 Store interface

```python
class TMStore:
    def __init__(self, session_factory, dialect: str): ...
    def lookup(self, seg: Segment, src: str, tgt: str, client_id: int | None,
               names: list[GlossaryEntry]) -> Match: ...
    def lookup_many(self, segs: list[Segment], ...) -> list[Match]: ...     # one round trip per kind where possible
    def upsert(self, entries: list[NewEntry]) -> list[int]: ...
    def retire(self, entry_id: int, by_user: int, reason: str) -> None: ...
    def record_usage(self, rows: list[UsageRow]) -> None: ...
    def search(self, src, tgt, client_id, q, status, limit, offset) -> list[Entry]: ...

@dataclass
class Match:
    kind: str                       # exact | placeholder | fuzzy | none
    entry_id: int | None
    score: float
    target_text: str | None         # for exact/placeholder
    candidates: list[Candidate]     # for fuzzy: (entry_id, score, source_text, target_text)
```

**Matching implementation**

| Backend | How |
|---|---|
| PostgreSQL | `exact` and `placeholder` via indexed equality; `fuzzy` via `similarity(source_norm, :q) >= :min` with the `%` operator and `ORDER BY similarity DESC LIMIT k`, filtered by pair, segment family and client scope |
| SQLite | Equality as above; `fuzzy` by loading candidates for the pair/family/client (cap 5,000, most recent first), pre-filtering by shared character trigrams, then `difflib.SequenceMatcher(None, a, b).ratio()` |

The `fuzzy` scores of both backends need only be comparable to `fuzzy_min` (they approximate each other); tests
use SQLite.

### 5.4 `tm_lookup()` pipeline step

```python
def tm_lookup(ctx: AgentContext, doc: Document, store: TMStore, client_id: int | None) -> TMStats: ...
```

For every segment of `translatable(doc)`:

1. Call `lookup`.
2. **`exact` / `placeholder`:**
   - Set the block's `translated_text`, or the cell's `translated_text`, or the rich-cell inner block's text.
   - Set `tm_match = {kind, entry_id, score}`.
   - Append `HistoryEntry(actor="tm", field=..., new=..., reason=f"translation memory {kind} #{entry_id}")`.
   - Set `status` to `translated`.
3. **`fuzzy`:** set `tm_match = {kind: "fuzzy", entry_id: best, score}` and `tm_candidates = [ids]`. The texts
   are fetched again when building the Translator payload, so they are not stored in the model.
4. **Tables:** a block counts as fully matched only when **all** its cells are `exact`/`placeholder`. Otherwise
   the block goes to the Translator with the matched cells **pre-filled**; the Translator must return those cells
   unchanged.
5. **Return** `TMStats{segments, exact, placeholder, fuzzy, none}` and write it to the audit log as
   `{"kind": "tm_lookup", ...counts}`. No text goes into the audit log.

---

## 6. Pipeline integration (`certiflow/pipeline/job.py`, `certiflow/agents/steps.py`)

### 6.1 Where the new steps go
```
intake_all → glossary (pre-filled from termbase) → confirm_glossary → process_all:
    per document:  [tm_lookup] → translate → proofread → qa → fix loop → format
→ review → release → [tm_update]
```

**`tm_lookup`**
- Runs in `process_document()` before `translate`, only when `tm.enabled`.
- Writes stage file `docs/<doc>.tm.json` and skips if it exists (resumable like the other stages).
- `translate` then reads from the `.tm` stage instead of `.intake`.
- **The client id comes from `job.json`:** store `client_id` there at `Job.create` (add the parameter). The web app
  passes it from the new-job form.

**`tm_update`**
- Runs in `n_release()` after **all** packages built and verified, only when `tm.enabled`.
- A failure here must **not** fail the release: log it, record an audit event, and show a warning on the job page.

### 6.2 Translator (`translate()`)
- **Skip** blocks whose `tm_match.kind` is `exact` or `placeholder`, except when they appear in `fix_requests`: a TM
  block that failed QA is translated normally, and its `tm_match` is cleared.
- **Fuzzy references in the payload:** each block with a fuzzy match gets
  `"tm_references": [{"source": ..., "target": ..., "score": 0.87}, ...]`. Use the approved raw texts when stored;
  otherwise fill the templates with this document's values.
- **Pre-filled cells:** in table blocks, matched cells are sent as `"fixed_cells": [[row, col, text], ...]`. The
  Translator must return them unchanged. After the call, enforce it in code: overwrite with the TM text if changed,
  and add a minor flag `tm_cell_changed`.
- **Prompt:** create `translator/v2.md`, a copy of the active version plus this paragraph. Do not edit the old
  version.
  > Some blocks carry `tm_references`: approved translations of similar text, written by this office. Follow their
  > terminology, phrasing and conventions wherever the meaning is the same. Never copy a part whose meaning differs
  > from the new source. Cells listed in `fixed_cells` are already approved: return them exactly as given.
- **Switch to v2** in `config/agents.json` only when `tm.enabled`. Simplest: select the prompt version in code when TM
  is on, or document a config change.

### 6.3 Proofreader
- TM blocks are sent with `"from_memory": true`.
- **Prompt `proofreader/v2.md`:** add "Blocks marked `from_memory` are this office's approved wording. Change them
  only for a real error in this context (wrong number, wrong name, meaning that does not fit this document), never
  for style."
- **`tm.proofread_exact`** (default `true`): when `false`, `exact` blocks are left out of the Proofreader payload.

### 6.4 QA
- Unchanged: automated checks and the QA agent check **every** block, including TM blocks.
- **A TM block with a blocker:** clear its `tm_match`, so the fix loop sends it to the Translator, and record
  `tm_usage.accepted=false` for that entry.

### 6.5 Glossary and termbase (`certiflow/tm/termbase.py`)
- **Before the Glossary agent** (`n_glossary`), load active `term_entries` for the pair: client and shared. Add them
  to the proposed glossary as `confirmed=True` with a note "from termbase". The Glossary agent receives them as the
  existing glossary (it already supports this) and proposes only new items.
- **The confirmation screen** shows termbase items as already confirmed but still editable. If the user edits one,
  the new value is used for this job and written back at release with the editor as `confirmed_by`. The old term is
  retired.
- **At release** (`tm_update`): confirmed glossary items that are new or changed become or update `term_entries` for
  the job's client.

### 6.6 `tm_update()` at release (`certiflow/tm/update.py`)

```python
def tm_update(doc: Document, store: TMStore, *, job_id: str, client_id: int | None,
              approver_id: int, glossary: list[GlossaryEntry], document_type: str | None) -> UpdateStats: ...
```

**Source of truth:** the **released** model, i.e. `reviewed` if it exists, else `formatted`.

For each segment with non-empty source and target text:
- **No `tm_match`, or `fuzzy`:** a new entry, `quality='approved'`. If a reviewer edited this block in Phase 4 (a
  `HistoryEntry` from a user after the last agent entry), use `quality='corrected'`.
- **`exact` / `placeholder`, final text unchanged:** `use_count += 1`, `last_used_at = now`;
  `tm_usage.accepted=true`.
- **`exact` / `placeholder`, edited by a reviewer:** a new entry with `quality='corrected'` and
  `replaces_entry = old id`. The old entry gets `status='retired'`. `tm_usage.edited=true`.

**Then:**
- Write the usage rows; count `UpdateStats{created, refreshed, corrected, retired}`; audit event `tm_update` with
  counts.
- **Idempotent:** running `tm_update` twice for the same job must not create duplicates. Upsert on the unique key,
  and skip when `tm_usage` already has rows for this job with `accepted` set.

---

## 7. Document model changes (`certiflow/model.py`)

```python
class TMMatch(_Base):
    kind: Literal["exact", "placeholder", "fuzzy"]
    entry_id: int
    score: float

class Block(...):            # add
    tm_match: Optional[TMMatch] = None
    tm_candidates: list[int] = Field(default_factory=list)

class TableCell(...):        # add
    tm_match: Optional[TMMatch] = None
```

**Related updates**
- Regenerate `docs/document.schema.json` (`certiflow schema docs/document.schema.json`).
- `golden.compare()` / `signature()` work on the `.docx`, so they are unaffected. Check that `import_docx()` ignores
  the new fields.
- Old stage files without these fields must still load (defaults).

---

## 8. Settings (`config/agents.json`, `certiflow/settings.py`)

```json
"tm": {
  "enabled": false,
  "fuzzy_min": 0.75,
  "fuzzy_candidates": 3,
  "min_words_auto": 3,
  "sentence_split": false,
  "proofread_exact": true,
  "share_across_clients": false,
  "store_raw_text": true,
  "import_min_confidence": 0.9,
  "translator_prompt_version": "v2",
  "proofreader_prompt_version": "v2"
}
```

Add a `TMSettings` model with these defaults, and `Settings.tm: TMSettings = Field(default_factory=TMSettings)`.

**Retention:** entries follow the document retention policy from Phase 5. Retention deletes entries whose
`last_used_at` is older than the policy.

---

## 9. API and screens

### 9.1 API (FastAPI, `certiflow/web/app.py` or a new router `certiflow/web/tm_api.py`)
All mutations need the existing CSRF header; reuse `current_user` and `csrf`.

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/clients` | user | active clients (id, name) |
| POST | `/api/clients` | admin | create `{name}` |
| PATCH | `/api/clients/{id}` | admin | rename / deactivate |
| POST | `/api/jobs` (change) | as today | new optional form field `client_id` (validate it exists and is active) |
| GET | `/api/jobs/{id}` (change) | as today | add `tm: {segments, exact, placeholder, fuzzy, none, est_cost_saved_usd}` when available |
| GET | `/api/jobs/{id}/documents/{doc}/tm/{entry_id}` | job access | the approved source/target of an entry used in this job (for the review tooltip) |
| POST | `/api/jobs/{id}/documents/{doc}/blocks/{block}/tm-wrong` | certified translator, admin | mark the block's TM entry wrong: retire the entry, clear the block's `tm_match`, re-run the Translator on that block (reuse the Phase 4 re-run endpoint if it exists) |
| GET | `/api/tm/entries` | certified translator, admin | search: `source_lang`, `target_lang`, `client_id`, `q`, `status`, `limit`, `offset` |
| PATCH | `/api/tm/entries/{id}` | admin | edit `target_text` (creates a corrected entry and retires the old one, never an in-place change) |
| POST | `/api/tm/entries/{id}/retire` | admin | retire |
| GET | `/api/tm/entries/{id}/usage` | admin | jobs where used |
| GET | `/api/tm/export.tmx` | admin | TMX 1.4b export, filtered by pair/client |
| POST | `/api/tm/import` | admin | TMX import (multipart), with a `client_id`; returns counts and a report |
| GET/POST/PATCH | `/api/terms…` | as for TM | termbase search/edit/retire; CSV and TBX export |

**Access rules**
- TM and term data are visible to certified translators and admins only, never to reviewers unless Phase 5 rules
  say otherwise.
- Client scoping follows the Phase 5 per-client access groups if they exist.

### 9.2 Screens (React, `web/src`)
- **New job:** an optional **Client** select (searchable) with recent clients first. Stored on the job.
- **Review editor (Phase 4):**
  - a badge per block or cell: *Memory: exact*, *Memory: filled* (placeholder), *Memory: adapted 87 %* (fuzzy) or
    *New translation*
  - the badge tooltip shows the approved source and target, with job id and date (endpoint above)
  - a filter to show only new translations, which helps the reviewer focus
  - a **"Memory entry is wrong"** action on TM blocks (endpoint above)
- **Job page:** a "Translation memory" line: `exact 41 · filled 12 · adapted 9 · new 30 · est. saved $0.84`.
- **Admin, Translation memory:**
  - a table with filters (pair, client, text, status)
  - open an entry: source, target, quality, uses, last used, the jobs where used
  - edit (creates a corrected version), retire, TMX export and import
- **Admin, Terminology:** the same patterns for `term_entries`, with CSV/TBX export.
- **Strings:** add every new string to `i18n.tsx` in **English and Arabic**. Use logical Tailwind classes only, and
  `dir="auto"` on any source or target text.

---

## 10. Implementation order (one commit each; run tests after each)

1. **Settings and flag:** `TMSettings`, config block, defaults off. *Test:* settings load; nothing else changes.
2. **Normalisation and placeholders:** `normalize`, `to_template`, `fill_template`, `source_hash`, with unit tests
   (section 11).
3. **Segments:** `segments(doc)`, with unit tests on the sample models and golden-imported models.
4. **Migration and models:** the tables in section 4, with SQLAlchemy models. *Test:* upgrade on SQLite and
   PostgreSQL; `alembic check` clean.
5. **Store:** `TMStore` with both backends; `upsert`, `lookup` (all kinds), ranking, retire, usage, search. Unit
   tests on SQLite.
6. **Pipeline lookup:** `tm_lookup` step and stage file; Translator skip, fuzzy references and fixed cells;
   `translator/v2.md`; Proofreader `from_memory`, `proofreader/v2.md`; QA clearing on blockers. Pipeline tests
   with the mock client.
7. **Pipeline update:** `tm_update` at release, idempotent; termbase preload in `n_glossary`; term write-back.
   Pipeline tests.
8. **Client on jobs:** `clients` table and API, `client_id` on job create and in `job.json`, New-job select.
9. **Review integration:** badges, tooltip endpoint, filter, "Memory entry is wrong".
10. **Admin screens:** TM and Terminology, with TMX/CSV/TBX export and TMX import.
11. **Archive import** (section 12): CLI `certiflow tm import`.
12. **Reporting:** the job page TM line; monthly stats in the Phase 5 cost dashboard (hit rate by kind, estimated
    savings).
13. **Docs:**
    - update `docs/SPEC.md`: status table row → ✅, §12.1 → "implemented", note any deviations
    - update the README and the developer guide
    - update this file with the final names

---

## 11. Tests and acceptance criteria

### 11.1 Unit tests (`tests/test_tm_*.py`)
- **`normalize`:**
  - bidi marks removed
  - Arabic alef/teh marbuta/harakat/tatweel normalised
  - Eastern Arabic digits → ASCII
  - Latin case-folded
  - two visually identical texts give the same hash
- **`to_template` / `fill_template`:**
  - `"Passport No. P1234567, issued 14/03/2019"` → `"passport no. {ID1}, issued {D1}"`; round trip with other values
    gives the exact expected text
  - glossary names become `{NAME1}` and are filled with the target rendering
  - a target missing a source placeholder gives an entry without a template
- **Segments:** kv labels → `label`; numbered-item labels excluded; unreadable and duplicates excluded; rich cells
  per inner block.
- **Store:**
  - all four match kinds
  - the short-segment rule (a `label` "Total" does not auto-match a `paragraph` "Total")
  - client scoping, and the shared flag with `personal`
  - ranking: corrected beats approved, client beats shared
  - retired entries are never matched
  - idempotent upsert

### 11.2 Pipeline tests (mock client, `tests/test_tm_pipeline.py`)
1. **Second job, same document:** with TM on, run a job and release it; run the same source again for the same
   client. **No Translator call** contains the blocks matched as exact; the released docx is identical to the first.
2. **Same document, a different number:** matched as `placeholder`; the new number is in the output; QA passes.
3. **Similar paragraph:** the Translator payload carries `tm_references` with the approved text.
4. **TM block that fails QA:** inject a figure mismatch in a TM entry. QA blocker → the fix loop sends the block to
   the Translator → `tm_usage.accepted=false`.
5. **Reviewer correction:** edit a TM block in review, then release. A `corrected` entry exists, the old one is
   `retired`, and a third job uses the corrected text.
6. **Idempotency:** releasing twice (crash and resume) creates no duplicate entries.
7. **Flag off:** with `tm.enabled=false` the full existing suite passes unchanged, with no TM tables touched.
8. **Termbase:** confirmed glossary terms of job 1 are pre-confirmed in job 2 for the same client, not for another
   client.

### 11.3 Golden checks (with the office files)
- `certiflow golden run` stays **identical** with TM on and off; the TM must not change approved output.
- `certiflow golden score`, with TM on after importing the golden cases' own approved files: scores not lower than
  with TM off. The cost on a repeated case is lower.

### 11.4 Acceptance criteria
- On a repeated document type, the Translator cost of the second job drops roughly by the share of matched segments.
  The job page shows the counts and the estimated saving.
- No released text differs from its TM entry except in placeholder values or by a reviewer's edit.
- TMX export → import into an empty database round-trips the entries for a pair.
- **No TM text in application logs.** Audit events hold counts and entry ids only.
- **Security:** reviewers cannot read TM or term endpoints; client-scoped entries never appear in another client's
  job; deleting a client deletes its entries.

---

## 12. Archive import (`certiflow/tm/importer.py`, CLI `certiflow tm import <folder> --pair en-ar --client <name>`)

**Folder layout:** one sub-folder per case, holding `approved.docx` and `source.*` (pdf, docx or images). This is the
same layout as the golden set, so `inputs/golden_set/<pair>/<case>/` works as is.

**Steps**
1. **Approved side:** `golden.import_docx()` turns the approved translation into blocks.
2. **Source side:** the normal Intake (OCR + vision) turns the source into blocks.
3. **Deterministic alignment:**
   - walk both lists in order, matching block types and table shapes
   - confirm pairs by shared figures and identifiers (the `qa.scan` figure extraction)
   - pairs with ≥ 1 shared figure, or a type and position match where both have none, get confidence 0.95
4. **Model alignment for the rest:** one call per document with a new prompt `tm_align/v1.md` (cheapest model in
   config). The input is the two lists of unaligned blocks (id, type, text); the output contract is
   `AlignOut{pairs: [{source_id, target_id, confidence}]}`.
5. **Store and report:**
   - pairs with confidence ≥ `tm.import_min_confidence` are stored (`quality='approved'`, `created_from_job=null`,
     `document_type` from the folder or a flag)
   - everything else goes to `import_report.json` for a person to check
6. **Dry run:** `--dry-run` prints counts and writes the report without storing.

**Test:** importing the three golden cases yields entries, and a re-run of a golden case with TM on matches a large
share of its segments.

---

## 13. Out of scope
- Semantic search with embeddings: it would need an extra embedding provider, and trigram matching covers form and
  legal reuse.
- Fine-tuning a model on the office's translations.
- Automatic sharing of client data between clients.
- Sentence-level splitting (the interface is prepared, not implemented).

---

## 14. Definition of done
- [ ] All steps of section 10 merged, behind `tm.enabled`.
- [ ] Tests: the existing suite passes with TM off; new TM tests pass; frontend build passes.
- [ ] Golden run identical with TM on and off; golden score not lower with TM on.
- [ ] Migration runs on PostgreSQL and SQLite; `alembic check` clean.
- [ ] EN and AR strings for every new screen; RTL checked in the browser.
- [ ] `docs/SPEC.md`, the README and the developer guide updated.
- [ ] **A final report:**
  - what was built
  - deviations from this design and why
  - how to enable it (flag, import)
  - measured hit rates and savings on the golden set
  - what remains
