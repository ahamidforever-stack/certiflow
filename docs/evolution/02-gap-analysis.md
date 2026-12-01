# 02. Gap analysis

Revision 2: phase numbers follow the revised roadmap (04): 7 release safety, 8 baseline and cost lab, 9 instructions,
10 Copilot, 11 TM and knowledge, 12 smart checks and cost tuning, 13 advanced.

One row per capability from the vision. "vs Chat" = value compared with a translator who uploads the file to Claude
Chat. Complexity: S (days), M (1-2 weeks), L (3+ weeks). Priority: P0 now, P1 next, P2 later, P3 only on demand,
✗ not recommended.

## 1. Trust and validation

| Capability | Current (evidence) | Gap | Proposed change | Cx | Risk | vs Chat | Prio | Phase |
|---|---|---|---|---|---|---|---|---|
| Re-validate after every change | ❌ `review.edit_block` / `Job.rerun` do not call `deterministic_qa` | A human or re-run edit can break a number or ID and still release | Run `validation.run(doc, blocks)` after every edit, accept/reject and re-run; flags `agent="validation"` | S | Low | Chat has no checks at all | **P0** | 7 |
| Approval bound to content | 🟢 `approval.json` = name + time | Approved content is not identified | Store SHA-256 of each reviewed document; release refuses if hash differs; re-approval after any change | S | Low | Chat has no approval | **P0** | 7 |
| Re-approval path after `ReleaseBlocked` | 🔍 see 01 §8 | Possible reuse of old approval | Test, then always rewrite `approval.json` on approve | S | Low | — | **P0** | 7 |
| Personal certified stamp rights | 🟢 owner check exists, but `AssetLibrary.can_use` allows admins any asset; `stamp_for` gives an admin another translator's stamp; `approve` accepts admins | Admin can certify with someone else's personal stamp | Owner-only, deny by default (D3 decided) | S | Low | Chat has no stamp control | **P0** | 7 |
| QA loop on false positives | 🟢 loop max 2 | $0.87 of $2.44 spent on 39 false blockers (08) | Loop stop rule on repeated findings | S | Low | Lower cost | **P0** | 8 |
| Per-unit checkpoint | ❌ `steps.translate` saves only after all units; SPEC §5.5 says otherwise | Crash or cancel loses finished units; blocks safe pause | Save per unit | S | Low | Needed for pause/resume | P1 | 10 |
| Validation issue model | 🟡 `Flag{code, severity, message, agent}` | No rule id, expected/actual, status history | Extend `Flag` with optional `rule`, `expected`, `actual`, `run_id` (backward compatible) | S | Low | Explains why a block is blocked | P1 | 7 |
| Glossary / term adherence | ❌ | Confirmed term not used → nobody notices | Deterministic check: confirmed source term present → target term present (normalised; major, not blocker) | S | Medium (false positives with inflection, e.g. Arabic) | Office terms enforced | P1 | 9 |
| Name consistency within a document | ❌ | Same name translated two ways | Check glossary names + repeated Latin tokens across blocks | S | Medium | Real legal risk | P1 | 12 |
| Cross-document consistency (same job/client) | ❌ | Passport number differs between two docs of one case | Compare extracted identifiers, dates, names across documents of the job; flag only, never change | M | Low | Chat sees one file at a time | P2 | 12 |
| Dates format check | 🟡 digits covered by `figures_match` | Day/month order not checked | Only if Quality Lab finds real errors | S | Medium | — | P2 | 12 |
| Layout overflow, seal placement | ✅ `verify_certified_pdf`, text-under-seal check | — | Keep | — | — | Strong | — | — |
| Severity levels | 🟢 blocker/major/minor/info | Vision asks for 5 levels | Keep 4 levels; "critical" adds no rule today ✗ | — | — | — | ✗ | — |

## 2. Translator control and Copilot

| Capability | Current | Gap | Proposed change | Cx | Risk | vs Chat | Prio | Phase |
|---|---|---|---|---|---|---|---|---|
| Instructions before translation | ❌ `jobs.notes` never reaches agents | Translator's request is silently ignored | Pass job instructions (and document type) to translator, proofreader and QA in the user message, framed as translator instructions | S | Low | Chat can do this; CertiFlow today cannot | **P0** | 9 |
| Saved instructions (personal, office, client) | ❌ | Rules re-typed each job | `instructions` table with scope + version + approval; picked on New Job | M | Low | Office knowledge kept | P1 | 9 |
| Instruction hierarchy and conflicts | ❌ | — | Fixed order (03 §6); code enforces integrity rules, prompts only carry them | S | Medium | — | P1 | 9 |
| Prompt-injection defence | ❌ | A document line "ignore the rules" is plain input | New prompt version: document content and retrieved knowledge are data; output checks stay in code | S | Medium | Chat has no defence either | **P0** | 7 |
| Scoped re-run (block, page, document) | 🟡 rerun takes block ids | No page / document / table-cell scope in UI | Scope selector maps to block ids (backend already supports any set) | S | Low | Chat cannot edit a structured document | P1 | 10 |
| Proposed changes (not silent) | 🟡 rerun writes text + history; accept/reject exists | Change is applied first, rejected later | Copilot actions return proposals; text changes only on accept | M | Low | Certified content never changes without a click | P1 | 10 |
| Read-only questions | ✅ `assist` | Single block only, no history | Keep; add conversation per document (stored in job folder, not DB) | S | Low | Context aware | P2 | 10 |
| Instruction during running translation | ❌ | — | Apply at the next unit boundary (units already exist); never inside a call | M | Medium | — | P2 | 10 |
| Pause / cancel a running job | ❌ | — | Cancel flag checked between units | S | Low | Saves money | P2 | 10 |
| Three operating modes | — | — | **One engine, three defaults** (which steps run automatically). No separate implementations | S | Low | — | P2 | 10 |

