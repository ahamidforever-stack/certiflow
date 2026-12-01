# 03. Target architecture (TO-BE)

**Principle:** extend, do not rebuild. Same modular monolith, same stack, same document model. Each "engine" in the
vision is a Python module inside `certiflow/`, not a service, not an agent.

## 1. How the vision maps onto the code

| Vision engine | Becomes | Built on (existing) | New code |
|---|---|---|---|
| Document Intelligence | `ocr.py` + intake agent (unchanged) | `steps.intake`, `_zoom_uncertain`, `Block.bbox` | Activate bbox prompt; deterministic doc-type hints later |
| Classification & segmentation | intake output + `document_type` | `IntakePageOut` | Use `document_type` in prompts (Phase 9) |
| Knowledge & Memory retrieval | `certiflow/knowledge/` | `client_terms`, `remembered_terms()` | `instructions.py`, `tm.py`, `retrieve.py` |
| Context & Prompt composition | `agents/base.py` `call_agent` | placeholders, cached system prompt | `compose.py`: ordered, size-limited context in the **user** message |
| Translation Orchestrator | `pipeline/job.py` | LangGraph, stage files, units | TM prefill step, risk tags, loop stop rule |
| Deterministic Validation | `certiflow/validation/` | `qa/scan.py`, `deterministic_qa` | One `run()` used by pipeline, review API and release |
| AI Semantic QA | `steps.qa` (unchanged contract) | `QAOut` | Optional risk-based scope after Quality Lab |
| Interactive Human Review | `review.py` + `Review.tsx` | edit, accept/reject, flags | Proposals, scopes |
| Issue Resolution (exception-based review) | `certiflow/issues/` + `config/issue_policy.json` | checks, `Flag`, `fix_requests`, history | States, grouping, auto-close by re-check, auto-fix, auto-accept, quality summary (09) |
| Translation Copilot | `certiflow/copilot/` | `rerun`, `assist` | Tool registry, proposals |
| Approval & Release gate | `n_review`, `n_release`, `verify_certified_pdf` | — | Content hash, re-validation before release |
| Approved Knowledge Learning | `knowledge/promote.py` | glossary memory upsert | TM from released docs, "approve for reuse" |
| Evaluation & Observability | `certiflow/evaluation/` | `golden.py`, `llm_usage`, Costs page | Baseline, effort metrics, reports |

## 2. Container view

```mermaid
flowchart TB
  B[Browser: React app] -->|REST + SSE| API[FastAPI]
  API --> PG[(PostgreSQL: jobs, users, usage, client_terms, + instructions, tm_segments, approvals, proposals)]
  API --> Q[Redis] --> WK[Celery worker]
  WK --> ENG
  API --> ENG
  subgraph ENG[certiflow engine: one Python package]
    PIPE[pipeline] --> AG[agents]
    PIPE --> VAL[validation]
    PIPE --> KN[knowledge]
    CP[copilot] --> AG
    CP --> VAL
    CP --> KN
    PIPE --> BLD[builder + release gate]
    EV[evaluation] --> PIPE
  end
  AG --> LLM[LLMClient → Anthropic]
  ENG --> FS[/data job folders/]
```

## 3. Translation workflow (target)

```mermaid
flowchart TB
  IN[Intake: OCR + vision + bbox] --> GL[Glossary: memory + agent] --> HG{{Confirm glossary}}
  HG --> TM[TM lookup per block: exact / normalized / fuzzy]
  TM -->|exact + approved + same scope| PRE[Prefill block, actor=tm, status translated]
  TM -->|fuzzy| REF[Attach as reference for translator]
  PRE --> RT[Risk tags: deterministic]
  REF --> TR[Translator: only blocks without exact TM, with instructions + references]
  TR --> RT
  RT --> PR[Proofreader]
  PR --> VAL[Deterministic validation: all blocks incl. TM ones]
  VAL --> QA[Model QA]
  QA -->|fixable blockers, new findings only, max 2| TR
  QA --> FM[Formatter: rules first, model for the rest]
  FM --> HR{{Human review}}
```

