# 06. Architecture decisions, open decisions, risks

## Architecture decision records (proposed)

### ADR-01: Stay a modular monolith
- **Context.** One office, a few users, low job volume. The vision lists many "engines".
- **Options.** (a) Modules inside `certiflow/`; (b) microservices per engine; (c) rewrite on a new framework.
- **Recommended.** (a). Engines = Python packages (`validation`, `knowledge`, `copilot`, `evaluation`).
- **Reasoning.** Shared document model, one transaction boundary, one deployment, existing CI.
- **Trade-offs.** One codebase grows; `web/app.py` must be split into routers.
- **Rejected.** (b) adds network, deployment and consistency problems with no load to justify it; (c) loses tested work.
- **Reversibility.** High: a module with a clean interface can be moved out later.

### ADR-02: Validation is code and runs after every change, fail closed
- **Context.** `deterministic_qa` runs only inside the pipeline. Human edits and re-runs are not re-checked.
- **Options.** (a) Re-run deterministic checks on changed blocks after every change + full run before approval and
  release; (b) only at approval; (c) ask the model QA again.
- **Recommended.** (a).
- **Reasoning.** Checks are fast (no model), feedback is immediate, and the release cannot depend on stale results.
- **Trade-offs.** Reviewers see more flags while editing.
- **Rejected.** (b) late feedback; (c) cost and non-deterministic.
- **Reversibility.** Setting `pipeline.revalidate_on_edit`.

### ADR-03: Approval binds to a content hash
- **Context.** `approval.json` holds no reference to the content.
- **Recommended.** SHA-256 of each reviewed document JSON (canonical dump) stored at approval; release compares;
  any change supersedes the approval.
- **Rejected.** Locking the document instead (still no proof of what was approved).
- **Reversibility.** High; additive table.

### ADR-04: Translation Memory in the relational database, exact + normalized + fuzzy reference, no vector DB
- **Context.** Need reuse of approved segments; dev runs SQLite, prod PostgreSQL; volume is small.
- **Options.** (a) Table + hash lookup + Python fuzzy (`rapidfuzz`) on a scoped candidate set; (b) PostgreSQL
  `pg_trgm`; (c) pgvector embeddings; (d) external TM product.
- **Recommended.** (a) now; (b) when candidate sets get large; (c) only with evidence (Phase 13).
- **Reasoning.** Works on both databases, deterministic, explainable, no extra service, no embedding provider (no
  extra data sharing).
- **Trade-offs.** Fuzzy on large TMs is slower in Python; semantic paraphrases are missed.
- **Rejected.** (c) now: no data showing need, adds a model and storage of vectors of confidential text. (d) licence
  cost and data leaves the system.
- **Reversibility.** High.
- **Note.** First time document text is stored in the database → decision D5.

### ADR-05: Exact TM reuse needs approval, scope and identical numbers; fuzzy is reference only
- **Context.** The vision warns against reuse based on similarity alone.
- **Recommended.** Exact hit = same pair + same normalized source (numbers included) + approved for reuse + scope
  allowed + not invalidated. Still validated and model-QA'd, shown with a badge. Everything else = reference.
- **Reversibility.** Thresholds and rules are settings.

### ADR-06: One engine, three operating modes
- **Recommended.** A job `mode` setting that changes defaults only (which steps run automatically, where the job
  pauses). Same document state, validation, agents, release gate.
- **Rejected.** Separate implementations per mode (duplication, three sets of bugs).

### ADR-07: Copilot proposes, the human applies
- **Context.** Today `rerun` applies agent text first and allows rejection afterwards.
- **Recommended.** Copilot actions produce `Proposal`s computed on a copy; text changes only on accept; validation
  runs on the proposal and again after accept.
- **Trade-offs.** One more click; extra storage of proposal files.
- **Reversibility.** Feature flag; `rerun` keeps working.

### ADR-08: Instructions go in the user message, labelled by level; code enforces integrity
- **Context.** Caching needs a stable system prompt; translators need control; prompts can be ignored by a model.
- **Recommended.** Hierarchy (03 §6) in the user message; system prompt stays stable; integrity rules (numbers, IDs,
  stamp, approval) are code.
- **Rejected.** Putting job instructions in the system prompt (breaks caching per job and mixes trust levels).

