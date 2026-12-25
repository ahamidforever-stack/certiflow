# Phase 13 handover: workflow management and integrations

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:**
- **Workflow:** assignment of jobs to translators and reviewers, deadlines and service levels on a working calendar,
  priorities, notifications, and an operations dashboard.
- **Integrations:** a reliable framework for connecting CertiFlow to other systems:
  - accounting
  - a translation management system (TMS), if the office uses one
  - document storage
  - a public API with outgoing webhooks

This file is self-contained.

**Depends on:** Phases 1–5, running. **Optional, used when present:**

| Phase | What this phase uses |
|---|---|
| 7 | review time |
| 10 | second reviewer |
| 11 | certificates in deliveries |
| 12 | orders, invoices, payments, due dates |

Build so all of them are optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** This phase adds:
   - `certiflow/workflow/` (assignment, deadlines, calendar, notifications)
   - `certiflow/integrations/` (outbox, adapters, API keys, webhooks)
   - a migration, screens and settings
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   report every difference.
3. **Feature flags:** `workflow.enabled` and `integrations.enabled` (default `false`). With both off, nothing
   changes.
4. **Which external systems to connect is the office's decision.** Build the adapter framework and a **generic**
   adapter (CSV and REST/webhook). Then write specific adapters **only** for the systems the office names: its
   accounting package, its TMS, its storage. Do not guess which systems they use.
5. **Never lose or duplicate an external action.** All outgoing integration calls go through a **transactional
   outbox** with idempotency keys and retries (section 6).
6. **Secrets** (API tokens, OAuth refresh tokens) live in the environment or a secret store, encrypted at rest in the
   database if stored there. They never go in git or logs.
7. **No staff performance rankings.** Workload and turnaround are shown to manage the work, not to rank people. This
   is consistent with Phase 7.
8. **Work on a branch** (`feature/workflow-integrations`), one commit per step of section 10, and open a PR at the
   end.

---

## 1. Goal

- **One place for all work.** Everyone sees:
  - what is waiting for them (glossary confirmations, scan decisions, reviews, second reviews, client actions)
  - what is due when
  - what is at risk of being late
- **Fewer late jobs:**
  - deadlines on a real working calendar (UAE working week, office hours, public holidays)
  - an at-risk warning early enough to act
- **Fair, fast assignment:** suggestions based on the language pair, availability and current load.
- **No retyping between systems:**
  - invoices and payments flow to accounting
  - jobs can arrive from and return to a TMS
  - released packages can be filed to the office's document storage automatically

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Job states and gates | `pipeline/job.py`, status enum, interrupts (glossary, review; Phase 10 scan check and second review) | every point where a person must act ("human tasks") |
| Users and roles | `certiflow/web/db.py`, Phase 5 | roles, active flag; add skills and availability |
| Events | the audit log, SSE events | the hook to emit workflow events and outbox messages |
| Celery | `certiflow/web/tasks.py` | add beat schedules (deadline checks, outbox dispatcher, email intake) |
| Orders, invoices (Phase 12) | `orders`, `invoices`, `payments` | the events to push to accounting |
| Notifications (Phase 12) | `certiflow/notify/` | reuse the channel adapters for staff notifications; create the module if Phase 12 is absent |
| Cost and quality dashboards (Phases 5, 7) | admin pages | the layout pattern for the operations dashboard |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. Human tasks, assignment and queues

### 3.1 Tasks (`certiflow/workflow/tasks.py`)
Every point where the pipeline waits for a person creates a **task**:

| Task kind | Created when | Done when |
|---|---|---|
| `confirm_glossary` | the job reaches the glossary gate | the glossary is confirmed |
| `scan_decision` | the job reaches the Phase 10 scan gate | all decisions made |
| `review` | the job reaches review | first approval |
| `second_review` | the Phase 10 high-stakes first approval | second approval |
| `order_confirmation` | a Phase 12 order arrives | the job is created or the order rejected |
| `client_action` | waiting for the client (Phase 12 names, re-accept) | the client acts; this task is **not** assigned to staff, only tracked |
| `dispatch` | a hard-copy delivery is needed | marked dispatched |
| `manual` | created by a person (for example "call the client") | marked done |

**How tasks are kept in step with the pipeline**
- Tasks are created and closed **by the pipeline events**, never by polling.
- **Idempotent:** one open task per (job, kind). Resuming a job does not duplicate tasks.
- A task stores the assignee (nullable), due time, priority, status (open / done / cancelled), and timestamps.