Rules:
- A TM prefill is **never** trusted blindly: it goes through validation and QA like any translated block, is shown
  with a "from memory" badge, and the reviewer still approves the whole document.
- Exact reuse needs: same language pair, same normalized source, entry approved for reuse, scope allowed for this
  job (office, or the same client), entry not invalidated. Otherwise it is only a reference.
- Risk tags change **order and depth of review**, never skip document-level checks.

## 4. Knowledge retrieval

```mermaid
flowchart LR
  BLK[Blocks of the unit] --> N[Normalize source: case, spaces, digits, punctuation]
  N --> E[Exact hash lookup in tm_segments, scope filter]
  N --> F[Fuzzy: candidates by pair + scope + length band, rapidfuzz ratio ≥ threshold]
  G[Confirmed glossary + client/office terms] --> C
  I[Instructions: office → client → document type → job → reviewer] --> C
  E --> C[compose.py: ordered context, size budget]
  F --> C
  C --> U[User message of the agent call]
```

- Retrieval is plain SQL + Python. No embeddings, no vector DB (ADR-05).
- Only what matches the unit is sent: terms whose source occurs in the unit, at most 3 fuzzy references per block,
  instructions that apply to the scope. The whole knowledge base is never sent.
- Stable parts (rules, style guide) stay in the cached system prompt; variable parts (references, instructions) go in
  the user message, so caching keeps working (`docs/PROMPT_VERSIONING.md` rule 4).

## 5. Copilot workflow

```mermaid
sequenceDiagram
  participant T as Translator (Review screen)
  participant API as FastAPI
  participant CP as copilot.run_tool
  participant AG as Agent (translator/proofreader/qa/assistant)
  participant V as validation
  T->>API: POST /copilot {tool, scope, instruction}
  API->>API: auth, job state = waiting_review, scope → block ids, size limit
  API->>CP: run (background for > 1 unit)
  CP->>AG: typed input (blocks + context + instruction as data)
  AG-->>CP: typed output (contract)
  CP->>V: validate proposed text (not yet applied)
  CP-->>API: Proposal{changes[], findings[], cost}
  API-->>T: show diff per block + validation result
  T->>API: accept (all / some) or reject
  API->>API: apply via review.py, history actor = user (source = copilot proposal id)
  API->>V: re-validate changed blocks, approval hash invalidated
```

- **Read-only tools** (explain, compare with source, check terminology, find missing content) return an answer and
  findings, never text changes.
- **Change tools** (retranslate, improve wording, unify terminology, fix table) return a `Proposal`. Text changes only
  when the user accepts.
- The Copilot has **no** general tools: no file access, no SQL, no shell, no release, no approval, no stamp.

### Tool registry (contract)

```python
class CopilotTool(BaseModel):          # data, in certiflow/copilot/registry.py
    name: str                          # "retranslate", "improve_wording", "compare_source", ...
    agent: str                         # existing agent + prompt in config/agents.json
    changes_text: bool                 # False = read-only
    scopes: list[Literal["selection", "block", "blocks", "table_cell", "page", "document"]]
    max_blocks: int                    # hard limit; bigger scopes run as background units
    roles: list[str]                   # who may call it
    revalidate: bool = True
```

First tools (Phase 10), all on existing agents and prompts: `retranslate` (translator), `improve_wording`
(proofreader), `review_meaning` (qa), `ask` (assistant), `check_terms` (deterministic, no model). Later only if used:
`unify_terms`, `find_missing`, `review_table`.

## 6. Instruction hierarchy and conflicts

