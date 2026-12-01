# 09. Exception-based review and the Issue Resolution Engine

**Product principle:** CertiFlow automates the work and shows the translator only the decisions that need their
professional judgement. The mandatory human final review and the certified approval stay.

Status: proposal (revision 3). Nothing implemented.

## 1. How issues work today [Fact]

| Step | Today | Evidence |
|---|---|---|
| Detection | Deterministic checks (`qa_auto`) + AI QA (`qa`) + intake flags (`intake`, `intake_zoom`) create `Flag`s on blocks | `steps.qa`, `steps._to_block`, `_zoom_uncertain` |
| Classification | Only severity (blocker/major/minor/info) and a free `code` | `model.Flag` |
| Duplicates | None removed. The AI QA receives the automated findings and may repeat them; the same token in 5 blocks = 5 flags | `steps.qa` payload `automated_findings` |
| Correction | Pipeline: blockers go back to the translator for **all** blocker codes, max 2 loops, no progress check | `Job.process_document` |
| Closure | A flag closes **only** when someone clicks Resolve (blockers need a comment), or when QA runs again on that block. Editing the text and fixing the problem does **not** close it | `review.resolve_flag`, `review.edit_block` |
| AI changes | Every translator-fix and proofreader change is listed as "to check"; the readiness card counts them as a step that must reach zero | `Checklist.tsx` `edStepChanges`, `pendingChanges` |
| What really blocks approval | Only open **blockers** (API). Pending changes and warnings do not block | `app.py approve`, `_open_blockers` |
| Audit | Each click recorded (`review_change`, `review_flag`, `review_edit`) | `_review` in `app.py` |

**So the burden is partly self-made by the UI:** the API needs only blockers cleared, but the editor presents every
AI change and every warning as work, and a fixed problem stays "open" until clicked.

### Measured on the $2.44 job (offline simulation, numbers only)

| What the translator faced | Count | Why |
|---|---|---|
| Blockers, each needing a comment | 39 on 25 blocks | False positives of old checks (08) |
| AI changes listed "to check" | 120 | **100** were translator "fixes" from the false-positive loops; 20 proofreader changes |
| Warnings listed | 24 | 10 different codes; intake flags on 3 pages |
| What the translator did | 120 accepts in 53 s (Accept all) | Too many items to read |

Same job under the proposed policy, with today's checks [Simulation, not a promise for other jobs]:

| Item | Result |
|---|---|
| Blockers | 0 (today's checks) |
| Fixed automatically | 6 punctuation spacing findings (deterministic) |
| Info in the summary only | ≈ 13 (AI minors, text under stamp ×3) |
| AI changes needing a look | ≈ 3-5 (proofreader "accuracy" ×2, "omission" ×1, plus any that change figures/IDs); the 100 loop changes would not exist |
| Decisions | ≈ 4-6 groups: source reading on 3 pages, leftover source-script text (1 group), the meaning-related proofreader edits |

**Challenge to the brief:** the biggest gain does not come from a clever resolution engine. It comes from
(1) **not creating false issues** (calibrated checks, loop stop rule), (2) **not presenting automatic changes as
to-dos**, and (3) **closing issues by re-checking, not by clicking**. Grouping by token helped little on this job
(39 flags → 34 token groups); grouping by rule helps more (39 → 2). The engine below is mostly policy and code we
already have, not a new agent.

## 2. Design: one policy, no new agent, no new service

New module `certiflow/issues/` (pure code). It uses the existing checks, the existing translator/QA agents for scoped
fixes, and the existing `Flag` and `HistoryEntry` structures (extended, backward compatible).

```mermaid
flowchart TB
  D[Detect: deterministic checks, AI QA, intake] --> N[Normalise + deduplicate + group]
  N --> C[Classify by policy table]
  C -->|auto_fix| AF[Deterministic correction] --> RV[Re-validate]
  C -->|ai_fix| AI[Targeted fix on affected blocks only, max attempts, progress check] --> RV
  C -->|info| SUM[Quality summary only]
  C -->|judgement| DEC[Decision card, grouped]
  C -->|blocker_unfixable| BLK[Blocker card]
  RV -->|check passes| AR[Auto-resolved with evidence]
  RV -->|same finding again / no progress| ESC[Escalate: decision or blocker card]
  DEC --> HUM{{Translator: fix / suggest fix / not an error / accept as is}}
  BLK --> HUM
  HUM -->|edit or accepted fix| RV
  HUM -->|not an error / accept as is + reason| OV[Override recorded, not 'fixed']
  AR --> AUD[(Audit + history)]
  OV --> AUD
```

### 2.1 Issue states (extends `Flag`, old files still load)

| State | Meaning | Who sets it | Shown |
|---|---|---|---|
| `open` | The problem exists now | detection | depends on tier |
| `auto_resolved` | A correction was made and the **check that found it now passes** | engine, with evidence (rule + run id) | history only; count in summary |
| `fixed` | The translator edited, the check re-ran and passes | engine after re-validation | history only |
| `not_an_error` | A human says the finding is wrong (false positive) + reason | translator | history; feeds the false-positive metric |
| `accepted_as_is` | A human keeps the text knowingly + reason | translator | history; listed in the approval record |
| `superseded` | The block changed and the finding no longer applies (AI QA finding on changed text, re-verified) | engine | history only |

New optional fields: `status`, `cls` (auto_fix / ai_fix / judgement / info / blocker), `group`, `evidence`,
`attempts`. `resolved` stays for compatibility (= status ≠ open). **Clicking is never recorded as "fixed"**: only a
passing re-check sets `fixed` or `auto_resolved`; a human decision without a passing check is an override.

### 2.2 Deterministic findings are state, not events

A deterministic finding is open **if and only if** its check fails on the current text. After any change (edit,
accept, reject, re-run, auto-fix) the checks run again on the changed blocks (Phase 7 re-validation). A fixed problem
closes itself; a broken one appears at once. This removes most Resolve clicks without any AI.

AI QA findings cannot be re-checked for free. Rule: if the block text changed after the finding, a **targeted QA
re-check** of only that block runs (one small call, Phase 10); if the finding is not reported again it becomes
`superseded`. Until Phase 10, AI QA findings on edited blocks are marked "text changed since this finding" and
non-blocker ones stop interrupting.

### 2.3 Policy table (data, not code)

`config/issue_policy.json`, admin-overridable like `agents.json`. One row per finding code:

| Code (examples) | Class | Auto action | Max AI attempts | If unresolved | Tier |
|---|---|---|---|---|---|
| `space_before_punctuation`, `doubled_punctuation` | auto_fix | deterministic fix | — | info | summary |
| `empty_brackets`, `unbalanced_note_marks` | judgement | — | — | decision | decision |
| `missing_translation`, `not_translated` | ai_fix | translate the block | 1 | blocker | blocker |
| `table_shape` | ai_fix | translate the table again | 1 | blocker | blocker |
| `number_mismatch`, `figure_added`, `identifier_changed` | ai_fix | targeted fix request quoting the token | 1 | blocker | blocker |
| `leftover_source_script` | ai_fix | targeted fix | 1 | decision | decision |
| `low_confidence`, `illegible` (intake) | judgement | — | — | decision ("check the source reading"), grouped per page | decision |
| `covered_by_stamp` | info | — | — | disclosure | summary |
| AI QA blocker (meaning, omission, negation) | judgement | **no automatic rewrite**; Phase 10 prepares a proposal | — | blocker | blocker |
| AI QA major/minor | judgement / info | — | — | decision for major, summary for minor | by severity |
| term adherence (Phase 9) | ai_fix | targeted fix with the confirmed term | 1 | decision | decision |

Rules: no language in the table (per-language word lists stay in `profiles/data`); severity can only be raised by
the table, never lowered below what the check returns for figure/identifier codes.

### 2.4 False-positive prevention and detection

- **Prevention (most effective):** calibrate each check on the golden set and on all past jobs (`certiflow web
  recheck`, Phase 8) before it can raise blockers; per-profile exceptions (units, times, ordinals: already done for
  Arabic); suppress findings on `multilingual_duplicate` blocks and on note descriptions where a rule does not apply.
- **Duplicate removal:** an AI QA issue on the same block as a deterministic finding of the matching type is dropped
  (mapping table); identical findings across blocks form one group.
- **Detection:** "not an error" decisions are counted per rule. A rule whose false-positive rate passes a threshold
  is reported in the lab report for a developer to fix. **No automatic suppression of blocker rules**: a check is
  changed only through code + tests + golden.
- **Within one job:** a "not an error" decision on a group applies to every member of that group (same rule, same
  normalised token), recorded on each flag with the decider and reason.
- AI is never used to declare a deterministic blocker a false positive.

### 2.5 Corrections

- **Deterministic auto-fixes** only for typographic classes that cannot change meaning: space before punctuation,
  doubled punctuation (not ellipses). History actor `autofix`, reversible, counted in the summary. Never figures,
  identifiers, names or words. (Decision D9.)
- **Scoped AI fixes** reuse the translator with `fix_requests` (exists), but:
  - only for `ai_fix` codes;
  - only the affected blocks (never a unit or document);
  - attempts per issue limited (default 1);
  - **progress check:** after the fix, re-validate; if the same finding (code + detail) comes back, or the number of
    findings on the block did not go down, stop and escalate;
  - meaning-level AI QA findings are **never** rewritten automatically.
- **Never** a full-document retranslation because an issue was detected. Full retranslation only when a human asks
  (Copilot, document scope).

### 2.6 AI changes (tracked changes)

Proofreader and fix changes are already applied to the text, with history. New rule:
- **Low-risk changes are accepted automatically:** the change does not alter figures, identifiers, glossary names or
  negation words (per-profile list), its category is not `accuracy`/`omission`, and it is not large (similarity
  ≥ threshold). They stay visible in history and in "Show all changes", and can be rejected.
- **Material changes** form one decision group per category ("3 meaning-related edits by the proofreader") with a
  diff. (Decision D10.)
- A translator fix that closed a verified issue is accepted automatically unless it is material.

### 2.7 Human intervention policy

| Tier | What | Interrupts the translator? | Blocks approval? |
|---|---|---|---|
| Auto-resolved | Corrected and re-checked | No (count only) | No |
| Verified false positive / overridden | Human decision recorded | No | No |
| Info | Minor notes, disclosures | No (summary) | No |
| Decision | Needs professional judgement | Yes, as grouped cards | No, but the approval dialog lists any still open and asks for one confirmation (recorded) (D11) |
| Blocker | Critical and unresolved | Yes | **Yes** (as today) |

A blocker can be closed only by (a) a passing re-check, or (b) a certified translator's override with a reason. Both
are recorded differently.

## 3. Translator experience

Default flow: **Upload → Instructions → Automated translation → Automated correction and validation → Review →
Approval → Release.**

**Quality summary** at the top of the review screen and on the job page, per document, for example:

```
Checked 144 blocks · 6 fixed automatically · 0 blockers
Needs your decision (4):
  ▸ Source reading uncertain on pages 1, 3, 4        [Show on page]
  ▸ Source-language words left in 2 blocks          [Fix with AI] [Keep as is]
  ▸ 3 meaning-related edits by the proofreader      [Review edits]
13 notes for information                             [Show]
History of all checks and changes                    [Show]
```

- Readiness = **0 blockers**. The "agent changes" step leaves the readiness card (pending changes do not block
  approval in the API today).
- Each decision card acts on its whole group: one click for 5 identical findings.
- "Accept all" disappears for low-risk changes (they are already accepted); material changes are reviewed per group.
- Detail and full history stay one click away ("Show all issues", audit page).
- The translator still reads the translation: the summary does not replace the review of the text.

## 4. Metrics (added to 05)

| Metric | Definition | Source |
|---|---|---|
| Manual interventions per document | Human decision events: saved edits, accept/reject, decisions, overrides, Copilot accepts | audit events |
| Clicks per document | Review-screen actions counted in the browser (buttons, shortcuts), numbers only | UI counter → API |
| Automatic resolution rate | Issues ended `auto_resolved` / all issues detected | flags |
| False-positive rate | `not_an_error` decisions / issues shown to a human, per rule; plus lab labels | flags, lab |
| Unnecessary AI retry rate | Fix attempts whose finding came back unchanged or was later `not_an_error` / all fix attempts | audit + flags |
| Active review time | Seconds with the review tab visible and user input in the last 60 s (heartbeat), per job | UI → API (D7) |
| Critical errors escaping validation | Critical errors found by the blind human rating in approved lab output that no issue flagged | lab |
| Human correction effort | Edit distance AI text → approved text, % blocks edited | history (Phase 8) |

## 5. Where each part goes

| Part | Phase | Why there |
|---|---|---|
| Issue states, policy table, deterministic re-check as state, auto-close, dedupe, grouping, group decisions, override semantics, punctuation auto-fix, auto-accept of low-risk changes, quality summary, readiness change, approval confirmation of open decisions, interaction counter | **7** | Pure code + UI, no AI cost; fixes the daily pain now; builds on Phase 7 re-validation |
| Loop policy (ai_fix codes only, per-issue attempts, progress check, escalate), calibration with `recheck`, metrics (FP, retries, active time, clicks), critical-escape measurement in lab | **8** | Needs the lab and baseline; directly cuts loop cost |
| AI-assisted correction of judgement items as proposals ("Fix with AI", grouped), targeted QA re-check to close AI findings, pre-computed proposal for AI QA blockers | **10** | Uses the proposal machinery |
| Policy tuning from data (thresholds, which codes auto-fix), risk-based ordering, cross-document checks in the same engine, rule fixes from FP data | **12** | Needs weeks of real data |
