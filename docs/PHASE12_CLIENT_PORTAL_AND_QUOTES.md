# Phase 12 handover: client portal, quotes and intake channels

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:** a client-facing portal where clients:
- upload documents and get an instant quote
- accept it and pay, or are invoiced
- confirm name spellings
- follow the status and download the certified translation

The phase also adds intake by email and, optionally, WhatsApp. This file is self-contained.

**Depends on:** Phases 1–5, running. **Optional, used when present:**

| Phase | What it gives the portal |
|---|---|
| 6 | clients |
| 8 | document type detection for quotes |
| 9 | name confirmation, cases, authorities |
| 10 | scan precheck in the upload step; high-stakes option |
| 11 | certificate numbers on delivery |
| 13 | deadlines and assignment, accounting |

Build so all of them are optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** The portal is a **separate front end and API surface** for clients. It
   creates orders that become normal CertiFlow jobs after staff confirmation. The staff app and the pipeline stay as
   they are.
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   report every difference.
3. **Feature flag `portal.enabled`** (default `false`). With it off, nothing changes.
4. **Strict separation of clients and staff:**
   - separate authentication, separate session cookies, separate host (for example `portal.<office domain>`)
   - a client can only ever see their own organisation's orders
   - **no portal route returns staff-only data**: audit logs, QA flags, internal notes, other clients
5. **The stamp choice stays with the office.** The brief requires an explicit stamp choice with no default. Clients
   state the **purpose**; staff choose the stamp at order confirmation (section 5).
6. **Payments, prices, VAT and terms are the office's decisions.** Implement them as configuration and adapters. Do
   not hard-code a payment provider, prices or a VAT rate. Have the office confirm the legal texts (terms, privacy
   notice) and the data-protection requirements (UAE PDPL) with their adviser.
7. **Inbound files and messages are untrusted:** validate types and sizes, scan for malware, and never execute or
   render uploaded content as HTML.
8. **Work on a branch** (`feature/client-portal`), one commit per step of section 11, and open a PR at the end.

---

## 1. Goal

- **For clients:** order a certified translation in minutes, from a phone or computer:
  1. upload
  2. see the price and delivery time
  3. pay
  4. confirm the spelling of names
  5. get notified
  6. download
- **For the office:**
  - less admin: no retyping of orders, page counting or quote emails
  - fewer errors: language, page count and document type are detected automatically, names are confirmed by the
    client before translation, and poor scans are caught at upload
  - faster payment

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Job creation | `Job.create(...)`, `POST /api/jobs` | the parameters (languages, stamp, document type, client, case, authority, high-stakes); reuse the internal function, not the HTTP route |
| Language detection | Intake auto-detect, `profiles` | how to detect the source language cheaply before a job exists (OCR packs + script detection) |
| Page counting | `pypdf` / image counting in intake | pages per file |
| Status | job status enum, SSE events | map to client-friendly states (section 7) |
| Release package | `builder/package.py` | the files delivered, the zip |
| Auth | `certiflow/web/auth.py` (HMAC cookie, `X-CertiFlow` CSRF header) | reuse the pattern with a **separate secret and cookie name** for the portal |
| Frontend | `web/` (React, Vite, Tailwind, i18n EN/AR) | build the portal as a second Vite entry or app, `web/portal/`, sharing components and i18n |
| Phase 9 / 10 / 11 / 13 | as present | names, scan precheck, certificates, deadlines |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. Client accounts

- **Organisations and users:** a client **organisation** (a person counts as an organisation of one) has one or more
  **client users**.
  - **Roles:** `client_admin` (manages users, sees all orders and invoices) and `client_member` (sees own orders, or
    all if allowed).
  - **Link to the office's client list:** an organisation links to the Phase 6 `clients` row if present, else to a
    new `clients` table with the same shape.
- **Sign-up and login:**
  - email with a one-time code (OTP by email, 6 digits, 10 minutes), or a magic link
  - optional password plus TOTP 2FA for corporate accounts (setting)
  - rate limiting; a CAPTCHA on sign-up after N attempts (adapter; for example Cloudflare Turnstile or hCaptcha,
    chosen by the office)
- **Corporate accounts** (created or approved by staff) may get **pay on invoice** and negotiated price lists.
- **Account data:** name, email, phone (optional, for notifications), preferred language (EN or AR), billing details
  (company name, address, TRN for VAT invoices, if provided).
- **Deletion:** the client can request account deletion. Staff confirm; orders and invoices are kept as long as the
  law requires, then deleted by retention.

---

## 4. Ordering and quotes

