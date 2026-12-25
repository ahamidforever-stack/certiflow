# Phase 11 handover: verifiable certificates

**Status:** designed, not implemented. **Audience:** the AI agent or developer who implements this phase.
**Scope:** make every released certified translation verifiable by anyone who receives it, with:
- a unique certificate number
- a QR code that opens a verification page on the office's server
- an optional digital signature on the PDF, so that any change to the file after release can be detected

The phase also adds revocation and re-issue. This file is self-contained.

**Depends on:** Phases 1–5, running. **Optional:** Phase 9, whose authority rules can require or forbid QR codes and
digital signatures. Build it so Phase 9 is optional.

---

## 0. Instructions for the implementing agent

1. **Do not rebuild anything that exists.** This phase adds:
   - a `certiflow/certify/` package (certificate ids, QR, signing, verification)
   - a migration
   - a release-step extension
   - a small public verification service
   - admin screens
2. **Check the current code first** (section 2). Where names or paths differ, follow the repo and keep the intent;
   report every difference.
3. **Feature flags:**
   - `certify.qr_enabled` and `certify.sign_enabled` (default `false`)
   - with both off, outputs are byte-identical to today, and `golden run` and all tests are unchanged
4. **Do not move the existing layout.** The QR code and certificate number go into a free area defined in
   `HouseStyle`. Seal, signature, header and footer positions must stay exactly where they are; reuse the existing
   position tests.
5. **Signing keys and certificates are secrets.** They are never committed and never sent to anyone. They are loaded
   from a secret store or a mounted file, configured by environment variables. The same rule applies as for the API
   key.
6. **Acceptance by authorities is the office's decision.** Whether a receiving authority accepts QR verification or a
   digital signature must be confirmed by the office, per authority. The system only offers the features.
7. **Work on a branch** (`feature/verifiable-certificates`), one commit per step of section 10, and open a PR at the
   end.

---

## 1. Goal

- **Trust:** anyone holding a printed or electronic copy can check that it was issued by the office, when, for which
  language pair and how many pages, and that it is still valid (not revoked or superseded).
- **Tamper evidence:**
  - **Electronic copies:** the verification page can check a file's fingerprint (SHA-256), computed in the visitor's
    browser so that the file is never uploaded.
  - **Signed PDFs:** a PDF reader shows whether the file was changed after signing.
- **Control:** the office can revoke a certificate (issued in error) or supersede it with a corrected re-issue; the
  page shows this at once.
- **Privacy:** the public page shows **no document content and no personal names** by default.

---

## 2. Before you start: map the current code

| Concern | Expected location | What to confirm |
|---|---|---|
| Release | `pipeline/job.py` → `n_release`; `builder/package.py` | the order: build docx → convert → assemble PDF (translation + stamped source pages) → `verify_certified_pdf` → package/zip |
| PDF assembly | `builder/pdf_builder.py` | `add_invisible_marker`, band/overlay modes, where page content can be stamped |
| Word output | `builder/docx_builder.py`, `builder/seal_docx.py` | anchored floating seal; how to add a second floating image (the QR) in the footer or declaration area |
| House style | `certiflow/house.py`, template asset `house_style` | free areas in the footer and margins; units (mm) |
| Verification gate | `pdf_builder.verify_certified_pdf()` | extend it to check the QR and the signature |
| Web app | `certiflow/web/app.py`, settings `certiflow/web/config.py` | how to add a separate public app or router; base URL settings |
| Users and roles | Phase 5 | the roles allowed to revoke and re-issue |

**Expected results:** `pytest -q` passes before you change anything (record the count), and the frontend build
passes.

---

## 3. Certificate identity

**One certificate per released document** (each `dNN` in a job), created at release.

| Field | Format | Notes |
|---|---|---|
| `certificate_no` | `SLT-YYYY-XXXX-XXXX`: a prefix from settings, the year, then 8 characters of Crockford base32, random | printed on the document; easy to read out on the phone; not sequential (no business volume leak) |
| `token` | 22 characters of URL-safe base64 of 128 random bits | in the QR URL only; unguessable; the lookup key of the public page |
| `access_code` | optional, 6 digits | printed next to the QR when `certify.access_code=true`; unlocks the extended fields (section 5.2) |

- **Uniqueness:** unique database constraints; generate again on collision.
- **Randomness:** use `secrets`, never `random`.

**Verification URL:** `{certify.public_base_url}/c/{token}`, for example `https://verify.example-office.ae/c/…`. The
office chooses the host (a sub-domain of its own domain).

---

## 4. On the document

### 4.1 QR code and printed number (`certiflow/certify/qr.py`)
- **QR:** generate with `segno`, a pure-Python package (add it to the dependencies). Error correction level M; at
  least 18 mm printed size; a quiet zone of 4 modules.