### ADR-09: No new agents by default; simplify where measured
- **Recommended.** Copilot tools reuse existing agents. Formatter moves to rules first. Proofreader/QA merge only if
  the Quality Lab passes the release criteria (05 §6).
- **Rejected.** A new agent per Copilot tool or per risk type.

### ADR-10: Provider abstraction stays `LLMClient`; no new provider now
- **Context.** `LLMClient` already isolates the provider. New providers raise data-handling questions.
- **Recommended.** Keep; add a translator-step adapter only after a lab win and D4.

### ADR-12: Personal certified stamp is owner-only (deny by default)
- **Context.** Admins can use any asset today. The owner decided deny-by-default (D3).
- **Recommended.** One policy function `may_apply(user, stamp, action)`; owner-only for `stamp_certified`; office stamp unchanged; delegation added later as data, not code changes elsewhere.
- **Reversibility.** High.

### ADR-13: Exception-based review through a policy, not a new agent
- **Context.** A document can produce 20+ issues; on the $2.44 job the translator faced 39 blockers, 120 changes and
  24 warnings, almost all avoidable (09 §1).
- **Options.** (a) Issue policy in code (`certiflow/issues/`, `config/issue_policy.json`) using existing checks and
  agents; (b) a new "resolver" AI agent that decides and fixes issues; (c) only UI changes.
- **Recommended.** (a). Most of the gain comes from not creating false issues, not presenting automatic changes as
  to-dos, and closing issues by re-check; none needs a model.
- **Rejected.** (b): an AI deciding that a finding is wrong is unverifiable and would let real errors through; more
  cost; another prompt to maintain. (c): leaves fixed issues open and loops unchanged.
- **Reversibility.** `review.exception_mode` flag.

### ADR-14: A finding is closed by evidence, not by a click
- **Recommended.** Deterministic findings are recomputed state: open while the check fails, `fixed`/`auto_resolved`
  when it passes. A human click without a passing check is an **override** (`not_an_error` / `accepted_as_is`) with a
  reason, counted separately and never reported as fixed. AI QA findings close by targeted re-check (Phase 10).
- **Trade-offs.** Requires re-validation on every change (already planned, ADR-02).

### ADR-15: Automatic corrections only where meaning cannot change
- **Recommended.** Deterministic fixes limited to typographic classes (D9); AI fixes only for `ai_fix` codes, only on
  affected blocks, limited attempts with a progress check; meaning-level findings are never rewritten automatically,
  only proposed (Phase 10). No full-document retranslation because of a finding.

### ADR-16: Low-risk AI changes are accepted by default
- **Recommended.** A change is auto-accepted unless the material classifier marks it (figures, identifiers, glossary
  names, negation words, category accuracy/omission, large rewrite). Everything stays in history and can be rejected.
- **Trade-offs.** A subtle wording change can pass without being looked at; mitigated by the classifier, the final
  human reading of the text, and measurement of critical escapes (R17).

### ADR-11: Keep the own audit log; no Langfuse
- Already decided in SPEC §12 (traces would hold document text). Quality numbers go to the existing Costs page.

## Decisions D1-D8

