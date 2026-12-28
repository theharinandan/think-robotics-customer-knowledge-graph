# SUTRA: Customer Knowledge Graph and B2B Sales Intelligence for Think Robotics

**CODERED '26 · Track 6: Think Robotics · PS-01 · Team Matrix**

SUTRA turns scattered customer records (CRM, GST invoices, support tickets, web RFQs, public news) into one trusted golden record per company. It checks GSTINs, resolves duplicates with explainable and reversible decisions, keeps field-level lineage for every value, and tells a salesperson what to do next: who to call today, what to say, what to quote, and how sure it is. It works on a phone, and it says "unknown" instead of guessing.

> **About the data.** Out of the box, SUTRA runs in demo mode on a **synthetic** dataset (233 records, 46 website visits, 48 accounts, 12 prospects). None of it is real Think Robotics business data, and the UI says so on every synthetic record. To use real data, import files or configure connectors (see [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)). Nothing is connected to Think Robotics' live systems.

---

## Run it

| How | Command |
|---|---|
| Local, one command (SQLite) | Windows: double-click `run.bat` (needs Python 3.11+). macOS/Linux: `./run.sh` |
| Docker Compose (PostgreSQL) | `cp .env.example .env`, edit it, then `docker compose up -d --build` |
| Manual | `pip install -r requirements.txt && uvicorn backend.main:app --port 8000` |

Open **http://127.0.0.1:8000** and sign in as `admin@sutra.local`.

- Set `SUTRA_ADMIN_PASSWORD` before the first start to choose the password. Otherwise `run.bat` uses `SutraDemo2026` for the local demo, and every other way writes a generated one to `data/initial-admin-password.txt`.
- In demo mode five more users share the demo password (`SUTRA_DEMO_PASSWORD`, defaulting to the admin password): `manager@`, `rep.south@` (Bengaluru, Chennai, Hyderabad), `rep.west@` (Pune, NCR), `reviewer@` and `analyst@`, all `@sutra.local`.

Deployment, backups and scaling: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). Security model: [docs/SECURITY.md](docs/SECURITY.md).

---

## What changed, by date

The finals build is on `main`. The commit history has the details.

| Date (2026) | What changed |
|---|---|
| 11 December | First version: customer knowledge graph, GSTIN checks, duplicate matching and golden records |
| 13 December | PostgreSQL and SQLite data layer, sign-in with five roles, audit log, file import, connectors and webhooks, Docker and Render set-up |
| 24 December | Finals build. Stronger matching with honest confidence, and new screens: Today, Ask, Meeting brief, Quotes with GST, Visit plan, Proof, Delete a person and Find new customers. One-click Windows launcher that sets up offline |
| 28 December | Finals build merged into `main`, older Round 2 slides and video removed, and this summary added |
| 28 December | Order tracker, payment terms and proforma invoice, after reading buyers' reviews of Think Robotics. Printed quotes now show their heading |

---

## Demo in ten steps (demo mode)

Press **Guided tour** in the top bar and the app walks through these.

1. **Today** (`/`): the ten best actions in rupees, one per customer. Open an amount to see the sum behind it.
2. **Ask** (`/ask`): `vaayu autonomus` finds Vayu despite the spelling. `procurement@gmail.com` is refused, because three customers share it.
3. **Meeting brief** (`/meet/1`): one phone screen with what to say, what to avoid, what they looked at on the website, and how sure each fact is. Every claim opens its source record.
4. **Quote** (`/quotes/new?account=1`): items filled in from open enquiries, CGST+SGST or IGST worked out. A 10% discount waits for a manager.
5. **Orders** (`/orders`): one order is late and part sent. See what is left, record a dispatch or a new date, and press **Tell the customer** for the message in English and Hindi. On a sent quote, **Make proforma invoice** gives the buyer's office the paper it needs, with the advance worked out.
6. **Territory** (`/territory`): *"Karnataka and Pune accounts buying NVIDIA Jetson with spend > 5L"* becomes editable filters.
7. **Find new customers** (`/leads`): press **Try a messy sample**. A trade fair list is split into customers you already have, repeats, and new companies ranked by who to call first, with what to talk about and a message in English and Hindi. The other tabs show happy customers to ask for introductions and where to look for more companies.
8. **Hard test** (`/proof`): type any number, get about 1,500 new messy records, and see the match rate, the wrong joins, three simpler methods on the same records, and every mistake.
9. **Switch a system off** (`/proof?tab=off`): remove the CRM and watch facts become unknown.
10. **Delete a person** (`/privacy`): find someone in every table, delete them, search again.

Also worth showing: **Visit plan** (`/plan`), **Matching review** (`/resolution`), **Live data test** (`/ingest`) and the **Knowledge graph** (`/graph?account=1`). **Reset demo** (administrator) restores the baseline.

## How well it matches

The hard test makes labelled records with typos, sound-alike spellings, shared phones, wrong GSTIN digits, group companies on one e-mail domain, and unrelated firms with the same name. Three seeds that were not used while tuning, about 1,500 records each:

