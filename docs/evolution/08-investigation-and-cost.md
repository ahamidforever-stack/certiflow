# 08. Investigation of the $2.44 job and cost analysis

All numbers come from the job folder and its `audit.jsonl` on this machine (2026-11-30). No document text is
reproduced here; flagged tokens are described by category only.

## Part A. Job J20261127-356b1c ($2.44, 25 blocks with open blockers)

### Facts

| Item | Value | Evidence |
|---|---|---|
| Pair, size | EN>AR, 1 document, 6 pages, 144 blocks | `job.json`, `stage_done{blocks:144}` |
| Prompt versions | **All v1** (intake v1, translator v1, …) | `prompt_version` in every `llm_call` record |
| Code version | The app ran from the Phase 4/5 branch line (last commit 20:51 UTC, job started 20:54 UTC). The QA-check fixes (`07ec256`/`b2500aa`, "QA checks follow office house style") were on the `prompt-quality` branch and **not** in the running code | `git branch --contains b2500aa` (not on phase4 branch); v1 prompts confirm it |
| Model calls | 35 calls, $2.44 total | audit |
| QA loops | 2 (loop 1: 45 blocks, loop 2: 25 blocks) | `qa_loop` events |
| Open blockers at review | 39 blocker flags on 25 blocks | `d01.qa_report.json`, `d01.reviewed.json` |
| Status | `waiting_review`; **never approved, never released** | DB `jobs.status`; no `approval.json`; no `release/` folder |
| Reviewer activity | 120 "accept" decisions in 53 seconds (0.44 s apart) | `review_change` events; matches the "Accept all changes" button (`Review.tsx` `acceptAll`) |
| Files produced | Only a **watermarked** preview PDF | `preview/`, `preview_built` event |

### Where the 39 blockers came from

| Source | Code | Count | Severity |
|---|---|---|---|
| Deterministic check (`qa_auto`) | `identifier_changed` | 35 | blocker |
| Deterministic check (`qa_auto`) | `number_mismatch` | 4 | blocker |
| AI reviewer (`qa`) | any | **0** | blocker |

All 39 blockers came from the deterministic checks of that older code. The AI reviewer raised no blocker.

**Flagged token categories** (53 tokens): medicine doses with units (e.g. "number+MG/ML/mcg"), heart rate and blood
pressure written label-value ("BP-…mmHg", "HR-…bpm", "SPO2-…"), 24-hour clock times joined to the next word
("HHMMH-Word"), durations ("…HRS", "…MIN"), chemical/clinical symbols ("O2", "kg/m2"), ordinals ("1ST"), and bare
"1"/"2" written as words in the approved Arabic house style ("1 hour" → a word).

### Real errors vs false positives

Test: run **today's** checks (`steps.deterministic_qa`, code on `main`) on the same texts.

| Text checked | Blockers today | Other findings today |
|---|---|---|
| Before the loops (`d01.proofread.json`) | **0** | 6 minor (space before punctuation), 1 major (leftover source script) |
| After the loops (`d01.qa.json`) | **0** | same 7 |
| Reviewed (`d01.reviewed.json`) | **0** | same 7 |

Today's rules treat these tokens as measurements, vitals or times (not identifiers) and **still require every digit
sequence to appear in the translation** (`figures_match`). That check passes on all three texts, so no figure was
lost. Conclusion:

