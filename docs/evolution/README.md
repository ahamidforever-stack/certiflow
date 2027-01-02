# CertiFlow evolution plan (index and summary)

| | |
|---|---|
| Status | **Revision 4 (2027-01-02). Phase 7 merged. Phases 8-10 approved by the owner, mock only ($0).** |
| Date | 2026-11-30 |
| Based on | `main` at `920edd1` + branch `claude/fix-intake-crop` (`9bd6a86`) |
| Scope | Discovery, assessment, target architecture, phased roadmap. No application code changed. |

The existing docs stay the source of truth for what is **built** (`docs/SPEC.md`, `docs/DEVELOPER_GUIDE.md`,
`docs/HANDOFF.md`). This folder is the source of truth for what is **proposed**. When a phase is built, its result
moves into SPEC/DEVELOPER_GUIDE and the tracker here is updated.

## Files

| File | Content |
|---|---|
| [README.md](README.md) | This index and the consolidated plan for approval |
| [01-current-state.md](01-current-state.md) | AS-IS architecture with evidence, measured AI cost, maturity per capability |
| [02-gap-analysis.md](02-gap-analysis.md) | Every capability: status, evidence, gap, priority, phase |
| [03-target-architecture.md](03-target-architecture.md) | TO-BE architecture, data model, contracts, Copilot, security, UX |
| [04-roadmap.md](04-roadmap.md) | **The phases**, each with result for the office, acceptance criteria and definition of done |
| [05-quality-lab.md](05-quality-lab.md) | Evaluation, metrics, testing, release criteria, **paid evaluation plan and budget cap** |
| [06-decisions-and-risks.md](06-decisions-and-risks.md) | ADRs, **decisions D1-D8**, risk register |
| [07-progress-tracker.md](07-progress-tracker.md) | Status of every item, decisions, measurements, lab spend |
| [08-investigation-and-cost.md](08-investigation-and-cost.md) | **The $2.44 job investigation** and the cost analysis |
| [09-exception-based-review.md](09-exception-based-review.md) | **Exception-based review**: issue states, policy, auto-correction, grouping, quality summary |

Labels: **[Fact]** verified in the repository · **[Measured]** from real data on this machine · **[Assumption]** ·
**[Recommendation]** · **[Decision needed]**.

## Revision 4: new order and the handover package

The ideas of the "Phases 6-9" package were merged and the unfinished phases renumbered: old 10 -> 14, old 12 -> 15,
old 13 -> 16. New: 10 names, 12 learning, 13 authorities. Table and reasons: top of 04. Older text below was updated to
the new numbers.

## Revision 3: exception-based review

Principle: CertiFlow automates the work and shows only the decisions that need the translator's expertise. Design in
09; placed in Phases 7.2 (no AI cost), 8, 14 and 15; ADR-13 to ADR-16; decisions D9-D11; metrics in 05.

Main finding: most of today's issue work is avoidable without AI. The API only requires blockers to be cleared, but
the editor presents every AI change and warning as a to-do, and a fixed problem stays open until someone clicks
Resolve. On the $2.44 job: 39 false blockers, 120 changes (100 created by false-positive loops), 24 warnings. With
today's checks and the proposed policy: 0 blockers, 6 automatic fixes, about 4-6 grouped decisions.

No new agent and no new service: a policy module (`certiflow/issues/`) on top of existing checks and agents.

## Revision 2: what changed after the owner's review

| Owner's point | Where answered |
|---|---|
| 1. Investigate the $2.44 job | 08 Part A: all 39 blockers were false positives of old checks; release gate held; $0.87 lost in loops |
| 2. Phase 7 baseline for quality, cost, time, review effort vs direct Claude | Now **Phase 8** (split out so release safety is not delayed by paid runs); 04, 05 |
| 3. Cost analysis from the start | 08 Part B (done now, offline) + Phase 8 fixes and experiments |
| 4. Copilot before / during / after | Before: Phase 9. During: Phase 14 (per-unit checkpoint, pause/resume/cancel, instruction queue). After: Phase 14 (scopes, proposals, revalidation) |
| 5. Coverage of traceability, knowledge, TM, feedback | 04 "Coverage of the owner's key areas" |
| 6. Personal stamp deny-by-default | D3 decided; Phase 7; ADR-12 |
| 7. Approved translation storage with conditions | D5 decided; requirements in Phase 11 |
| 8. Limited paid evaluation with budget cap | 05 §8: revised to the available lab set: ≈ $23 expected, cap $30 in 2 steps, enforced in code |
| 9. D1-D8 with recommendation, trade-offs, impact | 06 |
| 10. Acceptance criteria and DoD per phase | 04 (common DoD + per-phase AC and DoD) |

