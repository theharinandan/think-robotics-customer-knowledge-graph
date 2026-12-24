# SUTRA: Customer Knowledge Graph and B2B Sales Intelligence for Think Robotics

**CODERED '26 (E-Cell BMSIT&M, Bengaluru) · Track 6: Think Robotics · PS-01 · Team Matrix**

SUTRA turns scattered customer records (CRM, GST invoices, support tickets, web RFQs, public news) into one trusted golden record per company. It checks GSTINs, resolves duplicates with explainable and reversible decisions, keeps field-level lineage for every value, and runs four sales workflows on the resulting knowledge graph: Account Briefs, Territory Queries, Lead Discovery and Next-Need Signals.

> **About the data.** Out of the box, SUTRA runs in demo mode on a **synthetic** dataset (226 records, 48 accounts, 12 prospects). None of it is real Think Robotics business data, and the UI says so on every synthetic record. To use real data, import files or configure connectors (see [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)). Nothing is connected to Think Robotics' live systems.

---

## Run it

| How | Command |
|---|---|
| Local, one command (SQLite) | `./run.sh` (macOS/Linux) or `run.bat` (Windows) |
| Docker Compose (PostgreSQL) | `cp .env.example .env`, edit it, then `docker compose up -d --build` |
| Manual | `pip install -r requirements.txt && uvicorn backend.main:app --port 8000` |

Open **http://127.0.0.1:8000** and sign in as `admin@sutra.local`.

- Set `SUTRA_ADMIN_PASSWORD` before the first start to choose the password, or read the generated one from `data/initial-admin-password.txt`.
- In demo mode five more users share the demo password (`SUTRA_DEMO_PASSWORD`, defaulting to the admin password): `manager@`, `rep.south@` (Bengaluru, Chennai, Hyderabad), `rep.west@` (Pune, NCR), `reviewer@` and `analyst@`, all `@sutra.local`.

Deployment, backups and scaling: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Security model: [docs/SECURITY.md](docs/SECURITY.md).

---

## 90-second demo (demo mode)

1. **Command Center** (`/`): 226 records resolved into 48 accounts; Over-Merged Clusters = 0; ingestion and data-quality cards.
2. **Account Brief** (`/briefs/1`): Vayu Autonomous Systems, three state GSTIN branches under one PAN, support friction shown before any upsell. Click an **[EV-xxxx]** chip for raw vs normalised values, transformations and origin. Use **Correct a field** to override a golden value (reversible, audited).
3. **Knowledge Graph** (`/graph?account=1`).
4. **Territory Query** (`/territory`): *"Karnataka and Pune accounts buying NVIDIA Jetson with spend > 5L"* becomes editable filters. Also try *"dormant Jetson buyers in Bengaluru"** or *"accounts that purchased in the last 6 months"*. Export to CSV (audited).
5. **Resolution & Audit** (`/resolution`): approve, reject, split, merge accounts, reverse any decision, review PAN conflicts.
6. **Live Ingestion Sandbox** (`/ingest`): three presets (new-state PAN branch, freemail trap, funding + hiring signal).

**Reset demo** in the top bar restores the baseline. It is disabled when demo mode is off.

---

## What it does