- **All 39 blockers were false positives** of the old identifier/figure rules. [Fact, by re-running today's checks]
- The rules were fixed the same day on another branch and are now on `main`; they passed `golden score` on the
  approved cases (HANDOFF). [Fact]
- Caveat: "false positive" here means "no figure or identifier was lost". It does not prove the medical wording is
  right; that is the reviewer's and the AI reviewer's job. [Fact]

**Possible real issues still open (not blockers, need a human):** 10 minor AI-reviewer findings (source-script text
next to the translation ×6, wording, omitted acronym, formatting artefacts ×2), 1 major leftover source-script
finding, 6 minor punctuation findings, and from intake: 3 low reading confidence, 1 illegible region, 3 text under a
stamp. I did not judge these; they are shown in the review checklist.

### Root causes

1. **Old check rules** flagged measurements and clock times as "identifiers". (Fixed on `main`.)
2. **The QA loop trusts every blocker.** It sent 45, then 25 blocks back to the translator with "fix" requests for
   problems that did not exist. The translator rewrote the text (100 "fix" history entries) and the same false
   blockers came back, because the text was already right. **This loop behaviour is still in `main`**
   (`Job.process_document`): any repeated false positive from a future check will waste money the same way.
3. **Unneeded rewrites of correct text.** Each "fix" changes a sentence that was fine, which adds review work and a
   small risk of new mistakes.
4. **Bulk accept.** The 120 agent changes were accepted in 53 seconds, which is too fast to read them. Nothing wrong
   was released, but the button makes it easy to accept unread AI changes. (Risk R9.)

### Did the release gate work?

**Yes.** The job is still `waiting_review`. The approve endpoint refuses while a blocker is open (`app.py approve`,
409), and `n_release` refuses again (`ReleaseBlocked`). No `approval.json`, no stamped file, no download exists.
Only the watermarked "PREVIEW - NOT CERTIFIED" PDF was built.

### Cost of the problem

| Part | Cost | Share |
|---|---|---|
| First pass (intake, glossary, translate, proofread, QA, format) | $1.57 | 64 % |
| Loop 1 + loop 2 (translator $0.47, proofreader $0.19, QA $0.20) | **$0.87** | **36 %** |

### Actions (in the roadmap)

| Action | Phase |
|---|---|
| Loop stop rule: no loop for a finding that repeats unchanged after a fix; deterministic findings of the same code on the same tokens go to the human, not back to the model | 8 (moved earlier) |
| Loop only on finding types the translator can fix | 8 |
| Re-run today's checks over old jobs to clear stale blockers (optional admin command; never changes text) | 8 |
| "Accept all" asks for confirmation and shows the count; figures/IDs changed by agents are highlighted | 7 |
| Measure validation false-positive rate per check on golden + real jobs (flag resolution category, D8) | 8 |

---

## Part B. Cost analysis (start now, in Phase 8)

### Where the money goes (3 real jobs, 17 pages)

| Agent | Share of cost | Main driver |
|---|---|---|
| Translator | 26-42 % | **Output tokens** (incl. adaptive thinking at effort "high"): 44,911 output tokens on the $2.44 job ≈ $0.90 |
| Proofreader + QA | 28-35 % | Input: each gets the full source + translation of every unit (same content twice) |
| Intake + zoom | 15-29 % | Output tokens of the page transcription (26,190 on 6 pages) |
| Glossary | 4-13 % | Output (2,800-3,600 tokens) |
| Formatter | 4-8 % | Input 10-14k characters of excerpts, output decisions for every block |

### Inefficiencies found (evidence)

| # | Finding | Evidence | Fix idea | Risk | Phase |
|---|---|---|---|---|---|
| C1 | Loops on false positives | Part A: $0.87 of $2.44 | Loop stop rule | Low | 8 |
| C2 | Payload JSON is pretty-printed | `call_agent` uses `json.dumps(indent=1)`; compact JSON is 13-21 % shorter for translator/proofreader/QA/formatter user messages | `separators=(",",":")` | Very low (needs golden check) | 8 |
| C3 | Same source + translation sent to proofreader and to QA | per-unit user messages 11-18k chars each | Experiment: merged review pass | **High** (quality) | 12 (lab first) |
| C4 | Translator effort "high" with adaptive thinking | Output tokens incl. thinking; config `translator.effort=high` | Experiment: effort medium on golden | Medium | 8 (lab) |
| C5 | Formatter called for every block | 1-2 calls per document, 4-8 % | Rules first, model only for unclear blocks | Medium (layout) | 12 |
| C6 | Loops re-send only the blocks being fixed, not whole units | `process_document` (`only=set(fixes)`) | No change needed | — | — |
| C7 | Glossary in the system prompt → cache is per job | `lang_vars` puts `{glossary}` in the system prompt | Acceptable: cache works inside a job (cache reads present). Moving the glossary to the user message would allow cross-job caching but changes prompts; low value at current volume | — | not planned |
| C8 | Vision on every page even with a text layer | `ocr.PageScan.text_layer`, intake always sends the image | Experiment on native PDFs without tables | Medium | 12 (lab) |
| C9 | Validation retries | `retries=0` on all 35 calls | No problem found | — | — |
| C10 | No per-unit checkpoint | `steps.translate` saves only after all units; SPEC §5.5 says finished units are kept (**doc/code mismatch**) | Save after each unit (needed for pause/resume too) | Low | 10 |

### Cost metrics to track from Phase 8

- AI cost per page and per approved document (`llm_usage` + `jobs.pages`).
- Share of cost in loops (sum of calls after the first `qa_loop` event).
- Output vs input token share per agent.
- Payload characters per block per agent.
- Review time per page and edits per page (human cost).
- Total cost per approved document = AI cost + review minutes × an hourly rate the office provides (optional).
