# 07. Progress tracker

Status values: **Existing** (built before this plan) · **Proposed** · **Approved** · **In progress** · **Implemented**
(merged) · **Tested** (tests pass) · **Verified** (proof number recorded below) · **Blocked** · **Deferred**.

Never mark an item Implemented before its PR is merged. A phase is Verified only when its proof is recorded.

## Phase status

| Phase | Status | Branch | PR | Proof recorded |
|---|---|---|---|---|
| 1-6 (model, agents, web, review, hardening, redesign) | Existing | merged | #1-#3 | HANDOFF golden scores |
| 7 Release safety (7.1) + exception-based review (7.2) | **Approved 2026-11-30; Tested on branch (150 passed, 2 skipped; e2e 2 passed); not committed** | `claude/phase7-release-safety` | — | — |
| 8 Baseline and cost lab | Proposed (awaiting approval + budget D6) | — | — | — |
| 9 Instructions before translation | Proposed | — | — | — |
| 10 Copilot during and after | Proposed | — | — | — |
| 11 Translation Memory and knowledge | Proposed | — | — | — |
| 12 Smart checks, risk, cost tuning | Proposed | — | — | — |
| 13 Advanced | Deferred (triggers in 04) | — | — | — |

## Items

| Item | Phase | Status |
|---|---|---|
| Re-validation after edit / accept / reject / re-run | 7 | Tested (on branch, not merged) |
| Validation before approval and at release (fail closed) | 7 | Tested (on branch, not merged) |
| Approval bound to content hash (`approvals`) | 7 | Tested (on branch, not merged) |
| Test `ReleaseBlocked → edit → approve` path | 7 | In progress: confirmed that a re-approval resumed at `release` and reused the old `approval.json`; fixed in `Job._run` |
| Personal certified stamp owner-only (D3) | 7 | Tested (on branch, not merged) |
| History linked to audit call (model, prompt version) | 7 | Tested (on branch, not merged) |
| Injection-rule prompt versions written (not active) | 7 | In progress: translator v3, proofreader v2, qa v2 written; activation waits for a paid golden score |
| "Accept all" confirmation + figure/ID highlight | 7 | Replaced by 7.2: no global Accept all; material changes accepted per group with their reasons shown |
| `web/.vite/` in `.gitignore` | 7 | Tested (on branch, not merged) |
| Issue states, policy table, grouping, dedupe (09) | 7.2 | Tested (on branch, not merged) |
| Deterministic findings closed by re-check (no Resolve click) | 7.2 | Tested (on branch, not merged) |
| Punctuation auto-fix (D9) | 7.2 | Tested (on branch, not merged) |
| Material-change classifier + auto-accept low-risk changes (D10) | 7.2 | Tested (on branch, not merged) |
| Group decisions (not an error / accepted as is) as overrides | 7.2 | Tested (on branch, not merged) |
| Quality summary, decision cards, readiness = blockers only, approval confirmation (D11) | 7.2 | Tested (on branch, not merged) |
| Interaction counter | 7.2 | Tested (on branch, not merged) |
| Replay of past jobs through the new policy (before/after counts) | 7.2 | Tested (on branch, not merged) |
| Loop policy: ai_fix codes, per-issue attempts, progress check, escalation | 8 | Proposed |
| Calibration of rules (false-positive rate per blocker rule) | 8 | Proposed |
| Workload metrics incl. active review time (D7) | 8 | Proposed |
| "Fix with AI" on decision cards; targeted QA re-check; prepared proposals for AI QA blockers | 10 | Proposed |
| Issue policy tuning from data | 12 | Proposed |
| Evaluation module: effort, timing, direct-Claude baseline, report | 8 | Proposed |
| Lab budget guard | 8 | Proposed |
| Loop stop rule on repeated findings | 8 | Proposed |
| Compact JSON payloads | 8 | Proposed |
| `certiflow web recheck` for stale blockers | 8 | Proposed |
| Activate injection-rule prompts + intake v4 (if lab passes) | 8 | Proposed |
| Translator effort experiment | 8 | Proposed |
| Costs page: review time, edits, cost/page, loop share | 8 | Proposed |
| Flag resolution category (D8) | 8 | Proposed |
| Job notes + document type to agents | 9 | Proposed |
| `instructions` table, scopes, approval, admin screen, snapshot | 9 | Proposed |
| Context composer with size budget | 9 | Proposed |
| Term adherence check | 9 | Proposed |
| Per-unit checkpoint (fix SPEC §5.5 mismatch) | 10 | Proposed |
| Pause / resume / cancel; instruction queue during run | 10 | Proposed |
| Copilot tools, scopes, proposals, accept/reject, revalidation | 10 | Proposed |
| Trace view per block | 10 | Proposed |
| Operating mode setting | 10 | Proposed |
| `tm_segments`, extraction, exact prefill, fuzzy references | 11 | Proposed |
| Knowledge screen, office terms, retention/deletion rules (D5) | 11 | Proposed |
| Name / cross-document consistency checks | 12 | Proposed |
| Risk tags and review order | 12 | Proposed |
| Rule-first Formatter; merged review; Sonnet proofreader; no-vision native PDFs (lab) | 12 | Proposed |
| Historical import, template recognition, semantic search, other providers | 13 | Deferred |
| Multi-tenant SaaS, Batch API | — | Deferred |
| Langfuse | — | Rejected (SPEC §12, ADR-11) |

