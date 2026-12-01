# 05. Quality Lab, evaluation and testing

The Quality Lab answers one question with numbers: **is CertiFlow better than a translator using Claude Chat, and is
each change an improvement?** It extends `certiflow/golden.py`; it is not a new system.

## 1. Available evaluation resources (inventory 2026-11-30) [Fact]

**The owner will not supply more translated documents at this stage (D1 decided). Development does not depend on
them.** The plan below uses only what exists.

| Resource | On this machine? | Content | Pairs | Human reference? |
|---|---|---|---|---|
| Office golden set (`inputs/golden_set/`) | **No.** Folder absent; `test_office_golden_set_rebuilds_exactly` is skipped | 3 EN>AR cases existed in an earlier environment (01 email thread without source, 02 treatment records, 03 CCTV service report); their scores are recorded in HANDOFF only | EN>AR | Yes, but not available here |
| Office assets (`assets/shoreline`, `assets/fonts`, `inputs/shoreline_template.docx`, `inputs/raw/`) | Yes | Template, certified and office stamps, signature, Sakkal Majalla regular **and bold** | — | — |
| Synthetic samples (`samples/`) | Yes | 2 hand-written documents with source PDFs and model JSON incl. translations: EN>AR certificate of good standing, AR>EN certificate of good conduct | EN>AR, AR>EN | Developer-written, **not** certified translations |
| Historical jobs (`data/jobs/`) | Yes | 5 jobs, all EN>AR, 1 document each: 3 real API runs (time-sync report, released; treatment records, waiting review; developer guide, released, not a legal document) + 2 mock runs | EN>AR | **No.** Released jobs have no human edits: the "approved" text is AI output |
| Audit logs of the 3 real runs | Yes | Per call: tokens, cost, latency, prompt version (+ prompt and response text, confidential) | — | — |
| Test suite | Yes | 86 tests; builder pair matrix (en>ar, ar>en, fr>en, en>de, es>ar, ru>en) on synthetic text; office-asset tests run (template present) | many (synthetic) | — |

Possibly the treatment-records job uses the same source as golden case 02; this cannot be confirmed without the
approved files and is not relied on.

### What can be evaluated reliably with these resources

| Question | Method | Reliable? |
|---|---|---|
| Release integrity (seal on every page, hash, stamp rights, re-validation) | Unit/API tests, office assets, synthetic samples | **Yes** |
| Builder layout regression | Synthetic samples + office template tests | Yes for the samples; office golden rebuild not possible here |
| Do the checks catch real number/ID errors? (recall) | **Error injection:** change figures/identifiers/dates in the real AI translations of the 3 jobs and the samples, count detections | **Yes** for the error types injected |
| Do the checks raise false alarms? (precision) | Run checks on the real AI output (≈ 250 blocks); a developer labels each finding (as done for the $2.44 job, 08) | Yes, small sample, labelled by a developer not a certified translator |
| Issue workload (actions needed per document) | Replay stored review states through old vs new issue policy | **Yes** (deterministic) |
| Loop behaviour, retries, escalation | MockClient + recorded replies | **Yes** |
| AI cost per page / per agent | 3 real audit logs | Descriptive only (n = 3) |
| Pipeline vs direct Claude, reference-free | Paid run on the 3 real sources: figures/IDs vs **source**, leftover script, missing blocks, cost, time | Only with owner approval; no reference translation needed |

### What cannot be evaluated now (limitations)

- **Translation quality against an approved human translation** (no references available here).
- **Critical errors escaping validation** in real use, except for the error types we inject ourselves.
- **Human correction effort and review time:** no human edits recorded so far; becomes measurable from real jobs
  after Phase 7.2 (interaction counter) and Phase 8 (active time).
- **AR>EN and other pairs on real documents:** only synthetic samples.
- **Statistical confidence:** 3 real documents; results are indications, not proof.
- A blind human rating (translator compares two outputs) remains possible without new documents, on the 3 real
  sources, if the owner wants it later.

These limits are printed in every lab report header. No claim of improvement over direct Claude is made from them.

## 2. Datasets

| Set | Content | Use | Rule |
|---|---|---|---|
| **Golden (evaluation)** | Approved translation + source, per pair | Scoring, promotion, A/B | **Never** loaded into TM or used as examples in prompts |
| **Dev** | Other approved jobs | Prompt tuning, TM seeding | May be used anywhere |
| **Real-job metrics** | Numbers only from production jobs (edits, time, cost, flags) | Trend tracking | No document text leaves the job folder |