| Area | Highlights |
|---|---|
| **Ingestion** | CSV/XLSX import with column mapping, preview, validation, duplicate detection, error download, history and rollback. REST connector framework (auth, pagination, rate limits, retries, incremental sync, test, run history) with Generic REST, Shopify and Zoho Desk adapters. Signed, idempotent webhooks with replay. RSS/Atom news with human-in-the-loop linking. |
| **GSTIN** | Format, state code, embedded PAN and mod-36 check digit; quarantine of invalid GSTINs; duplicate-GSTIN report; branches by state; validation history. Three tiers kept distinct: *format-valid*, *checksum-valid*, *registration-verified* (the last only with a licensed GSP; otherwise "unavailable"). |
| **Entity resolution** | Blocking, explainable additive scores (GSTIN 0.98, PAN 0.92, domain 0.48, name ≤ 0.38, phone 0.25, city+PIN 0.08), auto-merge ≥ 0.72, review 0.55–0.72, weak-bridge pruning. Different valid PANs never merge; strong evidence with a PAN conflict goes to a conflict queue. Free-mail and reseller domains are never identity evidence. Weights and thresholds are calibrated on screen against synthetic ground truth **and** reviewer decisions. Every decision is reversible and kept in history. |
| **Golden record** | Field-level survivorship (ERP > CRM > Support > RFQ > Public, then recency), with value, source, record id, timestamp, confidence, conflict flag and competing values. Manual corrections win, keep the previous value and can be revoked. |
| **Workflows** | Account Briefs (support-first gating, monthly/quarterly/yearly spend, meeting prep with citations). Territory Queries (deterministic parser: geography, PIN, product, vertical, spend, recency, active/dormant, open/no tickets, triggers). Lead Discovery (lookalike fit scores marked as inference). Next-Need Signals (rule-based, evidence-cited, accept/dismiss/won/lost tracking; never presented as a prediction). |
| **Governance** | Five roles with server-side RBAC, territory scoping and account assignments, PII masking for analysts, hash-chained append-only audit log, retention purge and per-account erasure. |

Accuracy note: precision/recall/F1 on screen are measured on the synthetic labelled dataset only. They say nothing about accuracy on real customer data. Reviewer decisions are collected as labelled data so real accuracy can be measured once there are enough.

---

## Architecture

```
Sources ──► Import / Connector / Webhook / News ──► raw_records (origin, raw values, transformations)
                                                     │
          GSTIN engine ─► Entity resolution ─► Survivorship + corrections ─► accounts + FTS ─► NetworkX graph
                                                     │
                       FastAPI (/api, RBAC, CSRF, audit) ─► React 19 + TypeScript + Tailwind 4 SPA
                                   │
                        PostgreSQL 16 (prod) / SQLite (dev), Alembic migrations
```

| Path | Responsibility |
|---|---|
| `backend/config.py` | All settings from environment variables |
| `backend/models.py`, `migrations/` | Schema (SQLAlchemy Core) and Alembic migrations, incl. FTS5 / tsvector search and append-only audit triggers |
| `backend/database.py` | Engine, connection wrapper, upserts, dialect-aware search, pipeline lock |
| `backend/security.py`, `routes/auth.py`, `bootstrap_users.py` | Passwords, sessions, CSRF, RBAC, territory scope, PII masking, users |
| `backend/audit.py` | Hash-chained audit log |
| `backend/importer.py` | File parsing, mapping, normalisation, validation, commit, rollback |
| `backend/connectors.py`, `webhooks.py`, `news.py`, `jobs.py` | Integrations and background jobs |
| `backend/gstin_utils.py`, `gst_verify.py` | Offline GSTIN checks and optional GSP lookup |
| `backend/entity_resolution.py`, `survivorship.py`, `pipeline.py` | Matching, golden records, orchestration |
| `backend/graph_engine.py`, `workflows.py` | Knowledge graph and the four workflows |
| `backend/retention.py` | Purge and erasure |
| `frontend/src` | SPA: 8 workflow screens plus sign-in, Imports, Integrations, Audit Log, Users & Territories, System Settings |

API documentation is served at `/api/docs` (OpenAPI).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest backend/tests -q          # 90 tests: original 50 + 40 platform tests
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/sutra_test python -m pytest backend/tests -q
```

Rebuild the UI: `cd frontend && npm install && npm run build` (the built `frontend/dist` is committed so only Python is needed to run).

Optional LLM polish for briefs: set `OPENAI_API_KEY` or `GEMINI_API_KEY`. Without a key everything runs offline.

*CODERED '26 · Team Matrix*