- **Placement:** in a **free area** declared in `HouseStyle`, for example `house_style.qr_area: {page: "last" | "all"
  | "first", anchor: "footer_free" | "declaration", x_mm, y_mm, size_mm}`.
  - Measure the free area against the template, the same way the seal position was measured from the reference PDFs.
  - The office approves the position, using a sample like the earlier layout checks.
- **Printed text** next to the QR, in the document's target language and in English, from the language profile
  strings: "Certificate no. SLT-2027-…" and "Verify at verify.example-office.ae". The access code is printed too, if
  enabled.
- **Word:** an anchored floating picture, like the seal (`seal_docx.py` pattern), behind nothing and over nothing.
- **PDF:** the QR comes from the Word conversion. **Do not stamp the QR onto the appended source pages**; the source
  pages stay as they are.
- **Pages:** setting `certify.qr_pages`, default `last`, the declaration page. The value `all` puts a small QR on
  every translation page.

### 4.2 Fingerprint
- **When:** after the final PDF is complete (and after signing, section 6), compute `sha256` of the file bytes and
  store it on the certificate.
- **What the hash covers:** the QR contains only the token, so the hash can cover the final file.
- **Word file:** the `.docx` gets its own hash, stored as `docx_sha256`.

### 4.3 Verification gate (extend `verify_certified_pdf`)
On top of the existing checks:
- **QR:** decode it on the expected page(s), using OpenCV `QRCodeDetector` on a 200 DPI raster (OpenCV is added in
  Phase 10; otherwise add `opencv-python-headless`). It must decode to exactly the certificate's URL.
- **Printed number:** extracted text contains the certificate number.
- **Layout:** the seal and footer positions are unchanged (the existing tests).
- **Signature,** if signed: valid, covering the whole file, with the expected signer certificate (section 6.3).

**On failure:** release is blocked with a clear message, as today.

---

## 5. Public verification service

### 5.1 Deployment
- **Separate from the staff app:** a separate small FastAPI app, `certiflow.certify.public:app`, with its own
  container and host.
  - The staff app may stay internal (VPN or IP allow-list). The verification service must be reachable from the
    internet.
  - It reads only the `certificates` table, through a **read-only database user** or a read replica, and has no
    access to documents.