No new golden cases will be supplied now (D1). If the office later supplies some, they plug into the same lab
without code changes. Until then: synthetic samples, injected errors and the real job sources (reference-free).

TM isolation during evaluation: an evaluation run uses an empty TM, or a TM built only from the dev set, flagged in
the report. A golden case's own segments are excluded by job id.

## 3. Metrics

| Metric | How | Type |
|---|---|---|
| Figure recall / additions | Existing `qa/scan` figure logic vs approved | Automatic |
| Identifier recall | Existing | Automatic |
| Leftover source script | Existing | Automatic |
| Length ratio | Existing (sanity check only) | Automatic |
| Open blockers at review | Existing | Automatic |
| **Edit effort** | Per block: normalised character edit distance between pipeline output and approved text; % blocks needing any change | Automatic, new |
| Term adherence | Confirmed glossary terms present in output | Automatic, new |
| Missing / added content | Blocks in approved with no counterpart, and the reverse (block alignment by order + figures) | Automatic, new |
| **Critical errors** | Human rater marks errors of meaning, negation, amount, name, omission as critical/major/minor on a sample | Human |
| Review time | `waiting_review` → `approved` per real job, per page | Real jobs |
| AI cost per page / per approved document | `llm_usage` + `jobs.pages` | Automatic |
| TM hit rate (Phase 11) | Exact and fuzzy hits / translatable blocks | Automatic |
| Validation false positives | Blockers resolved by reviewer "not an error" / all blockers | Real jobs (needs a resolution category) |

**Human workload metrics (revision 3, definitions in 09 §4):**

| Metric | How | Type |
|---|---|---|
| Manual interventions per document | Human decision events in the audit | Real jobs + lab replay |
| Clicks per document | Review-screen actions counted in the browser | Real jobs |
| Automatic resolution rate | `auto_resolved` / all issues detected | Automatic |
| False-positive rate (per rule) | `not_an_error` / issues shown to a human; lab labels | Real jobs + lab |
| Unnecessary AI retry rate | Fix attempts whose finding came back or was later `not_an_error` / all attempts | Automatic |
| Active human review time | Heartbeat: review tab visible + input in the last 60 s | Real jobs (D7) |
| Critical errors escaping validation | Critical errors found by the blind rater in approved output that no issue flagged | Lab (human) |
| Human correction effort | Edit distance AI → approved (above) | Automatic |

Lab replay: the stored review states of past jobs and golden runs are passed through a new issue policy offline to
count required actions before/after, at no model cost.

No single "quality score" is reported. Each metric is shown separately, per case.

## 4. Experiments

| Run | What | Cost |
|---|---|---|
| Baseline "Claude Chat" | One call per document: source file + fixed versioned prompt ("Translate this official document into {target} for a certified translation, keep all numbers"), strongest model, no pipeline | Paid; tell the user first |
| Current pipeline | `golden score` with active `config/agents.json` | Paid |
| Variant | Same as current with one change (prompt version, model, loop rule, merged review agent, TM on/off) via `CERTIFLOW_SETTINGS` | Paid |

Each run stores a report (numbers only) under `out/lab/<date>-<name>/report.md`; the summary line goes to
[07-progress-tracker.md](07-progress-tracker.md). Run each variant twice on cases where intake varied between runs
(table layout gap) to see the noise.

Human evaluation: the certified translator rates 5 cases blind (A/B order random, no labels) for the baseline vs
pipeline comparison, using the critical/major/minor scale. 30-60 minutes of their time per round.

## 5. Testing strategy

| Level | What | Where |
|---|---|---|
| Unit | validation rules per language profile, normaliser, instruction ordering, proposal apply/stale, hash | `tests/test_validation.py`, `tests/test_knowledge.py`, `tests/test_copilot.py` (new) |
| Contract | strict schemas for every new agent contract; old stage files (schema 1.0) still load | `tests/test_pipeline.py` |
| Integration | pipeline with MockClient incl. TM prefill and instructions; request-shape test for unchanged behaviour | `tests/test_pipeline.py` |
| API | auth, roles, client isolation for TM/instructions/proposals; 409 on stale approval | `tests/test_web.py` |
| End to end | Playwright: New Job with instructions → review → Copilot proposal → accept → approve → download | `web/e2e/walkthrough.spec.ts` |
| Security | prompt-injection fixtures (document lines that try to change rules) with mock + one paid sample; TM cross-client leakage test; no document text in events (existing test extended) | tests + lab |
| Regression | `golden run` (Builder exact), `golden score` (quality) before every prompt/model switch | manual, office files |
| Performance | 100-page synthetic document with MockClient: time and memory per stage; TM lookup on 50k synthetic segments | `tests/` marked slow |
| Cost benchmark | Lab report cost per page for each variant | lab |