### 4.1 Order flow (client side)
1. **Upload:** one or more files (PDF, JPG, PNG, HEIC, DOCX), drag and drop or phone camera.
   - Limits: per file `portal.max_file_mb` (default 50) and per order (default 300 MB).
   - Each file is malware-scanned (section 9) and analysed (section 4.2) at once.
2. **Order details:**
   - **target language(s)** and the **purpose / receiving authority** (Phase 9 list, or free text plus "Other")
   - **urgency** (standard / express / same day, as configured)
   - **delivery** (electronic / hard copy pick-up / courier)
   - an optional client reference and notes
   - optional **identity references** (passport or ID copies for name spelling, Phase 9)
3. **Instant quote** (section 4.3): price per item, total with VAT, estimated delivery date. Items flagged "needs
   review" (unclear language, poor scan, unusual document) show "price confirmed by our team within X hours" instead
   of a fixed price.
4. **Accept:** the client accepts the terms (a versioned text; acceptance recorded with time and version). Then:
   - **pay now** (section 6) or
   - **pay on invoice** (corporate accounts) or
   - **pay on confirmation**, when the quote needs review
5. **Name confirmation** (Phase 9, optional, setting `portal.client_confirms_names`):
   - after Intake and name resolution, the client is asked to confirm the spelling of each person's name in the
     target language
   - the client sees only the names, never the draft translation
   - they confirm or correct; a correction becomes a `confirmed` name with source `client`
   - a time limit applies, after which staff decide

### 4.2 Automatic analysis (`certiflow/portal/analyze.py`)
Per file, with no model calls by default, so it stays cheap:
- **Pages:** PDF page count; images count as 1; DOCX pages from conversion (LibreOffice) or an estimate from word
  count.
- **Words:** from the PDF text layer or OCR (Tesseract, fast mode), for pricing by word if configured.
- **Source language:** script detection plus OCR packs, reusing the Intake auto-detect.
  - The confidence is shown, and the client can correct it.
  - **Optional:** a cheap vision call when detection is unsure (setting `portal.analyze_with_model`).