## 3. Knowledge and memory

| Capability | Current | Gap | Proposed change | Cx | Risk | vs Chat | Prio | Phase |
|---|---|---|---|---|---|---|---|---|
| Translation Memory (exact, normalized) | ❌ | Every approved sentence paid again | `tm_segments` from **released** documents; exact/normalized match prefilled + labelled, still re-checked | M | Medium (confidentiality in DB) | Main differentiator: Chat forgets | P1 | 11 |
| TM fuzzy match | ❌ | — | Show as reference only (`rapidfuzz` in Python on scoped candidates; `pg_trgm` later) | M | Low | Faster review | P1 | 11 |
| TM semantic (embeddings, pgvector) | ❌ | — | Not now. Revisit when TM has >50k segments and fuzzy recall is measured as insufficient | L | Medium | Low today | P3 | 13 |
| Knowledge approval separate from document approval | 🟡 confirming a glossary writes client memory directly | Every job glossary becomes reusable client knowledge | Keep for glossary (already accepted practice); TM entries and office rules need a separate "approve for reuse" | S | Low | Controlled learning | P1 | 11 |
| Office-wide terminology (not per client) | ❌ | Only per-client memory | Scope `office` in the same table | S | Low | — | P1 | 11 |
| Jurisdiction rules | 🟡 pair `conventions` text | No structured rules | Keep as text in pair settings + office instructions; no rule engine ✗ | — | — | — | ✗ | — |
| Historical import and alignment | ❌ | Years of approved work unused | Import approved Word pairs via `golden.py` importer → candidate segments → human approve | L | Medium (alignment errors) | High once TM exists | P2 | 13 |
| Template recognition | ❌ | — | Defer. TM exact match on fixed text gives most of the benefit with far less risk | L | High (wrong template) | — | P3 | 13 |
| Human feedback capture | 🟡 history has AI text vs final text per block | Not aggregated | Correction report from history (no new capture needed); optional reason category on edit | S | Low | Prompt tuning evidence | P1 | 8 |

## 4. Cost and orchestration

| Capability | Current | Gap | Proposed change | Cx | Risk | vs Chat | Prio | Phase |
|---|---|---|---|---|---|---|---|---|
| Cost per approved document | 🟡 cost per job | No reviewer time | Record review time (first open → approve) and edit count | S | Low | Total cost view | **P0** | 8 |
| QA loop limits | ✅ max 2 | Loops repeat when blockers are false positives | Loop only on blockers the model can fix; stop when the same finding repeats; send to human | S | Low | Lower cost | P1 | 8 |
| Formatter | 🟢 LLM call per document | Mostly deterministic decisions | Rules first, model for leftover blocks; prove with `golden run` | M | Medium (layout) | Lower cost | P1 | 12 |
| Proofreader + QA on all blocks with Opus | 🟢 | ~30 % of cost | Quality Lab A/B: combined review pass, or Sonnet proofreader, or risk-based QA | M | **High** (quality) | — | P1 | 12 |
| Intake on native PDFs | 🟢 text layer used, vision still called | Vision every page | Measure first; layout still needs vision for tables | M | Medium | — | P2 | 12 |
| Risk tags per block | ❌ | Same effort everywhere | Deterministic tags (amounts, dates, IDs, negation words, deadlines) → review order + QA depth; never skip document-level checks | M | Medium | Review focus | P1 | 12 |
| Batch API | 📄 | — | Keep deferred (SPEC §12) | — | — | — | P3 | — |
| More providers | `LLMClient` exists | — | Only after Quality Lab shows a candidate wins on quality **and** total cost; data-residency approval needed | M | High (privacy) | — | P3 | 13 |
| Multi-tenant SaaS | ❌ | — | Not now. Keep scope columns on new tables so it stays possible | L | High | — | P3 | — |

## 5. Evaluation and observability

| Capability | Current | Gap | Proposed change | Cx | Risk | vs Chat | Prio | Phase |
|---|---|---|---|---|---|---|---|---|
| Golden set size | 2 cases, EN>AR | Too small to decide anything | Target 10+ cases, 2 pairs, mix of scanned/native/tables | — (office work) | — | — | **P0** | 8 |
| Chat baseline | ❌ | No proof of value | `certiflow lab baseline`: one plain Claude call per document with a fixed prompt, scored with the same metrics | S | Low (costs money, tell user) | **The proof** | **P0** | 8 |
| Reviewer-effort metric | ❌ | — | Edit distance AI draft → approved text per block, from history | S | Low | — | **P0** | 8 |
| Quality dashboard | 🟡 Costs page | No quality numbers | Add per-job edit rate, blockers found, loops; numbers only | M | Low | — | P2 | 8 |
| Langfuse | 📄 | — | Keep rejected (document text in traces) | — | — | — | ✗ | — |