## Key findings (evidence in 01 and 08)

1. **The $2.44 job:** ran on a branch without the check fixes and with v1 prompts. 39 blockers, all from the
   deterministic checks, **all false positives** (today's checks find 0 on the same text, before and after the loops).
   The QA loop sent correct text back twice ($0.87, 36 % of the cost, 100 unnecessary rewrites). The release gate
   worked: never approved, never released. 120 AI changes were accepted in 53 seconds with "Accept all".
2. **The loop problem is still in `main`:** any repeated false finding makes the loop rewrite correct text and spend money.
3. **Manual edits and re-runs are not re-checked** (`review.edit_block`, `Job.rerun`).
4. **Approval is not bound to the approved text** (`approval.json` = name + time).
5. **Admins can use any translator's personal stamp** (`AssetLibrary.can_use`, `stamp_for`, `approve`).
6. **"Notes" and "Document type" on New Job never reach the AI.**
7. **Translation units are not checkpointed** although SPEC §5.5 says they are; needed for safe pause/resume.
8. **Cost:** output tokens (incl. thinking) of translator and intake dominate; payload JSON is 13-21 % larger than
   needed; proofreader and QA receive the same content twice.

## The consolidated plan

| Phase | Result for the office | Size | Paid? |
|---|---|---|---|
| **7 Release safety + exception-based review** | Every edit re-checked; fixed issues close themselves; quality summary with grouped decisions; low-risk AI changes accepted automatically; approval locks the exact text; personal stamp owner-only | 2-3 wk (2 PRs) | No |
| **8 Loop stop, measurements, cost lab** | Report CertiFlow vs direct Claude (quality, cost, time, review effort, interventions); loops fix only what they can and stop without progress; workload numbers on the Costs page | 1-2 wk | No; the paid comparison (cap $30) moved to 16 |
| **9 Instructions and document types** | Standard wording and required fields for 5 types; job notes and saved office/client/doc-type rules reach the AI; term check | 1-2 wk | ≈ $15 |
| **10 Names from ID documents** | Names read from the passport or ID, confirmed by the translator, differences flagged | M | No |
| **14 Copilot during and after** | Pause, add an instruction, resume; scoped proposals with diff, accept/reject, re-checked; "Fix with AI" on decision cards; trace view | 3 wk | small |
| **11 Translation Memory and knowledge** | Approved sentences and terms reused with origin shown; knowledge approval; storage rules from D5 | 3 wk | small |
| **12 Learning from corrections** | Correction report; repeated term fixes become proposals | M | No (first version) |
| **13 Receiving authorities** | Stamp kind, source pages and notes per authority, confirmed by the office | S-M | No |
| **15 Smart checks, risk, cost tuning** | Consistency checks, risky blocks first, cheaper default pipeline proven in the lab | 2-3 wk | ≈ $40-60 |
| **16 Advanced** | Only when its trigger is met (04) | — | — |

**Smallest valuable release: Phases 7 + 8 + 9.**

**Preserved:** document model and "code applies, history records"; deterministic Builder and release gate; stamp
per job with no default; versioned prompts with golden promotion; audit without document text; `LLMClient`;
modular monolith (FastAPI, Celery, LangGraph, PostgreSQL); all current user journeys.

**Avoided:** microservices, vector database, extra agents, new providers, Langfuse, multi-tenant work, template
recognition — until evidence justifies them (04 Phase 16 triggers).

## For approval

1. Done: Phase 7 (merged) and the go-ahead for Phases 8-10 (2027-01-02, mock only).
2. Later, only if wanted: the paid plan **D6** ($30 cap), now in Phase 16.
3. Answer **D1** (golden cases from the office), **D2**, **D4**, **D7**, **D8**, **D9**, **D10**, **D11** — or accept the
   recommendations in 06.

No paid run and no phase after 10 starts without the owner's approval.