### 3.2 Skills and availability
- **Skills:** per user, a list of language pairs they may confirm, review or certify, for example `en→ar`, `ar→en`,
  `fr→ar`. Optionally the document types they specialise in (Phase 8 ids).
- **Availability:** working days and hours (defaults from the office calendar), absences (leave, with dates), and a
  daily capacity in pages (optional).
- **Certification rights:** the `certified_translator` role plus the pairs they hold a licence for. Only these users
  can be assigned `review` / `second_review` for that pair. Enforce this at approval too.

### 3.3 Assignment (`certiflow/workflow/assign.py`)
- **Modes** (setting `workflow.assignment`):
  - **`manual`** (default): a manager assigns; the system **suggests**.
  - **`suggest_and_confirm`:** the top suggestion is preselected.
  - **`auto`:** the task is assigned automatically to the top suggestion, and the manager can reassign.
- **Suggestion score** (higher is better), deterministic and explainable (the reasons are shown):
  - **Must:** the user has the required skill and role; is available within the due window; is not the first
    approver for a `second_review`.
  - **Load:** fewer open pages or tasks due before this one's due time.
  - **Continuity:** the same user who handled the client's or case's previous job (Phase 9 case or Phase 12 org)
    gets a bonus.
  - **Document type speciality:** a bonus.
- **Reassignment** at any time, with an optional reason; the old assignee is notified.
- **Claiming:** unassigned tasks in "My queue → Available" can be claimed by any eligible user (setting
  `workflow.allow_claim`, default `true`).

### 3.4 Queues (screens)
- **My work:** my open tasks, sorted by due time, then priority, with filters. One click opens the right screen
  (glossary gate, review editor, …).
- **Team board:**
  - all open tasks by state column (glossary / scan / review / second review / client / dispatch)
  - swimlanes by assignee or by due day
  - drag-and-drop reassignment, for managers
- **Unassigned:** tasks without an assignee, with suggestions.

---

## 4. Deadlines, calendar and service levels

### 4.1 Calendar (`certiflow/workflow/calendar.py`)
- **Office working week and hours:**
  - setting `workflow.calendar.week`, for example Monday–Friday, as configured by the office (the UAE federal
    working week has been Monday–Friday since 2022; the office sets its own)
  - `hours`, for example 09:00–18:00, in the time zone `Asia/Dubai`
- **Public holidays:** a table edited by admins. Some holidays move with the lunar calendar and are announced late, so
  they **must be editable**. Optionally import an iCal feed (setting).
- **Functions:**
  - `add_working_time(start, hours)`
  - `working_hours_between(a, b)`
  - `next_working_moment(t)`

  With unit tests across weekends, holidays and day ends.

### 4.2 Due dates and service levels
- **Job due date:**
  - from a Phase 12 order: the urgency and quote estimate
  - from staff: set on the new-job screen
  - from a service-level rule: `sla_rules` by client, urgency and pages, for example "standard: 2 working days up to
    10 pages, plus 1 day per extra 10 pages"
- **Task due times:** derived from the job due date by **stage budgets** (setting `workflow.stage_budget`). For
  example, the glossary must be confirmed within 10 % of the job window, and review starts no later than 60 % of it.
  Tasks show their own due time.

### 4.3 At-risk prediction (`certiflow/workflow/eta.py`)
- **Estimate the remaining time** of a job from:
  - **Machine time:** median pipeline time per page for the language pair, from the audit log history, multiplied by
    the remaining pages and stages.
  - **Human time:** median waiting plus working time per task kind, from the task history (and the Phase 7 review
    time if present).
- **Status:**
  - **`at_risk`:** expected finish + margin (`workflow.risk_margin_hours`, 2) > due date
  - **`overdue`:** past the due date
- **Checking:** a Celery beat job every 15 minutes, plus on every task change. Status changes trigger notifications
  (section 5).
- **Reasons shown:** for example "waiting for glossary confirmation for 5 h", or "review not started; 18 pages".

---

## 5. Notifications (staff)