## 6. Release criteria for an AI change (prompt, model, agent merge, routing)

A change becomes the default only when, on every golden case with a source:
- figure recall ≥ current and ≥ 0.98; identifier recall = 1.00; no new open blockers;
- edit effort not worse than current by more than the run-to-run noise measured in §4;
- no critical error found by the human rater that the current version did not have;
- cost per page reported (lower is a goal, not a condition, unless the change is a cost change);
- for issue-policy changes: **critical errors escaping validation must not increase**; interventions per document
  must go down or stay equal; the false-positive rate of any blocker rule must stay below the agreed limit.

These extend the existing promotion rule in `docs/PROMPT_VERSIONING.md` §6.

## 7. Comparison with Claude Chat: what can be shown

| Claim | How it is shown | Status |
|---|---|---|
| Every number and ID is checked | Validation code + tests + lab figure/ID recall | Built (re-check after edits: Phase 7) |
| Stamp only on the approved version, on every page | `verify_certified_pdf` + hash binding | Built (hash: Phase 7) |
| Fewer edits needed than a chat translation | Lab edit effort, baseline vs pipeline | Phase 8 measures; result unknown today |
| Office rules and terms applied automatically | Term adherence metric with instructions | Phase 9 |
| Approved work reused | TM hit rate, cost on repeated types | Phase 11 |
| Full trace of who/what changed each sentence | History + audit view | Built |

No percentage is claimed before it is measured.

## 8. Limited paid evaluation plan (needs owner approval; nothing is run without it)

### Cost basis

| Basis | Value | Source |
|---|---|---|
| Prices | Opus 5.5 $4 in / $20 out per Mtok; Sonnet 5.5 $2 / $10 | `config/agents.json` |
| Pipeline, measured | $0.47 and $1.33 per golden case (active prompts); $0.50-$2.44 per real 5-6 page job | HANDOFF, 08 |
| Pipeline, planning figure | **≈ $0.25 per page** (average of measured jobs without false-positive loops ≈ $0.10-$0.15; with loops up to $0.41) | 08 |
| Direct Claude baseline, estimate | **≈ $0.10 per page**: page images ≈ 2k input tokens/page + translation output ≈ 4k tokens/page incl. thinking on Opus. [Assumption: based on the first-pass translator output of the $2.44 job, 24k output tokens for 6 pages] | estimate, to be replaced by the first measured run |

Page counts of the new golden cases are not known yet; the estimates scale with pages. The lab prints an estimate
before every run and asks for confirmation.

### Steps and caps

| Step | Runs | Estimate | Proposed cap |
|---|---|---|---|
| 0. Dry run | All lab commands with MockClient; estimate printed; cap logic tested | $0 | $0 |
| 1. Reference-free baseline on the **lab set** = 2 real legal-type sources (time-sync report, treatment records; 12 pages) + 2 synthetic samples (≈ 3 pages) | Pipeline ×2 (noise), direct Claude ×2, activation check of Phase 7 prompt versions + intake v4 ×1 | ≈ $15 | **$20** |
| 2. Phase 8 cost experiments | 2 variants (translator effort medium; compact JSON + loop rule) × lab set | ≈ $8 | **$10** |
| **Total Phase 8** | | **≈ $23** | **$30** |

Later phases ask for their own cap (expected Phase 9 ≈ $5, Phase 12 ≈ $15-$25 for its experiments). Revised
2026-11-30 to the available lab set (§1); the earlier $80 plan assumed 10 new golden cases.

### Budget guard (built in Phase 8, before the first paid run)
- Setting `lab.budget_usd` (admin settings overlay) and env `CERTIFLOW_LAB_BUDGET_USD`; the lower one wins.
- Before each case: estimate = pages × recent cost per page × safety factor 1.5; refuse if spent + estimate > cap.
- During a run: spend is summed from the audit after every call; the lab stops between calls when the cap is reached
  and writes a partial report.
- Every paid run is listed in 07 (date, step, cases, spend). Production jobs never count against the lab cap and are
  never limited by it.
- Default `CERTIFLOW_LLM=mock` stays; a paid run needs `--paid` plus the cap.