- **Compose:** add a `verify` service to `docker-compose.yml`, with its own port. Document the reverse proxy and TLS
  setup in the developer guide (Caddy or Nginx with Let's Encrypt).

### 5.2 The page (`GET /c/{token}`)
- **Server-rendered HTML,** with no JavaScript framework; a small script is used for the file check only. EN and AR
  versions, RTL for Arabic, with a language switch.
- **Shown:**
  - status: **Valid**, **Revoked** (with the date and a short public reason) or **Superseded** (with the new
    certificate number)
  - certificate number, issue date, issuing office (name, licence number from settings)
  - certified translator: name and licence number, if `certify.show_translator=true`
  - language pair, document type (Phase 8 type name, if any), and number of translation pages and source pages
- **With the access code,** when enabled and entered correctly (rate limited), the extended fields: the document title
  as given by the office (no personal names unless the office types them), and the client reference.
- **"Check a file":** the visitor selects the PDF. The browser computes SHA-256 with the Web Crypto API and compares
  it with the stored hash; the file is **never uploaded**. The result is "This file is identical to the issued
  certificate", or "This file differs from the issued version". Explain that printing or re-saving changes the file,
  and that a signed PDF can also be checked in a PDF reader.
- **Unknown token:** a neutral "No certificate found" page, the same response time as for a hit (no oracle).
- **Headers:** `X-Robots-Tag: noindex`, a strict CSP, no third-party resources, no cookies, cache `private, max-age=60`.

### 5.3 Lookup by number (`GET /`)
- A form to type the certificate number, for paper copies where the QR cannot be scanned.
- The number **plus the access code** is required when `certify.access_code=true`. Otherwise the number plus the
  issue date. This prevents enumeration.
- **Rate limits** per IP, for example 20 lookups per hour, with a backoff.

### 5.4 Privacy and logs
- No document content is stored in the `certificates` table.
- **Access logs:** keep the IP address only as long as needed for rate limiting (for example 7 days), unless the
  office's policy says otherwise.
- **Counters:** the number of verifications per certificate is stored for the office (an aggregate, without IPs).

---

## 6. Digital signature (optional, `certify.sign_enabled`)

### 6.1 Standard and library
- **PAdES** (PDF Advanced Electronic Signatures), baseline B-T with a timestamp; optionally B-LT / B-LTA for
  long-term validation (setting `certify.sign_level`).
- **Library:** `pyHanko`, with `pyhanko-certvalidator`.
- **Signature field:** invisible by default. Optionally visible, in the QR area, for example "Digitally signed by
  Shoreline Legal Translation". The visible version must not change the layout positions.

### 6.2 Keys and certificates
- **The office obtains a document-signing certificate** from a trust service provider. Which providers' certificates
  the receiving authorities accept is to be confirmed by the office; do not assume.
- **Key storage options** (setting `certify.key_source`):
  - **`pkcs12`:** a `.p12` file mounted read-only, with the password in an environment variable
    (`CERTIFLOW_SIGN_P12_PASSWORD`). Simplest.
  - **`pkcs11`:** an HSM or token, through the pyHanko PKCS#11 signer.
  - **`kms`:** a cloud KMS key with an external-signer adapter. Optional; implement it only if the office chooses a
    cloud KMS.
- **Timestamp:** an RFC 3161 TSA URL in settings (`certify.tsa_url`), usually from the same provider.
- **Never:** the key or password never goes in git, `job.json`, logs or the audit log.

### 6.3 Signing step
1. **When:** after `verify_certified_pdf` passes and before the hash and packaging. Sign the final PDF; the signature
   covers the whole file.
2. **Validate immediately** with pyHanko:
   - the signature is intact and covers the whole document
   - the signer certificate matches the configured one
   - the timestamp is present at level ≥ B-T
   - a revocation check where possible (online OCSP/CRL; if offline, record "not checked")
3. **On failure:** the release fails with a clear error. Unsigned files are never released when signing is required
   (setting `certify.sign_required`, or the authority rule `digital_signature: required`).
4. **Record** in the certificate: `signed=true`, the signer certificate's subject and serial, the signing time, the
   level, and the TSA.

### 6.4 Word files
Word files are not signed; they are working files. The certificate stores their hash for reference. Setting
`certify.deliver_docx` (default `true`, as today) can turn off delivery of the Word file for authorities that want
the PDF only (Phase 9 rule `output_formats`).

---

## 7. Revocation, supersession and re-issue

**Revoke:** admin or certified translator, with the permission `certify.revoke`.
- The certificate status becomes `revoked`, with a reason: an internal note, plus a public reason chosen from a short
  list such as "issued in error" or "withdrawn at the client's request".
- Revocation is immediate on the public page and recorded in the audit log.

**Re-issue (correction):** from the job page, "Re-issue corrected version".
1. The job reopens at review, with the original as the starting point (reuse the Phase 4 editing).
2. After approval, a **new certificate** is created.
3. The old one becomes `superseded`, with `superseded_by`. The public page of the old one shows "Superseded by
   SLT-…".
4. The new document's declaration may include "This translation supersedes certificate no. …" (setting
   `certify.mention_superseded`, default `true`).

**Expiry:** none by default. A certified translation does not expire in the system; authorities may have their own
rules.

---

## 8. Data model (Alembic migration)