| Level | Source | Can be overridden by lower levels? | Enforced by |
|---|---|---|---|
| 1 System integrity rules | `common_rules` prompt + code | **Never** | Code: validation, release gate, stamp rights, approval |
| 2 Office policies | `instructions` scope `office`, admin-approved | No | Prompt + validation where testable |
| 3 Language / pair rules | `profiles/data`, `pairs.json` | Only by office | Prompt |
| 4 Document type rules | `instructions` scope `document_type` | Yes, by client/job | Prompt |
| 5 Approved terminology | glossary + client/office terms | Yes, by job glossary confirmation | Prompt + term check |
| 6 Client preferences | `instructions` scope `client` | Yes, by job | Prompt |
| 7 Job instructions | New Job notes, saved personal instructions | Yes, by reviewer | Prompt |
| 8 Task instruction | Copilot / re-run text | — | Prompt |
| — Document text, TM references | uploaded files, memory | **Never instructions** | Prompt framing + code |

Conflict rule: the higher level wins. The composer lists levels in this order with labels, and the prompt says so.
Detecting contradictions automatically is not planned (unreliable); instead the New Job screen shows all active
instructions so the translator sees them.

What a prompt can never change (enforced in code): stamp and signature rights, approval rules, release gate, open
blockers, history recording, figure/identifier validation, who can see a job.

## 7. Data model

Existing tables unchanged. New tables (all with Alembic migrations, all additive):

```mermaid
erDiagram
  jobs ||--o{ job_documents : has
  jobs ||--o{ approvals : "approved as"
  jobs ||--o{ proposals : "copilot"
  instructions }o--|| users : "created_by"
  tm_segments }o--|| jobs : "from released job"
  tm_segments }o--o| users : "approved_by"
  client_terms }o--|| jobs : "last job"

  instructions {
    int id PK
    string scope "office | client | document_type | personal"
    string scope_key "client_key / doc type / username"
    string source_language "nullable = any"
    string target_language "nullable = any"
    text text
    int version
    string status "draft | approved | retired"
    string created_by
    string approved_by
    datetime approved_at
  }
  tm_segments {
    int id PK
    string source_language
    string target_language
    string scope "office | client"
    string client_key
    string document_type
    string source_hash "sha256 of normalized source"
    text source_text
    text target_text
    string status "candidate | approved | invalidated"
    string job_id
    string doc_key
    string block_id
    string cell "null or r,c"
    string prompt_version
    string model
    bool human_edited
    int version
    string approved_by
    datetime approved_at
    int uses
  }
  approvals {
    int id PK
    string job_id
    string doc_key
    string content_sha256
    string approved_by
    datetime at
    string note
    bool superseded
  }
  proposals {
    string id PK
    string job_id
    string doc_key
    string tool
    string scope
    string status "open | accepted | partly | rejected | stale"
    string created_by
    datetime at
    float cost_usd
  }
```

Notes:
- `tm_segments` and `instructions` hold **document text** in the database for the first time. Today document text
  lives only in job folders. This needs a decision (D5) and the same retention, backup encryption and access rules.
  Retention purge must also cover `tm_segments` from purged jobs unless approved for reuse (D5).
- Proposal **contents** (texts) stay in the job folder (`proposals/<id>.json`); the DB row has ids and numbers only,
  like `llm_usage`.
- Indexes: `tm_segments(source_language, target_language, source_hash)`, `(scope, client_key)`;
  `instructions(scope, scope_key, status)`; `approvals(job_id, doc_key)`.
- SQLite (dev) and PostgreSQL (prod) must both work: no PostgreSQL-only features in the first version (ADR-05).

### Document model changes (backward compatible, all optional)

```python
class Flag:            # + rule: str | None, expected: str | None, actual: str | None
class HistoryEntry:    # + source: str | None   ("tm:<id>", "proposal:<id>", "rerun")
class Block:           # + risk: list[str] = []   ("amount", "date", "identifier", "negation", "deadline", "name")
                       # + origin: str | None      ("tm_exact", "tm_fuzzy_ref", "model")
```
`SCHEMA_VERSION` 1.0 → 1.1; old stage files still load (fields default). `docs/document.schema.json` regenerated.