## Decisions

| # | Status | Answer |
|---|---|---|
| D1 Golden set growth | **Decided 2026-11-30: no new documents; use existing resources (05 §1)** | Owner |
| D2 Knowledge approval | Recommended: releasing translator for client scope; admin for office scope | |
| D3 Personal stamp | **Decided 2026-11-30: deny by default, owner-only, until the office confirms delegation rules** | Owner |
| D4 New providers | Recommended: not now; lab win + written office approval first | |
| D5 Translations in DB | **Decided 2026-11-30: accepted in principle, with confidentiality, encryption, access, isolation, retention and deletion requirements (04 Phase 11)** | Owner |
| D6 Paid lab budget | Recommended (revised): $30 cap in 2 steps, each started on approval; no paid run without explicit approval | |
| D7 Review time | Recommended (rev. 3): both elapsed and active time (heartbeat), staff informed | |
| D9 Auto-fix classes | Implemented as recommended (owner approved Phase 7): space before `, . ، ؛` and doubled punctuation only | |
| D10 Auto-accept low-risk AI changes | Implemented as recommended (owner approved Phase 7) | |
| D11 Open decisions at approval | Implemented as recommended (owner approved Phase 7) | |
| D8 Resolution category | Recommended: optional, required for blockers | |

## Measurements log (numbers only, no document text, no client names)

| Date | Run | Cases | Result summary | Cost |
|---|---|---|---|---|
| 2026-11-27 | golden score, intake v3 + translator v2 (from HANDOFF) | 02, 03 | figs 98 %/100 %, ids 100 %/100 %, 0 blockers, PASS | $1.33 + $0.47 |
| 2026-11-30 | Audit of 3 real jobs (01 §7) | 3 jobs, 17 pages | $0.08-$0.41 per page | — |
| 2026-11-30 | Issue-load simulation, same job (09 §1) | 1 job | Faced: 39 blockers, 120 changes, 24 warnings. Proposed policy with today's checks: 0 blockers, 6 auto-fixed, ≈ 4-6 decision groups, ≈ 3-5 material changes | $0 (offline) |
| 2026-11-30 | Investigation J20261127-356b1c (08) | 1 job | 39 blockers, all false positives of old checks; 0 with today's checks; loops $0.87 of $2.44; never released | $0 (offline) |

### Phase 7.2 replay (offline, `certiflow lab replay data/jobs/*`, 2026-11-30)

State the translator faced when review started (formatted stage), before vs after the policy with today's checks.
"Items shown" = list entries in the review side panel; "required" = actions needed before approval.

| Job | Blocks | Before: blocker flags / AI changes / warnings | Before: items shown / required | After: blocker / decision / change groups | After: auto-fixed / auto-resolved / auto-accepted | After: items shown / required |
|---|---|---|---|---|---|---|
| J20261127-356b1c ($2.44) | 144 | 39 / 120 / 24 | 183 / 159 | 0 / 5 / 5 (33 material changes) | 6 / 45 / 87 | 10 / 1 confirmation |
| J20261127-e7e292 | 53 | 0 / 1 / 5 | 6 / 1 | 0 / 4 / 1 | 0 / 0 / 0 | 5 / 1 confirmation |
| J20261128-663382 (developer guide, not legal) | 46 | 0 / 0 / 75 | 75 / 0 | 0 / 2 / 0 | 5 / 10 / 0 | 2 / 1 confirmation |
| 2 mock jobs | 55 each | 0 | 0 | 0 | 0 | 0 |

Limits: 3 real documents, EN>AR only; the 33 remaining material changes on the $2.44 job come from the old
false-positive loops (Phase 8 loop policy removes their cause); no human labels on whether each decision is needed.

## Paid lab spend

| Date | Step | Cases | Spend | Cap |
|---|---|---|---|---|
| — | none yet | — | $0 | — |