Status: **Decided** (owner answered) · **Recommended** (waiting for the owner's yes/no).

### D1. Grow the golden (evaluation) set — **Decided 2026-11-30: no new documents now**
- **Owner's answer.** No additional translated documents at this stage. Evaluation adapts to existing resources
  (05 §1); new documents are not a prerequisite for any phase.
- **Earlier recommendation (kept for reference):**
- **Question.** Will the office supply at least 10 approved translations **with their source files**, in at least
  2 language pairs (EN>AR and AR>EN first), including scans, native PDFs, tables and legal clauses?
- **Recommended answer.** Yes, 10 cases now, growing to 20 over time. Cases used for evaluation are never put in TM.
- **Trade-offs.** Office time to collect files (≈ 1-2 hours) and confidentiality handling (files stay git-ignored,
  as today) vs. quality conclusions that are meaningful. With only 2 cases every comparison is anecdotal.
- **Roadmap impact (revised).** Phase 8 runs on the available lab set; every report states its limits. Model or
  prompt switches that depend on quality vs a human reference stay cautious (small n).

### D2. Who approves knowledge for reuse — Recommended
- **Options.** (a) The certified translator who released the document approves its segments, one click per
  document; (b) admin only; (c) automatic when the segment was not edited by a human and passed all checks, client
  scope only.
- **Recommended answer.** (a) for client scope; office-wide scope needs an admin; (c) off by default, can be switched
  on per client later once TM quality is measured.
- **Trade-offs.** (a) small extra step after release but keeps a human in control; (b) bottleneck; (c) fastest but
  risks spreading an unreviewed AI sentence.
- **Roadmap impact.** Defines the Knowledge screen in Phase 11. No impact before.

### D3. Personal certified stamp approval — **Decided: deny by default**
- **Owner's answer.** Deny by default until the office confirms its formal approval and delegation rules.
- **Implementation (Phase 7).** Only the stamp owner may create, approve and release a job with their personal
  certified stamp. Admins lose this right (today `AssetLibrary.can_use` lets admins use any asset, `stamp_for` falls
  back to another translator's stamp for an admin, and `approve` accepts an admin). Office stamp unchanged.
  Delegation is not built; the rule lives in one function so it can be added after the office decides.
- **Trade-offs.** If the owner of the stamp is absent, no one can release with that stamp (intended).
- **Roadmap impact.** Added to Phase 7 (small).

### D4. New AI or translation providers — Recommended
- **Question.** May client documents be sent to a provider other than Anthropic?
- **Recommended answer.** Not now. A new provider is considered only if the lab shows better quality per total cost
  **and** the office approves in writing the provider's data handling and location.
- **Trade-offs.** Possible lower price per word elsewhere vs. a new confidentiality exposure and more test work.
- **Roadmap impact.** Phase 13 only. No work before.

### D5. Store approved translations in the database — **Decided: accepted in principle, with conditions**
- **Owner's answer.** Acceptable subject to confidentiality, encryption, access control, isolation, retention and
  deletion requirements.
- **Implementation.** The mandatory requirements are listed in Phase 11 (04): encrypted disks and encrypted backups,
  client isolation and access groups, scoped lookup, retention with legal hold, deletion per client, no text in logs.
  Column-level encryption is evaluated inside Phase 11 and documented as an ADR.
- **Roadmap impact.** Phase 11 can start once Phases 8 and 9 are done.

### D6. Paid evaluation budget — Recommended
- **Recommended answer (revised to the available lab set).** Approve the Phase 8 plan with a cap of **$30** in two
  steps ($20 / $10), each step
  started only after the owner's go-ahead (05 §8). Later phases ask for their own cap.
- **Trade-offs.** About $60 expected spend vs. decisions taken without data.
- **Roadmap impact.** Without approval, Phase 8 delivers only the tooling and mock runs; the baseline report and
  prompt activations wait.

### D7. How to measure review time — Recommended (updated in revision 3)
- **Options.** (a) Time from `waiting_review` to approval per job (includes breaks); (b) active time in the review
  screen (heartbeat: tab visible + input in the last 60 s); (c) both.
- **Recommended answer.** (c): the owner asked for **active** review time. Numbers only, per job, never per keystroke;
  staff are told it is measured and why; admins see it on the Costs page.
- **Trade-offs.** (b) is a monitoring feature (staff consent and trust) vs. the only precise measure of human effort.
- **Roadmap impact.** Phase 7.2 adds the interaction counter; Phase 8 adds the heartbeat and reports it.

### D8. Resolution category on flags — Recommended
- **Recommended answer.** Optional dropdown when resolving a flag: "real error, fixed" / "not an error" /
  "accepted as is". Required only for blockers (a comment is already required for blockers).
- **Trade-offs.** One extra click vs. the only way to measure false positives of checks (the $2.44 job showed why
  this matters: 39 false blockers).
- **Roadmap impact.** Phase 8 (small UI + stored on the `Flag`).

### D9. Which deterministic auto-corrections are allowed — Recommended
- **Recommended answer.** Only: space before punctuation and doubled punctuation (not ellipses). Everything else
  needs a human or an AI fix that is re-checked.
- **Trade-offs.** Few auto-fixes = fewer surprises in certified text vs. a few remaining minor notes.
- **Roadmap impact.** Phase 7.2; more classes only via Phase 12 with data.

### D10. Auto-accept low-risk AI changes — Recommended
- **Recommended answer.** Yes, with the material classifier (ADR-16); material changes reviewed per group.
- **Trade-offs.** Far fewer clicks vs. the translator not seeing every wording change unless they open history.
- **Roadmap impact.** Phase 7.2.

### D11. Do open (non-blocker) decisions block approval? — Recommended
- **Recommended answer.** No. They are listed once in the approval dialog and confirmed with one click; the approval
  record stores how many were open. Blockers still block.
- **Trade-offs.** Respects the certified translator's judgement and avoids click-work vs. the risk of approving
  without looking (the list is shown right before signing).
- **Roadmap impact.** Phase 7.2.

## Items requiring confirmation from the office or legal/compliance advisers (not decided by engineering)
- Sending client documents to Anthropic (servers outside the UAE): already noted in SPEC §9; still open.
- Retention periods for documents, TM entries and audit logs.
- Microsoft font licence for server use (HANDOFF open item).
- Whether reusing one client's approved translations for another client is allowed (default: client scope only;
  office scope only for generic text the office approves).
- No claim of regulatory compliance is made in this plan.

## Risk register

| # | Risk | Likelihood | Impact | Mitigation | Detection | Owner |
|---|---|---|---|---|---|---|
| R1 | Human edit introduces wrong number/ID and is released | Medium (today) | High | Phase 7 re-validation, fail closed | Validation flags; tests | Engineering |
| R2 | Released content differs from approved content | Low | High | Content hash (ADR-03) | Release check; test | Engineering |
| R3 | TM reuses a sentence in a wrong context | Medium | High | Exact + scope + approval + QA + badge (ADR-05) | Reviewer edits on TM blocks (metric) | Engineering + translator |
| R4 | Client A's text appears in client B's job via TM | Low | High | Scope filter + access groups + tests | Isolation tests | Engineering |
| R5 | Prompt injection in a document changes output | Low-Medium | Medium | Prompt rule; code-enforced checks; model can't act | Injection fixtures in lab | Engineering |
| R6 | Cheaper model/merged agents reduce quality unnoticed | Medium | High | Release criteria (05 §6), human blind rating | Lab reports | Engineering + translator |
| R7 | Golden set too small → wrong conclusions | High (today) | Medium | D1; report noise; no % claims | Lab report size | Office |
| R8 | Validation false positives annoy reviewers | Medium | Medium | Golden-tuned rules; resolve with comment; D8 metric | False-positive rate | Engineering |
| R9 | Bulk accept of AI changes without reading | **High (observed: 120 accepts in 53 s on the $2.44 job)** | Medium | Confirm dialog with count (Ph 7); figures/IDs highlighted; validation after accept | Accept-all rate | Translator |
| R10 | Scope creep (template recognition, SaaS) delays core value | Medium | Medium | Phase 13 triggers only on evidence | Roadmap review | User |
| R11 | Confidential text stored in more places (DB, proposals) | Medium | High | Same retention, purge, encrypted backups, no text in events | Retention tests | Engineering |
| R12 | Intake table reading varies between runs | High | Medium | Run variance in lab; prompt/rule improvement; reviewer sees source boxes | Lab double runs | Engineering |
| R13 | Paid runs exceed budget | Low | Low | D6 cap enforced in code (05 §8); mock by default | Lab spend log in 07 | Owner |
| R14 | QA loops spend money on false positives | **Observed** ($0.87 of $2.44, 08) | Medium | Loop stop rule (Ph 8); flag resolution categories (D8) | Loop cost share on Costs page | Engineering |
| R15 | Admin applies a translator's personal stamp | Possible today (`assets.can_use`, `stamp_for`, `approve`) | High | Owner-only policy (D3, Ph 7) | Tests; audit | Engineering |
| R17 | Auto-accepted or auto-closed item hides a real error | Medium | High | Material classifier; only evidence closes findings; blockers never auto-dismissed; final human reading | Critical errors escaping validation (lab); reverts of auto-accepted changes | Engineering + translator |
| R18 | Active-time tracking seen as surveillance | Medium | Low | Numbers per job only; staff informed (D7) | Feedback | Owner |
| R16 | Crash mid-translation repeats paid work; docs claim otherwise | Medium | Low | Per-unit checkpoint (Ph 10); SPEC §5.5 corrected | Test AC10.1 | Engineering |