- **Document type:** Phase 8 keyword detection, and the model fallback if `analyze_with_model`.
- **Scan quality:** Phase 10 precheck, with the grades and reasons shown to the client ("page 2 looks blurred, upload
  a clearer photo for a faster service").
- **Store** the analysis on the order item, for staff.

### 4.3 Pricing (`certiflow/portal/pricing.py`)
**Pricing rules are data** (`pricing` table, edited in the staff admin):

| Rule | Example fields |
|---|---|
| Base rate | per page or per word, by `source_lang`/`target_lang` (or language group), by document type (Phase 8), with a minimum per item |
| Urgency multiplier | standard 1.0, express 1.5, same day 2.0, with cut-off times (orders after the cut-off count from the next working day) |
| Extras | high-stakes checks (Phase 10), hard copy, courier, attestation services (if the office offers them), additional copies |
| Client price list | overrides per client organisation (negotiated rates) |
| Minimum order | per order |
| Discounts | promotional codes (optional) |
| VAT | rate and rules from settings (`portal.vat_rate`, `portal.prices_include_vat`), confirmed by the office |

**Calculation**
- Deterministic.
- **Every quote stores** the rule versions it used, so a later price change never alters an accepted quote.
- **Amounts:** use `Decimal` and integer fils/cents, never floats. Rounding follows settings.

**Delivery estimate:** from the urgency, the page count, the working calendar (Phase 13 if present; otherwise a simple
setting of working days and hours), and the current workload if Phase 13 provides it.

---

## 5. Staff confirmation (order → job)

- **Queue:** orders arrive in a new staff screen, **"Incoming orders"**.
- **Staff check and set:**
  - the source and target languages, and the document type
  - the **stamp** (required; no default, as in the brief): Certified or Office, guided by the purpose and the
    authority rules (Phase 9)
  - the authority, case, high-stakes setting and due date
  - any price change: the client must re-accept a higher price; a lower price applies directly
- **"Create job"** calls the internal `Job.create` with these values and links the job to the order.
  - Orders with a fixed quote and full analysis can be **auto-confirmed** (setting `portal.auto_confirm`, default
    `false`), except for the stamp, which always needs a staff decision unless a rule for that client and purpose is
    configured by an admin.
- **Rejection:** staff can reject an order with a message (for example "this document cannot be certified by us"),
  which triggers a refund if paid.

---

## 6. Payments and invoices

- **Provider adapter interface** (`certiflow/portal/payments/base.py`):

```python
class PaymentProvider(Protocol):
    def create_checkout(self, order_id: str, amount_minor: int, currency: str, customer: dict,
                        return_url: str) -> Checkout: ...          # hosted payment page URL + provider ref
    def verify_webhook(self, headers: dict, body: bytes) -> PaymentEvent: ...   # signature check
    def refund(self, provider_ref: str, amount_minor: int, reason: str) -> Refund: ...
```

- **Implementations:**
  - **`manual`:** bank transfer or cash at the office, marked paid by staff. Always available; the default.
  - **One online provider,** chosen by the office. Write the adapter for that provider only. Typical options in the
    UAE include international and local card gateways; do not pre-select one.
  - **Hosted payment pages only:** card data never touches CertiFlow (keeps PCI scope minimal).
- **Webhooks:**
  - signature verified; idempotent (the provider event id is unique)
  - the order moves to `paid` only on a verified webhook, never on the return URL alone
- **Currency:** AED by default (setting).
- **Invoices:** a tax invoice PDF per paid order (or a monthly statement for invoice clients). It shows:
  - the office's legal name, address and TRN, from settings
  - the client's details and TRN if provided
  - an invoice number in a sequential series (required for tax invoices), the date, the line items, VAT, and the
    total

  The office confirms that the invoice layout meets its tax obligations. With Phase 13, invoices can be pushed to the
  accounting system instead.
- **Refunds:** for rejected or cancelled orders, through the provider; recorded and shown on the invoice as a credit
  note.

---

## 7. Status, notifications and delivery

**Client-facing states** (mapped from job states; staff-only detail is never shown):

| Client state | From |
|---|---|
| `received` | order submitted |
| `awaiting_payment` | accepted, not yet paid |
| `awaiting_confirmation` | in the staff queue |
| `action_needed` | the client must do something: re-accept a price, confirm names, replace a page (Phase 10 decisions that need the client) |
| `in_progress` | job created and running (intake → review) |
| `ready` | released; download available |
| `dispatched` / `collected` | hard copy |
| `cancelled` | cancelled or rejected |

**Notifications** (`certiflow/notify/`, a channel adapter interface):
- **Email:** SMTP or a provider API, with templates in EN and AR. The office's sender domain is configured with
  SPF/DKIM (document this).
- **SMS / WhatsApp:** optional adapters, through the provider the office chooses.
- **Events:** order received, quote ready or changed, payment received, action needed, ready, dispatched.
- **Preferences:** clients choose their channels. Transactional messages only; no marketing without separate consent.

**Delivery**
- **Download page:** the released PDF, and the Word file if delivered (Phase 9 `output_formats`), plus the zip for
  multi-document orders.
  - Links are **time-limited** and signed (for example 7 days, renewable from the portal); downloads are logged.
  - With Phase 11, the certificate numbers and verification links are shown.
- **Hard copy:** status updates by staff; an optional courier tracking number field.
- **Data retention notice:** the portal says how long files are kept (from the retention policy), and offers "delete
  my files now" after delivery, with the office's legally required records excepted.

---

## 8. Intake channels

### 8.1 Email (`certiflow/intake/email.py`)
- **Mailbox:** a dedicated address (for example `orders@…`), polled with IMAP or the mail provider's API (adapter).
  Credentials are in the environment.
- **Per message:**
  - **Sender:** matched to a client user. Unknown senders get a reply with a link to create an account; the
    attachments are held for 7 days for that order.
  - **Attachments:** validated and malware-scanned, then analysed. A **draft order** is created; the language and
    purpose are read from the subject or body if stated (simple keyword rules), otherwise asked.
  - **Auto-reply:** a link to the draft order in the portal to complete the details, accept the quote and pay.
- **Safety:**
  - never follow links in emails, and never render email HTML in the staff app (show plain text)
  - an attachment over the limits, or of the wrong type, is rejected with a polite reply
  - spoofing: check the SPF/DKIM results in the headers, and treat unverified senders as unknown

### 8.2 WhatsApp (optional, `certiflow/intake/whatsapp.py`)
- **Through the WhatsApp Business Platform** via a provider adapter, with the webhook signature verified.
- **Flow:** the client sends photos or PDFs and gets back a link to the draft order, as for email. No pricing or
  payment inside the chat; the portal does that.
- **Rules:** the template messages must be approved in the provider console. Opt-in and consent are recorded.

---

## 9. Security and privacy

- **Hosting and access:**
  - the portal runs on its own host and sub-domain, with TLS
  - the staff app may stay internal
  - the portal API uses its own FastAPI app (`certiflow.portal.app:app`) with only portal routes
- **Data access:** every query is scoped by `organisation_id` from the session; add tests for cross-organisation
  access on every route.
- **Uploads:**
  - type checks by content (magic bytes), not by extension
  - images re-encoded and PDFs sanitised before preview
  - malware scan with ClamAV (a `clamd` container in compose); infected files are rejected and logged
  - stored in confidential storage with the job files
- **Previews:** rendered server-side to images; never embed uploaded PDFs or HTML directly.
- **Rate limits:** login, OTP, upload, quote, lookup.
- **Privacy:**
  - a privacy notice and terms (versioned; acceptance stored)
  - access/deletion requests handled through staff
  - data minimisation (only what is needed for the order)
  - the office confirms compliance with the UAE Personal Data Protection Law with its adviser
- **Audit:** order, quote, payment and delivery events, without document content.

---

## 10. Data model, settings and API

### 10.1 Tables (Alembic migration)

| Table | Main columns |
|---|---|
| `client_orgs` | id, name, client_id FK (Phase 6 clients), billing JSON (company, address, TRN), corporate bool, pay_on_invoice bool, price_list_id null, active |
| `client_users` | id, org_id, email unique, name, phone null, language, role, totp_secret_enc null, created_at, last_login_at, active |
| `client_sessions` | id, user_id, created_at, expires_at, revoked |
| `orders` | id, org_id, created_by, channel (portal / email / whatsapp), status, target_langs JSON, purpose, authority_id null, urgency, delivery, client_ref, notes, quote_id, job_id null, due_at null, created_at |
| `order_items` | id, order_id, file_ref, filename, mime, pages, words, source_lang, source_lang_conf, document_type, doc_type_conf, scan_grade, analysis JSON, malware_status |
| `quotes` | id, order_id, version, lines JSON, subtotal_minor, vat_minor, total_minor, currency, rules_version, status (draft / offered / accepted / superseded), offered_at, accepted_at, accepted_terms_version, needs_review bool |
| `pricing_rules` | id, version, kind, scope JSON, values JSON, active_from, active_to |
| `payments` | id, order_id, provider, provider_ref, amount_minor, currency, status, event_ids JSON, created_at |
| `invoices` | id, number unique (sequential per series), order_id or org_id (statement), lines JSON, totals, pdf_ref, issued_at, credit_note_for null |
| `terms_versions` | id, kind (terms / privacy), lang, text, published_at |
| `notifications` | id, user_id, channel, template, status, sent_at, error (no message bodies with personal data beyond what is needed) |
| `inbound_messages` | id, channel, sender, received_at, status, order_id null, meta JSON (no bodies kept after processing, unless needed) |

### 10.2 Settings (`config/agents.json` → `portal`; secrets in environment variables)

```json
"portal": {
  "enabled": false,
  "public_base_url": null,
  "max_file_mb": 50,
  "max_order_mb": 300,
  "analyze_with_model": false,
  "client_confirms_names": false,
  "auto_confirm": false,
  "currency": "AED",
  "vat_rate": null,
  "prices_include_vat": false,
  "payment_provider": "manual",
  "download_link_days": 7,
  "urgency": {"standard": {"multiplier": 1.0}, "express": {"multiplier": 1.5}, "same_day": {"multiplier": 2.0, "cutoff": "12:00"}},
  "channels": {"email": false, "whatsapp": false, "sms": false}
}
```

`vat_rate: null` means the portal refuses to quote until the office sets it. The urgency values are placeholders for
the office to set.

### 10.3 Portal API (`certiflow.portal.app`, prefix `/api/portal`)
**Accounts and orders**
- `POST /auth/otp/start`, `POST /auth/otp/verify`, `POST /auth/logout`
- `GET /me`, `PATCH /me`, `GET /org`, `PATCH /org`, and org users (admin)
- `POST /orders` (draft), `POST /orders/{id}/files` (upload), `GET /orders/{id}`, `PATCH /orders/{id}` (details),
  `GET /orders`

**Quote, payment and names**
- `GET /orders/{id}/quote`, `POST /orders/{id}/accept`, `POST /orders/{id}/pay` (returns the checkout URL)
- `GET /orders/{id}/names`, `POST /orders/{id}/names` (Phase 9 confirmation)

**Delivery and webhooks**
- `GET /orders/{id}/downloads` (signed links), `GET /invoices`, `GET /invoices/{id}.pdf`
- `POST /webhooks/payments/{provider}`, `POST /webhooks/whatsapp/{provider}`; webhook routes take no session and are
  signature-verified

**Staff API additions** (staff app)
- `GET /api/orders?status=`, `GET /api/orders/{id}`
- `POST /api/orders/{id}/confirm` (sets stamp, languages, type, authority, due date, price change → creates the job)
- `POST /api/orders/{id}/reject`, `POST /api/orders/{id}/mark-paid` (manual)
- `POST /api/orders/{id}/dispatch`
- pricing rules CRUD, terms versions, and the client orgs and users admin

### 10.4 Screens
- **Portal** (EN and AR, mobile-first, RTL-safe):
  - login, new order (upload, details, quote, accept, pay), order list, order detail (status timeline, actions
    needed, names confirmation, downloads), invoices, account and organisation settings
- **Staff app:**
  - **Incoming orders** (queue, analysis, confirm or reject, price change)
  - order details on the job page
  - **Admin:** pricing rules, terms and privacy texts, client organisations, channels status

---

## 11. Implementation order (one commit each; tests after each)

1. **Settings, flag, and the portal FastAPI app skeleton** with separate auth (OTP); migration for orgs, users and
   sessions.
2. **Orders and uploads,** with type validation, the ClamAV scan (compose service) and storage.
3. **Analysis** (pages, words, language, type, scan precheck).
4. **Pricing rules, the quote engine** (Decimal and minor units, versioned) and the delivery estimate.
5. **Terms versions and acceptance.**
6. **Staff "Incoming orders"** and confirm → `Job.create`, with stamp selection; rejection.
7. **Payments:** the `manual` provider, then the office's chosen provider (hosted checkout, webhook, refund).
8. **Invoices** (numbering series, PDF) and credit notes.
9. **Client states** and the job-status mapping; notifications by email (templates EN and AR).
10. **Delivery:** signed time-limited downloads; hard copy status; Phase 11 certificate links.
11. **Name confirmation** by the client (Phase 9).
12. **Email intake,** then the optional WhatsApp adapter.
13. **Portal frontend** (`web/portal/`), mobile-first, EN and AR.
14. **Docs:** `docs/SPEC.md` (status row and a section), README, developer guide (deployment of the portal host,
    ClamAV, mail sender setup); update this file with the final names.

---

## 12. Tests and acceptance criteria

**Unit tests**
- **Pricing:**
  - per page and per word, minimums, urgency multipliers and cut-offs, client price lists, VAT included and excluded
  - rounding in minor units
  - a quote is stable after a rule change (versioning)
  - with `vat_rate=null`, no quote is offered
- **Analysis:** the page counts of PDF, image and DOCX fixtures; language detection on EN, AR and FR fixtures; the
  scan precheck grade passed through.
- **Payments:**
  - the webhook signature is verified, and an invalid one is rejected
  - duplicate events are idempotent
  - the return URL alone does not mark an order paid
- **Invoices:** sequential numbering without gaps under concurrency (a database sequence); the totals match the quote.

**API and security tests**
- **Isolation:** for every portal route, a user from org A gets 404 for org B's orders, files, invoices and
  downloads.
- **Portal surface:** the portal session cookie is not accepted by the staff app and the reverse; no staff route is
  reachable on the portal app.
- **Uploads:** a renamed executable is rejected by the content check; the EICAR test file is rejected by ClamAV.
- **Downloads:** links expire, and a tampered link is rejected.
- **Email intake:** an unknown sender gets an account-invite reply; an oversized attachment gets a rejection reply; an
  HTML body is never rendered.

**End-to-end** (mock pipeline client, manual payment)
- A client signs up, uploads two files, gets a quote, accepts, and is marked paid by staff. Staff confirm with the
  Certified stamp; the job runs and is released. The client gets an email and downloads the package, with
  certificate links if Phase 11 is on.

**Acceptance criteria**
- A client can complete an order on a phone in a few minutes, without staff contact, for documents with a fixed
  quote.
- No order becomes a job without a staff-confirmed stamp (or an admin-configured rule).
- Clients never see draft translations, QA flags, internal notes or other clients' data.
- Prices, VAT and terms come only from office configuration.

---

## 13. Out of scope
- Live chat with translators.
- Marketing features, newsletters, loyalty programmes.
- Automatic document legalisation or attestation services with authorities (only tracked if the office offers them
  as an extra).

## 14. Definition of done
- [ ] All steps of section 11 merged behind `portal.enabled`.
- [ ] The existing suite passes with the flag off; new tests pass, including the isolation tests; frontend builds
      pass.
- [ ] Portal host deployed with TLS; ClamAV running; mail sender configured.
- [ ] Office-confirmed prices, VAT settings, terms and privacy texts loaded.
- [ ] EN and AR for every portal page; checked on a phone in both directions.
- [ ] Docs updated.
- [ ] **A final report:** deviations from this design, the chosen payment provider and channels, the deployment
      steps, and what remains.