| | SUTRA | Same e-mail or phone |
|---|---|---|
| True matches found | 87.8 to 90.1% | 68 to 74% |
| Joins that were wrong | 1.4 to 3.2% | 3.5 to 16.7% |

SUTRA flagged 88 to 92% of its own mistakes. On the 233 demo records it finds 97.2% of true pairs with no wrong joins. We wrote the generator, so this is a stress test, **not** a claim about real Think Robotics data.

---

## What it does

| Area | Highlights |
|---|---|
| **Ingestion** | CSV/XLSX import with column mapping, preview, validation, duplicate detection, error download, history and rollback. REST connector framework (auth, pagination, rate limits, retries, incremental sync, test, run history) with Generic REST, Shopify and Zoho Desk adapters. Signed, idempotent webhooks with replay. RSS/Atom news with human-in-the-loop linking. |
| **GSTIN** | Format, state code, embedded PAN and mod-36 check digit; quarantine of invalid GSTINs; duplicate-GSTIN report; branches by state; validation history. Three tiers kept distinct: *format-valid*, *checksum-valid*, *registration-verified* (the last only with a licensed GSP; otherwise "unavailable"). |
| **Entity resolution** | Blocking, explainable additive scores (GSTIN 0.98, PAN 0.92, domain 0.48, name ≤ 0.38, phone 0.36, personal e-mail 0.42, city+PIN 0.08), Indian spelling variants folded together, auto-merge ≥ 0.72, review 0.55–0.72, weak-bridge pruning. A phone, e-mail or domain used by several unrelated companies is marked shared and stops counting. When exactly one company fits by name and place it is joined as "only candidate"; if two fit, a person decides. Different valid PANs never merge; strong evidence with a PAN conflict goes to a conflict queue. Free-mail and reseller domains are never identity evidence. Weights and thresholds are calibrated on screen against synthetic ground truth **and** reviewer decisions. Every decision is reversible and kept in history. |
| **Golden record** | Field-level survivorship (ERP > CRM > Support > RFQ > Public, then recency), with value, source, record id, timestamp, conflict flag and competing values. Confidence rises when independent sources agree and falls when they conflict or go quiet. The date something was observed is kept apart from the date it was recorded. Manual corrections win, keep the previous value and can be revoked. |
| **Workflows** | Account Briefs (support-first gating, monthly/quarterly/yearly spend, meeting prep with citations). Territory Queries (deterministic parser: geography, PIN, product, vertical, spend, recency, active/dormant, open/no tickets, triggers). Lead Discovery (lookalike fit scores marked as inference). Next-Need Signals (rule-based, evidence-cited, accept/dismiss/won/lost tracking; never presented as a prediction). |
| **Selling** | Ranked daily list (value × chance × urgency, chance learned from Won and Lost). Follow-up drafts in English and Hindi that open in WhatsApp or mail; the app sends nothing itself. GST quotes with payment terms; a large discount or credit needs a manager. Proforma invoices with the amount in words, which say so when bank details or the supplier GSTIN are missing. Orders with part dispatches, promised dates, payments and an undo that crosses out instead of deleting; a late order goes on the Today list until it is sent or gets a new date. Visit plan by straight-line distance. Website visits are tied to a customer only by a sign-in or an unshared network. |
| **Governance** | Five roles with server-side RBAC, territory scoping and account assignments, PII masking for analysts, hash-chained append-only audit log, retention purge, per-account erasure, and find-and-delete for one person with a second search as proof. Deleted people are dropped again if a later import contains them. |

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
| `backend/confidence.py`, `pins.py`, `lookup.py` | How sure we are of a fact, PIN repair, ask-anything |
| `backend/opportunities.py`, `buying_stage.py`, `quotes.py`, `orders.py`, `visit_plan.py`, `web_sessions.py` | Today list, buying stage, quotes and proforma invoices, orders, visit plan, website visits |
| `backend/benchmark.py`, `outage.py`, `privacy.py`, `hashing.py` | Hard test, switching a system off, deleting a person, keyed hashes |
| `backend/retention.py` | Purge and erasure |
| `frontend/src` | The web app: Today, Ask, Meeting brief, Quotes, Orders, Visit plan, Proof, Delete a person, and the exploring and set-up screens |

API documentation is served at `/api/docs` (OpenAPI).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest backend/tests -q          # 152 tests, on SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/sutra_test python -m pytest backend/tests -q
```

Rebuild the UI: `cd frontend && npm install && npm run build` (the built `frontend/dist` is committed so only Python is needed to run).

Optional LLM polish for briefs: set `OPENAI_API_KEY` or `GEMINI_API_KEY`. Without a key everything runs offline.

PIN code data: `india-post-pincode` 1.0.0 (MIT, Copyright (c) 2026 Storyowl), see [backend/data/README.md](backend/data/README.md).

*CODERED '26 · Team Matrix*