- **Channels:** in-app (a bell icon with unread count, delivered via the existing SSE), email, and optional chat
  webhooks (a generic incoming-webhook adapter for the office's chat tool, if it uses one).
- **Events:**
  - a task was assigned to you, or reassigned away from you
  - a task is due soon (settable lead time)
  - at risk; overdue
  - a job failed (pipeline error)
  - a second review is needed
  - the client acted
  - an order arrived (to managers)
- **Preferences:**
  - per user and event: in-app, email, chat
  - quiet hours (no email outside working hours, except "overdue")
  - a daily digest option
- **Content:** job id, client name (as stored), due time, link. **No document text.**

---

## 6. Integration framework (`certiflow/integrations/`)

### 6.1 Transactional outbox
- **Writing:** a business event (for example `invoice.issued`, `payment.received`, `job.released`,
  `job.status_changed`) is written to `outbox_events` **in the same database transaction** as the change that caused
  it.
- **Dispatching:** a Celery beat dispatcher delivers events to each subscribed **integration** (adapter):
  - with an **idempotency key** = `event_id + integration_id`
  - **retries:** exponential backoff (1 min, 5, 15, 60, 6 h), up to `integrations.max_attempts` (10)
  - after that, **dead-lettered**, with an admin alert and a "retry" button
- **Ordering:** per (integration, entity) key, an event is delivered only after earlier events for the same entity.
  This is needed, for example, so that an invoice is created before its payment.
- **Integration log:** request and response metadata per attempt (status, time, error). Payloads are kept only as
  long as needed (setting); tokens and personal data are masked.

### 6.2 Adapter interface

```python
class Integration(Protocol):
    kind: str                      # accounting | tms | storage | webhook | chat
    def handles(self, event_type: str) -> bool: ...
    def deliver(self, event: OutboxEvent, ctx: IntegrationContext) -> DeliveryResult: ...   # must be idempotent
    def health(self, ctx: IntegrationContext) -> HealthResult: ...
    # optional inbound side
    def poll(self, ctx: IntegrationContext) -> list[InboundItem]: ...
    def handle_webhook(self, headers: dict, body: bytes, ctx: IntegrationContext) -> list[InboundItem]: ...
```

**Configuration:** per integration instance in the `integrations` table:
- kind and adapter name
- non-secret settings as JSON
- secret references (environment variable names, or encrypted values)
- event subscriptions, enabled flag, health status

**OAuth adapters** store the refresh tokens encrypted (a key from the environment) and refresh them automatically.

### 6.3 Generic adapters (build these)
- **`webhook_out`:** POST JSON events to a URL, signed with HMAC-SHA256 (header `X-CertiFlow-Signature: t=…,v1=…`),
  with the timestamp and a 5-minute tolerance; the documented payload schema; retries as above.
- **`csv_export`:** a scheduled export (daily or monthly) of invoices, payments, jobs and customers in documented CSV
  layouts, to a download area or an SFTP target (optional). This is the fallback for any accounting system.
- **`storage_folder`:** copy released packages to a mounted folder or network share, with a naming pattern such as
  `{year}/{client}/{job_id}_{certificate_no}.pdf`.

### 6.4 Specific adapters (only for systems the office names)

| Kind | What it does | Notes |
|---|---|---|
| Accounting | create or update the customer; create the invoice (lines, VAT, number) and credit notes; record payments; mark invoices paid | map the tax codes and accounts in the integration settings; the CertiFlow invoice number stays the legal number unless the office decides otherwise |
| TMS | **Inbound:** receive projects or tasks (files, language pair, due date, client reference) as draft orders or jobs. **Outbound:** status updates and delivery of the released files back to the project | map the TMS client and service ids to CertiFlow clients; stamp choice still by staff |
| Storage | upload the released packages to the office's cloud storage (SharePoint, Google Drive, S3, …) | folder rules as `storage_folder` |
| Chat | post staff notifications to a channel | no document text |

For each named system:
1. Read the vendor's current API documentation.
2. Implement it against a sandbox account.
3. Record the API version used.

### 6.5 Public API and API keys
**Scope:** a versioned public API, prefix `/api/v1/public`, for partner systems and the office's own scripts:
- create a job or order (files plus parameters)
- read a job's status
- download the released files
- list certificates (Phase 11)

**API keys**
- **Creation:** created by admins, shown once, stored hashed (argon2).
- **Permissions:** scopes (`jobs:create`, `jobs:read`, `files:read`, `certificates:read`) and an optional client
  restriction (a key that may only act for one client).
- **Controls:** rate limits per key; expiry; last-used tracking; revocation.

**Inbound webhooks** from integrations use per-integration secrets and signature checks.

**Documentation:** generate the OpenAPI document for the public API separately (`docs/openapi-public.json`).

---

## 7. Operations dashboard
- **Now:**
  - open tasks by kind and age
  - jobs at risk and overdue, with reasons
  - unassigned tasks
  - today's and tomorrow's due jobs and pages
  - workload per person (open pages and tasks due in the next 2 working days), for balancing
- **Trends** (filters: period, pair, client, document type, urgency):
  - turnaround (received → released) in working hours: median and 90th percentile
  - on-time rate
  - time per stage (machine vs waiting for people)
  - throughput (pages per day)
- **Bottleneck view:** where jobs wait longest (for example "review waiting time is 60 % of turnaround for fr→ar").
- **Integrations health:** per integration, the status, last success, failures and dead letters.

All numbers link to the underlying jobs or tasks. There is no per-person productivity ranking: workload is shown
only to balance work.

---

## 8. Data model (Alembic migration)

| Table | Main columns |
|---|---|
| `user_skills` | user_id, source_lang, target_lang, can_review bool, can_certify bool, document_types JSON |
| `user_availability` | user_id, week JSON (days and hours, null = office default), capacity_pages_per_day null |
| `user_absences` | id, user_id, start, end, kind |
| `holidays` | date, name_en, name_ar, source (manual / ical) |
| `sla_rules` | id, scope JSON (client, urgency, document type), formula JSON, active |
| `tasks` | id, job_id null, order_id null, kind, assignee_id null, status, priority, due_at, created_at, started_at, done_at, done_by, note; unique open task per (job_id, kind) |
| `task_events` | id, task_id, kind (created / assigned / reassigned / claimed / done / cancelled), actor, at, data JSON |
| `jobs` (alter) | due_at, priority, risk_status (ok / at_risk / overdue), risk_reason, eta |
| `staff_notifications` | id, user_id, event, job_id, task_id, channel, created_at, read_at, sent_at, error |
| `notification_prefs` | user_id, event, channels JSON, quiet_hours JSON, digest bool |
| `integrations` | id, kind, adapter, name, settings JSON, secrets JSON (references or encrypted), subscriptions JSON, enabled, health, last_ok_at, last_error |
| `outbox_events` | id (uuid), type, entity_kind, entity_id, payload JSON, created_at |
| `outbox_deliveries` | id, event_id, integration_id, status (pending / ok / failed / dead), attempts, next_attempt_at, last_error, idempotency_key unique, delivered_at |
| `integration_log` | id, delivery_id, at, request_meta JSON, response_meta JSON, ok |
| `api_keys` | id, name, key_hash, prefix (shown in lists), scopes JSON, client_id null, created_by, created_at, expires_at, last_used_at, revoked_at |
| `inbound_items` | id, integration_id, external_id (unique per integration), kind, status, order_id or job_id, received_at |

---

## 9. Settings, API and screens

### 9.1 Settings (`config/agents.json`)

```json
"workflow": {
  "enabled": false,
  "assignment": "manual",
  "allow_claim": true,
  "timezone": "Asia/Dubai",
  "calendar": {"week": ["mon", "tue", "wed", "thu", "fri"], "hours": ["09:00", "18:00"], "ical_url": null},
  "stage_budget": {"confirm_glossary": 0.1, "review_start": 0.6},
  "risk_margin_hours": 2,
  "due_soon_hours": 4
},
"integrations": {
  "enabled": false,
  "max_attempts": 10,
  "payload_retention_days": 30,
  "public_api": false
}
```

The office confirms the working week, hours and holidays.

### 9.2 Staff API (selection)
**Tasks**
- `GET /api/tasks?mine=1|unassigned=1|kind=&due_before=`
- `POST /api/tasks/{id}/assign`, `POST /api/tasks/{id}/claim`, `POST /api/tasks/{id}/done` (manual tasks only;
  pipeline tasks close by events), `POST /api/tasks` (manual task)
- `GET /api/tasks/{id}/suggestions`

**Users, calendar and deadlines**
- `GET/PATCH /api/users/{id}/skills|availability|absences`
- `GET/POST/DELETE /api/holidays`, `GET/POST/PATCH /api/sla-rules`
- `PATCH /api/jobs/{id}` (due_at, priority)

**Notifications and dashboard**
- `GET /api/notifications`, `POST /api/notifications/read`, `GET/PATCH /api/me/notification-prefs`
- `GET /api/ops/summary`, `GET /api/ops/trends`

**Integrations and API keys**
- `GET/POST/PATCH /api/integrations`, `POST /api/integrations/{id}/test`
- `GET /api/integrations/{id}/deliveries?status=`, `POST /api/outbox/deliveries/{id}/retry`
- `GET/POST /api/api-keys`, `POST /api/api-keys/{id}/revoke`

**Public API:** `/api/v1/public/...` (section 6.5) and `POST /api/integrations/{id}/webhook` (inbound).

### 9.3 Screens (EN and AR; RTL-safe)
- My work, the Team board, Unassigned.
- Job page: due date, priority and risk with the reason; the task timeline.
- The Operations dashboard.
- **Admin:**
  - skills and availability per user, absences
  - holidays, SLA rules
  - integrations (configure, test, health, deliveries, dead letters, retry)
  - API keys
- Notification bell and preferences.

---

## 10. Implementation order (one commit each; tests after each)

1. **Settings, flags, migration** (workflow tables).
2. **Calendar functions,** with thorough unit tests; holidays admin.
3. **Tasks from pipeline events** (create and close, idempotent), and the job page task timeline.
4. **Skills and availability;** the assignment suggestions and modes; claim and reassign; approval rights enforced
   per pair.
5. **Due dates:** SLA rules, stage budgets, ETA and risk; the beat job.
6. **Staff notifications** (in-app via SSE, email), preferences, digest.
7. **Screens:** My work, Team board, Unassigned; the Operations dashboard.
8. **Outbox,** dispatcher, retries, ordering, dead letters, the integration log; the admin integrations screen.
9. **Generic adapters:** `webhook_out`, `csv_export`, `storage_folder`.
10. **Public API** with API keys and scopes; the separate OpenAPI document.
11. **Specific adapters** for the systems the office names (one commit each), against vendor sandboxes.
12. **Docs:**
    - `docs/SPEC.md` (status row and a section), README, developer guide
    - adapter how-to, webhook signature verification example, CSV layouts
    - update this file with the final names

---

## 11. Tests and acceptance criteria

**Unit tests**
- **Calendar:**
  - adding 10 working hours on a Thursday afternoon crosses the weekend correctly
  - a holiday is skipped
  - time zone handling and day-boundary edge cases
- **Assignment:**
  - users without the pair skill are never suggested
  - a first approver is never suggested for the second review
  - the load and continuity bonuses order the suggestions as expected
- **ETA and risk:** with fixture history, a job becomes `at_risk` at the right time, and `overdue` after the due date.
- **Outbox:**
  - an event is written in the same transaction (a rollback leaves no event)
  - a delivery is retried with backoff, then dead-lettered
  - the idempotency key prevents duplicates when the dispatcher runs twice
  - per-entity ordering holds
- **Webhook signature:** generation and verification, with the tolerance window.
- **API keys:** stored hashed; scopes enforced; a client-restricted key cannot read other clients' jobs; revoked and
  expired keys are rejected.

**Pipeline and integration tests**
- **A job through all gates** creates and closes the right tasks once each, including after a crash and resume.
- **Approval rights:** approval by a user without certification rights for the pair is rejected.
- **`webhook_out`** against a local test server: the events arrive signed, in order, exactly once after simulated
  failures.
- **`csv_export`:** the files match the documented layouts.
- **Flags off:** the existing suite passes unchanged.

**Acceptance criteria**
- Every waiting point in the process appears as a task with an owner (or is visibly unassigned) and a due time.
- Jobs at risk are flagged with a reason before they are late, and the right people are notified.
- No integration event is lost or applied twice. Failures are visible, with a retry.
- The office's named systems receive invoices, payments and/or deliveries without manual retyping.

---

## 12. Out of scope
- Payroll or translator pay calculations.
- Full project management (Gantt charts, resource planning beyond the workload view).
- Adapters for systems the office does not use.

## 13. Definition of done
- [ ] All steps of section 10 merged behind the flags.
- [ ] The existing suite passes with the flags off; new tests pass; frontend build passes.
- [ ] Office calendar, holidays and SLA rules configured.
- [ ] Specific adapters tested against vendor sandboxes, then switched on for production.
- [ ] EN and AR for all new screens; RTL checked.
- [ ] Docs updated (including the public API and webhook docs).
- [ ] **A final report:** deviations from this design, the integrations built and their API versions, the calendar
      and SLA settings, and what remains.