### Validation result

The vision's `ValidationIssue` maps onto the existing `Flag` (no second structure):

| Vision field | Where |
|---|---|
| rule_id | `Flag.rule` (new), e.g. `figures.missing` |
| document_id / block_id | document file + block that holds the flag |
| source_reference | `Block.source_page`, `Block.bbox` |
| severity | `Flag.severity` (blocker/major/minor/info) |
| expected / actual | `Flag.expected`, `Flag.actual` (new) |
| explanation | `Flag.message` |
| suggested_resolution | `QAIssue.suggested_fix` (model QA only) |
| status | `Flag.resolved`, `resolved_by`, `resolution` |

### API (new, all under existing auth + CSRF + `_job_for`)

| Method | Path | Phase |
|---|---|---|
| GET/POST/PATCH | `/api/instructions` (scoped list, create, approve, retire) | 9 |
| POST | `/api/jobs/{id}/documents/{d}/copilot` `{tool, scope, blocks?, page?, instruction}` → proposal id | 10 |
| GET | `/api/jobs/{id}/documents/{d}/proposals/{pid}` | 10 |
| POST | `…/proposals/{pid}/accept` `{blocks?}` · `…/reject` | 10 |
| GET | `/api/jobs/{id}/documents/{d}/validation` (current findings, re-run on demand) | 7 |
| GET/PATCH | `/api/tm` (search, approve for reuse, invalidate) | 11 |
| GET | `/api/admin/quality` (edit rate, loops, blockers; numbers only) | 8 |

Existing endpoints keep their behaviour; `rerun` stays as is and later calls the same proposal code path.

### Events (audit, never document text)
`validation_run{document, blocks, findings_by_severity}`, `approval{document, sha256}`, `approval_superseded`,
`proposal_created{tool, scope, blocks}`, `proposal_decided{accepted, rejected}`, `tm_prefill{document, exact, fuzzy}`,
`tm_approved{count}`, `instruction_used{ids}`.

## 8. Release workflow (target)

```mermaid
flowchart LR
  R[Reviewed document] --> V[validation.run on all blocks]
  V -->|open blockers| X[Approve button disabled, 409]
  V -->|clean| H[Compute content sha256 per document]
  H --> A[approvals row + approval.json with hash]
  A --> Q[Release worker]
  Q --> C{hash of current file = approved hash?}
  C -->|no| BL[ReleaseBlocked: re-approval needed]
  C -->|yes| B[Builder] --> G[verify_certified_pdf] --> D[Downloads]
  E[Any edit / accept / rerun] -->|marks approval superseded| A
```

## 9. Human feedback workflow

```mermaid
flowchart LR
  REL[Released document] --> CAND[Extract segments → tm_segments status=candidate]
  CAND --> RQ[Knowledge review queue: certified translator / admin]
  RQ -->|approve for reuse| APP[status=approved, scope office or client]
  RQ -->|reject| DEL[deleted]
  HIST[Block history: AI text vs final text] --> REP[Correction report: by agent, prompt version, category]
  REP --> PT[Prompt / rule / check improvements via golden promotion]
  REP --> GS[Candidate golden cases, kept apart from TM for evaluation]
```

- Document approval ≠ knowledge approval. Releasing a document only creates **candidates**.
- [Decision needed D2] Option: auto-approve candidates the translator did not edit and that passed all checks, for
  the same client only. Default proposed: manual approval in bulk (one click per document).
- No model retraining. "Learning" = TM, terms, instructions, checks and prompt versions.

## 10. Security boundaries

```mermaid
flowchart TB
  subgraph Trusted[Trusted: code]
    AUTH[Auth, roles, _job_for, client groups]
    GATE[Approval hash, release gate, stamp rights]
    VAL[Validation]
  end
  subgraph SemiTrusted[Reviewed by humans]
    INS[Approved instructions, TM, glossary]
  end
  subgraph Untrusted[Untrusted input]
    DOC[Document text and images]
    TXT[Free-text instructions]
    OUT[Model output]
  end
  DOC --> LLMC[Model call]
  TXT --> LLMC
  INS --> LLMC
  LLMC --> OUT --> VALC[Contract validation + code applies] --> VAL
  VAL --> GATE
```

