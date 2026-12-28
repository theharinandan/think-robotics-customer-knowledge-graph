# Security and privacy

This page describes what SUTRA does to protect customer data and what it does not do. Where something depends on how you deploy it, that is said.

## Authentication

- Passwords are hashed with scrypt (random salt per password). A login for an unknown e-mail still runs a hash, so response time does not reveal which accounts exist.
- Passwords need at least 10 characters with letters and digits.
- After `SUTRA_MAX_FAILED_LOGINS` failures (default 5) an account is locked for `SUTRA_LOCKOUT_MINUTES` (default 15). Login attempts are also rate limited per client.
- Sessions are random 256-bit tokens. The server stores only their SHA-256 hash. The cookie is `HttpOnly`, `SameSite=Strict`, and `Secure` when `SUTRA_COOKIE_SECURE=true`.
- Password reset uses a one-time token valid for 24 hours. Until SMTP is configured, the reset link is written to the server log, and an admin can create one from the Users screen.
- No password, API key or secret is stored in source code. The first admin password comes from `SUTRA_ADMIN_PASSWORD`, or is generated into `data/initial-admin-password.txt` (mode 0600, git-ignored).

## Authorisation (RBAC)

| Role | Can do |
|---|---|
| Super Admin | Everything, including users, settings, connectors, erasure and demo reset |
| Sales Manager | View all accounts, correct golden fields, act on signals, approve discounts, import files, view audit, export, find and delete a person |
| Sales Representative | View only accounts in their territories or assigned to them; act on signals |
| Data Reviewer | View, correct fields, import, approve/reject/split/merge records, view audit |
| Read-only Analyst | View and export; contact e-mails and phones are masked |

Every API route checks permissions on the server. The UI hides what a role cannot do, but that is a convenience, not the control. A user flagged "must change password" can do nothing else until they change it. The last active Super Admin cannot be demoted or disabled.

## Request protection

- **CSRF:** double-submit token. The `sutra_csrf` cookie must be echoed in the `X-CSRF-Token` header on every non-GET request, on top of `SameSite=Strict`.
- **CORS:** off by default (same origin). Allow extra origins only with `SUTRA_CORS_ORIGINS`.
- **Rate limiting:** per client IP, sliding window (`SUTRA_RATE_LIMIT_PER_MINUTE`). It is in-memory, so each app process counts on its own. Put a reverse-proxy limit in front for multi-instance deployments.
- **Security headers:** Content-Security-Policy (self only), `X-Content-Type-Options`, `X-Frame-Options: DENY`, Referrer-Policy, Permissions-Policy, HSTS when cookies are secure, `Cache-Control: no-store` on API responses.
- **Errors:** unexpected errors return a generic message with a request id. Stack traces go only to the server log. Validation errors do not echo submitted values.
- **SQL injection:** all queries are parameterised through SQLAlchemy. Full-text search input is reduced to quoted tokens before it reaches FTS5 or `to_tsquery`.
- **XSS:** React escapes all rendered text. The app never renders user HTML. The CSP blocks inline and third-party scripts.
- **CSV injection:** exported cells starting with `=`, `+`, `-`, `@`, tab or CR are prefixed with `'`.

## Uploads and integrations

- Uploads are limited to `SUTRA_MAX_UPLOAD_MB` and `SUTRA_MAX_IMPORT_ROWS`. Only `.csv` and `.xlsx` are accepted. Macro-enabled and legacy Excel formats are refused, and file contents are checked (an `.xlsx` must be a real zip; a CSV must be text).
- Connector URLs must be `https://` and must not resolve to private, loopback or link-local addresses (SSRF guard). Link-header pagination is re-checked on every hop.
- Connectors never store credentials. They store the *name* of an environment variable. Header or parameter names that look like credentials are refused in connector settings.
- Webhooks must be signed (HMAC-SHA256 with timestamp, or Shopify's scheme). Unsigned sources are refused in production. Events older than 5 minutes are rejected. Only signature-valid events count toward idempotency, so a forged request cannot block the real event.
- News feeds are parsed with `defusedxml` (no entity expansion or external entities).

## Audit log

Every sign-in, user change, import, rollback, merge, split, correction, export, connector change, signal outcome, setting change and erasure is written to `audit_events`. Each row stores the SHA-256 of the previous row, forming a hash chain. Database triggers refuse `UPDATE` and `DELETE` on the table. The Audit Log screen can verify the chain. A database superuser can still drop the triggers, so for tamper evidence against administrators, ship the log to write-once storage too.

## Personal data

- Contact e-mails and phones are masked for the roles in `SUTRA_MASK_PII_ROLES`.
- Retention: expired sessions and reset tokens, processed webhook payloads after `SUTRA_RETENTION_DAYS_WEBHOOKS`, and optionally raw records after `SUTRA_RETENTION_DAYS_RAW`, are purged daily or on demand (System Settings).
- Erasure: a Super Admin can erase every source record behind an account (System Settings). Import rows are scrubbed. The audit log keeps only record ids and the stated reason.
- One person: a Super Admin or Sales Manager can find someone by e-mail or phone in every table, download what is held, and delete it (Delete a person). The app then searches every table again and shows what is left. Company invoices, GSTINs and the company's e-mail domain stay. A keyed one-way hash is kept so a later import drops the same person again.
- Website visits store a keyed hash of the network address, never the address. Keep `SUTRA_HASH_KEY` (or `data/hash.key`) secret and backed up.
- Backups contain customer data. `scripts/backup.sh` writes them with mode 0600; store them encrypted.

## Compliance

SUTRA has not been assessed against India's Digital Personal Data Protection Act 2023, GST rules, ISO 27001, SOC 2 or any other standard, and makes no claim to comply with them. The controls above are building blocks. Compliance needs a documented assessment of how Think Robotics collects, uses and keeps this data, consent and notice handling, a breach process, and a review by someone qualified to give that opinion.

## What you must do when deploying

1. Set `SUTRA_ENV=production`, `SUTRA_COOKIE_SECURE=true`, and a PostgreSQL `DATABASE_URL`. The app refuses to start in production without them.
2. Serve it only over HTTPS behind a reverse proxy.
3. Set `SUTRA_DEMO_MODE=false` so synthetic data and demo users are never created, and demo reset is disabled.
4. Keep `.env` out of version control and restrict who can read it.
5. Schedule `scripts/backup.sh` and test a restore.