| Table | Columns |
|---|---|
| `certificates` | `id`; `certificate_no` unique; `token` unique; `access_code_hash` null (argon2 or bcrypt); `job_id`, `doc_key`; `issued_at`; `issued_by` (approver id); `translator_name`, `translator_licence` (copied at issue, so later changes don't alter history); `office_name`, `office_licence`; `source_lang`, `target_lang`; `document_type` null; `title_public` null; `client_ref` null; `pages_translation`, `pages_source`; `pdf_sha256`, `docx_sha256` null; `signed` bool; `sign_subject`, `sign_serial`, `sign_time`, `sign_level`, `tsa` null; `status` (valid / revoked / superseded); `status_reason_public`, `status_note_internal` null; `status_changed_at`, `status_changed_by`; `superseded_by` FK null; `verify_count` int default 0; `last_verified_at` null |

**Indexes:** unique `token`, unique `certificate_no`, and `(job_id, doc_key)`.

**Public service permissions:** the read-only user gets `SELECT` on a **view** `public_certificates` that excludes the
internal note, the access-code hash and the job ids. It also gets `UPDATE` on `verify_count` and `last_verified_at`
only, through a security-definer function.

---

## 9. Settings, API and screens

### 9.1 Settings (`config/agents.json` → `certify`; secrets in environment variables)

```json
"certify": {
  "qr_enabled": false,
  "sign_enabled": false,
  "sign_required": false,
  "number_prefix": "SLT",
  "public_base_url": null,
  "qr_pages": "last",
  "access_code": false,
  "show_translator": true,
  "mention_superseded": true,
  "deliver_docx": true,
  "sign_level": "B-T",
  "key_source": "pkcs12",
  "tsa_url": null
}
```

**Environment variables:**
- `CERTIFLOW_SIGN_P12_PATH` and `CERTIFLOW_SIGN_P12_PASSWORD`, or the PKCS#11 settings
- `CERTIFLOW_VERIFY_DB_DSN` (the read-only user)

**Office details** (name and licence number) come from the asset library / office settings, not from code.

### 9.2 API (staff app)

| Method | Path | Who | Purpose |
|---|---|---|---|
| GET | `/api/jobs/{id}/certificates` | job access | the certificates of a job, with status and verification count |
| GET | `/api/certificates?q=` | certified translator, admin | search by number, client reference, date |
| POST | `/api/certificates/{id}/revoke` | `certify.revoke` | `{reason_public, note_internal}` |
| POST | `/api/jobs/{id}/documents/{doc}/reissue` | certified translator, admin | start a corrected re-issue |
| GET | `/api/certify/status` | admin | settings check: public URL reachable, signing certificate loaded and its expiry, TSA reachable |

**Public service:** `GET /`, `GET /c/{token}`, `POST /lookup`, `POST /c/{token}/unlock` (access code), and static
files. Nothing else.

### 9.3 Screens (staff app; EN and AR)
- **Job page:** per document, the certificate number, status, verification count, and buttons for "open public page",
  "revoke" and "re-issue".
- **Admin, Certificates:** search and list, status changes, and an audit view.
- **Admin, Signing:** the loaded certificate (subject, issuer, expiry, with a warning 30 days before expiry), the TSA
  status, and a "sign a test PDF" check.

---

## 10. Implementation order (one commit each; tests after each)

1. **Settings, flags and dependencies** (`segno`, `pyhanko`, `pyhanko-certvalidator`; OpenCV if not present).
2. **Migration and model;** certificate number and token generation.
3. **QR generation;** the `HouseStyle` QR area, measured against the template; Word placement. Position tests: the
   seal and footer are unchanged, and the QR is inside its area.
4. **Release integration:** the certificate is created; the hash is computed after the final PDF; the verification
   gate decodes the QR.
5. **Public service:** pages EN and AR, lookup, access code, the browser hash check, rate limits, headers, the
   read-only view; the compose service.
6. **Signing:** pkcs12 first, then pkcs11; validation after signing. Tests with a **self-signed test CA** generated in
   the tests; never a real certificate in the repo.
7. **Revoke, supersede and re-issue.**
8. **Staff screens** and the admin status check.
9. **Docs:**
   - `docs/SPEC.md` (status row and a section), README, developer guide (the deployment of the verify host, TLS,
     certificate renewal)
   - update this file with the final names

---

## 11. Tests and acceptance criteria

**Unit tests**
- **Numbers and tokens:** numbers match the format, tokens are 128-bit and unique, and collisions are retried.
- **QR:** decodes to the exact URL at the configured size on a 200 DPI raster.
- **Public page:**
  - unknown and known tokens have the same status code and similar timing
  - a revoked certificate shows revoked
  - a superseded one links to the new certificate
  - the access code unlocks the extended fields, and wrong codes are rate limited
- **Browser hash check:** a test with Playwright and a fixture file (identical file → match; one changed byte →
  differs). The request log shows that no file was uploaded.
- **Signing:**
  - a test-CA-signed PDF validates
  - a PDF changed after signing fails validation
  - with `sign_required=true`, a signing error fails the release

**Pipeline tests**
- **Flags off:** `golden run` is byte-identical, and the existing suite passes.
- **QR on:** the seal and footer positions are unchanged on all pages (the existing measurement tests), and the QR
  is only on the configured translation pages, never on source pages.
- **Release:** creates one certificate per document, with the correct hash of the delivered file.

**Acceptance criteria**
- Scanning the QR of a released document opens its verification page, showing **Valid** and the correct details.
- Changing one byte of the delivered PDF makes the "check a file" result "differs". If signed, PDF readers report
  the change.
- Revocation shows on the public page within a minute.
- The public service cannot read documents, and has no route other than those listed.
- No key, password or access code appears in git, logs or the audit log.

---

## 12. Out of scope
- Blockchain or other third-party registries.
- Signing with the individual translator's personal certificate (it could be added later as a second signature).
- Authority-specific e-delivery portals.

## 13. Definition of done
- [ ] All steps of section 10 merged behind the flags.
- [ ] The existing suite passes with the flags off; new tests pass; frontend build passes.
- [ ] QR position approved by the office on a sample; layout positions unchanged.
- [ ] Verification host deployed with TLS; read-only database user in place.
- [ ] Signing tested with a test CA. With the office's real certificate, a test signature validates in a common PDF
      reader.
- [ ] EN and AR strings for all new pages; RTL checked.
- [ ] Docs updated.
- [ ] **A final report:** deviations from this design, the deployment steps, the certificate renewal procedure, and
      what remains.