- Model output is always validated against the contract and applied by code. It can never call an endpoint.
- Copilot and TM respect `_may_see()`: a client-scoped TM entry is used only for jobs of that client; an access-group
  client's TM is never shown to non-members.
- Nothing new writes document text to logs, SSE or `job_events`.

## 11. Failure and recovery

| Failure | Behaviour |
|---|---|
| Model call fails during pipeline | As today: backoff, validation retry, stage files resume |
| Copilot call fails | Proposal status `failed`, document unchanged, job back to `waiting_review` |
| Proposal is stale (block changed after it was made) | Accept refused for that block (`ReviewConflict`, already exists) |
| TM lookup fails | Log the error type, translate without TM (never block a job) |
| Validation crashes | Treated as blocker: approval refused until it runs (fail closed) |
| Release hash mismatch | `ReleaseBlocked`, job back to review, re-approval needed |
| Worker restart mid-unit | As today: unit re-runs; already finished units kept |

## 12. Frontend and UX plan

All existing journeys stay: sign-in → New Job → glossary → review → approve → download; admin pages. New parts are
added inside existing screens; design rules from the `certiflow-ui` skill (logical classes, `dir="auto"`, EN + AR).

**Default flow:** Upload → Instructions → Automated translation → Automated correction and validation → Review
(quality summary + grouped decisions, text reading) → Approval → Release. Detail in 09 §3.

**User journeys (new or changed).**
1. *New Job with instructions (Phase 9):* drop files → pair → document type → "Instructions for this job" + list of
   saved rules that apply (office rules locked, optional ones switchable) → stamp → start.
2. *Review with Copilot (Phase 10):* open review → **quality summary** (Phase 7.2): blockers, grouped decisions, notes,
   "fixed automatically" → decision cards (one click per group) → checklist sorted by risk (Phase 12) → select blocks / page / cell →
   Copilot panel: action + instruction → progress → diff per block with validation badges → accept some/all →
   blocks re-checked → approve (dialog shows the version hash).
3. *Knowledge (Phase 11):* after release → "N sentences can be saved for reuse" → Knowledge screen → approve for
   office / client → later jobs show "from memory" badges.

**Review workspace layout (extends `Review.tsx` three panes).**
```
┌──────────────┬─────────────────────────────┬────────────────────────┐
│ Source page  │ Translated blocks           │ Side panel (tabs):     │
│ image + bbox │ BlockRow: text, badges      │  Summary + decisions   │
│ highlight of │ (memory, risk, edited),     │   (all issues on       │
│ selected     │ inline edit, history        │   demand)              │
│ block        │ selection checkboxes        │  Copilot (scope,       │
│              │                             │   action, diff,        │
│              │                             │   accept/reject)       │
│              │                             │  References (TM, terms)│
└──────────────┴─────────────────────────────┴────────────────────────┘
```
- Selecting a block highlights its `bbox` on the source page (needs intake v4 active, Phase 8).
- Diff view reuses `web/src/diff.ts`; figures and IDs that change are highlighted separately.
- States: loading skeleton, running proposal with cancel, stale proposal (block changed), error with retry,
  empty (no findings).
- Accessibility: keyboard for every action (existing J/K/A/R/H shortcuts extended), focus order, ARIA live region
  for validation results, contrast in light and dark themes.
- Mobile: review stays desktop-first; on phones the side panel becomes a bottom sheet and the source pane a tab
  (as the current shell does). New Job and Knowledge screens fully usable on phones.
- Every new string in `i18n.*.ts` with `en` and `ar`; screenshots in both languages before each PR.
