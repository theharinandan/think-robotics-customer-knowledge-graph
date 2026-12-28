"""Relational schema for SUTRA (SQLAlchemy 2.x Core).

One schema serves PostgreSQL (production) and SQLite (local development / demo).
Alembic migrations in ``migrations/`` are generated from and kept in step with this
metadata. JSON documents are stored as TEXT so the same SQL runs on both engines.

Search is engine-specific and lives outside this metadata:
  * SQLite: an FTS5 virtual table ``accounts_fts``.
  * PostgreSQL: a plain ``accounts_fts`` table with a generated ``tsv`` column and a GIN index.
Both are created by the initial migration.
"""
from __future__ import annotations

from sqlalchemy import (Boolean, CheckConstraint, Column, Float, ForeignKey, Index, Integer, MetaData, String, Table,
                        Text, UniqueConstraint)

NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
metadata = MetaData(naming_convention=NAMING)

# Timestamps are ISO-8601 strings (UTC, seconds precision). That keeps SQLite and
# PostgreSQL behaviour identical and sorts correctly as text.
TS = lambda name, nullable=True: Column(name, String(32), nullable=nullable)  # noqa: E731

# ============================================================================ identity & access
users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String(254), nullable=False, unique=True),
    Column("name", String(120), nullable=False),
    Column("password_hash", String(255), nullable=False),
    Column("role", String(32), nullable=False),
    Column("territories", Text, nullable=False, server_default="[]"),  # JSON list of regions / state codes
    Column("is_active", Boolean, nullable=False, server_default="1"),
    Column("must_change_password", Boolean, nullable=False, server_default="0"),
    Column("failed_logins", Integer, nullable=False, server_default="0"),
    TS("locked_until"),
    TS("created_at", False),
    TS("updated_at"),
    TS("last_login_at"),
    CheckConstraint("role IN ('super_admin','sales_manager','sales_rep','data_reviewer','analyst')", name="role"),
)

sessions = Table(
    "sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("csrf_token", String(64), nullable=False),
    TS("created_at", False),
    TS("expires_at", False),
    TS("last_seen_at"),
    TS("revoked_at"),
    Column("ip", String(64)),
    Column("user_agent", String(255)),
)

password_resets = Table(
    "password_resets", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    TS("created_at", False),
    TS("expires_at", False),
    TS("used_at"),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

# ============================================================================ ingestion
import_batches = Table(
    "import_batches", metadata,
    Column("id", Integer, primary_key=True),
    Column("source", String(32), nullable=False),
    Column("channel", String(32), nullable=False),  # file | api | webhook | connector | news | preset
    Column("filename", String(255)),
    Column("file_sha256", String(64), index=True),
    Column("status", String(24), nullable=False),  # staged | committed | rolled_back | failed
    Column("mapping", Text, nullable=False, server_default="{}"),
    Column("row_count", Integer, nullable=False, server_default="0"),
    Column("accepted", Integer, nullable=False, server_default="0"),
    Column("rejected", Integer, nullable=False, server_default="0"),
    Column("warnings", Integer, nullable=False, server_default="0"),
    Column("summary", Text, nullable=False, server_default="{}"),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    TS("created_at", False),
    TS("committed_at"),
    TS("rolled_back_at"),
    Column("rolled_back_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

import_rows = Table(
    "import_rows", metadata,
    Column("id", Integer, primary_key=True),
    Column("batch_id", Integer, ForeignKey("import_batches.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("row_no", Integer, nullable=False),
    Column("raw", Text, nullable=False),
    Column("normalized", Text, nullable=False),
    Column("errors", Text, nullable=False, server_default="[]"),
    Column("warnings", Text, nullable=False, server_default="[]"),
    Column("status", String(16), nullable=False),  # ok | warning | error | duplicate | skipped
    Column("record_id", String(16)),
    UniqueConstraint("batch_id", "row_no", name="uq_import_rows_batch_row"),
)

raw_records = Table(
    "raw_records", metadata,
    Column("record_id", String(16), primary_key=True),
    Column("seq", Integer, nullable=False, unique=True),
    Column("source", String(32), nullable=False, index=True),
    Column("entity_label", String(64)),  # ground-truth label (synthetic seed only)
    Column("name", String(255)),
    Column("gstin", String(20), index=True),
    Column("email", String(254)),
    Column("phone", String(40)),
    Column("city", String(80)),
    Column("area", String(120)),
    Column("state_code", String(4)),
    Column("pin", String(10)),
    Column("contact_name", String(120)),
    Column("contact_title", String(120)),
    Column("vertical", String(120)),
    Column("website", String(255)),
    Column("event_date", String(32)),
    Column("payload", Text, nullable=False, server_default="{}"),
    Column("ingested", Integer, nullable=False, server_default="0"),
    # provenance: synthetic | imported | webhook | connector | news | manual
    Column("origin", String(16), nullable=False, server_default="synthetic"),
    Column("external_id", String(255)),  # the record's ID in its source system
    Column("batch_id", Integer, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True),
    TS("ingested_at"),
    Column("raw_values", Text),  # the untouched source row, before normalisation (JSON)
    Column("transformations", Text),  # JSON list of normalisation steps applied
)
Index("ix_raw_records_source_external", raw_records.c.source, raw_records.c.external_id)

ground_truth_pairs = Table(
    "ground_truth_pairs", metadata,
    Column("rec_a", String(16), nullable=False, primary_key=True),
    Column("rec_b", String(16), nullable=False, primary_key=True),
    Column("label", String(16), nullable=False),
    Column("case_type", String(64), nullable=False),
)

gstin_checks = Table(
    "gstin_checks", metadata,
    Column("record_id", String(16), primary_key=True),
    Column("gstin", String(20)),
    Column("valid", Integer),
    Column("report", Text),
)

gstin_verifications = Table(
    "gstin_verifications", metadata,
    Column("id", Integer, primary_key=True),
    Column("gstin", String(20), nullable=False, index=True),
    TS("checked_at", False),
    Column("format_valid", Boolean, nullable=False),
    Column("checksum_valid", Boolean, nullable=False),
    # registration: unavailable | active | inactive | cancelled | suspended | not_found | error
    Column("registration_status", String(24), nullable=False),
    Column("provider", String(64), nullable=False),
    Column("detail", Text, nullable=False, server_default="{}"),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("record_id", String(16)),
)

# ============================================================================ resolution
pair_scores = Table(
    "pair_scores", metadata,
    Column("rec_a", String(16), primary_key=True),
    Column("rec_b", String(16), primary_key=True),
    Column("score", Float, nullable=False),
    Column("band", String(16), nullable=False),
    Column("reasons", Text, nullable=False),
    Column("status", String(16), nullable=False, server_default="system"),
)
Index("ix_pair_scores_band_status", pair_scores.c.band, pair_scores.c.status)

review_decisions = Table(
    "review_decisions", metadata,
    Column("id", Integer, primary_key=True),
    Column("action", String(16), nullable=False),  # approve | reject | split
    Column("rec_a", String(16)),
    Column("rec_b", String(16)),
    Column("note", Text),
    TS("created_at", False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("reason", Text),
    Column("score_at_decision", Float),
    Column("reasons_at_decision", Text),  # JSON evidence shown to the reviewer: training/eval data
    TS("revoked_at"),
    Column("revoked_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("revoke_reason", Text),
)

account_keys = Table(
    "account_keys", metadata,
    Column("anchor", String(16), primary_key=True),
    Column("account_id", Integer, nullable=False, unique=True),
)

accounts = Table(
    "accounts", metadata,
    Column("account_id", Integer, primary_key=True),
    Column("kind", String(16), nullable=False, index=True),
    Column("name", String(255), nullable=False),
    Column("region", String(64), index=True),
    Column("state_code", String(4)),
    Column("lifetime_revenue", Float, nullable=False, server_default="0"),
    Column("data", Text, nullable=False),
)

record_cluster = Table(
    "record_cluster", metadata,
    Column("record_id", String(16), ForeignKey("raw_records.record_id", ondelete="CASCADE"), primary_key=True),
    Column("account_id", Integer, nullable=False, index=True),
)

promotions = Table(
    "promotions", metadata,
    Column("anchor", String(16), primary_key=True),
    TS("promoted_at", False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

meta = Table(
    "meta", metadata,
    Column("key", String(64), primary_key=True),
    Column("value", Text, nullable=False),
)

field_overrides = Table(
    "field_overrides", metadata,
    Column("id", Integer, primary_key=True),
    Column("anchor", String(16), nullable=False, index=True),  # stable account anchor record
    Column("field", String(64), nullable=False),
    Column("value", Text),
    Column("previous_value", Text),
    Column("previous_source", String(64)),
    Column("reason", Text, nullable=False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    TS("created_at", False),
    TS("revoked_at"),
)

account_assignments = Table(
    "account_assignments", metadata,
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("account_id", Integer, ForeignKey("account_keys.account_id", ondelete="CASCADE"), primary_key=True),
    TS("assigned_at", False),
    Column("assigned_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

# ============================================================================ sales actions
signal_feedback = Table(
    "signal_feedback", metadata,
    Column("id", Integer, primary_key=True),
    Column("account_id", Integer, nullable=False, index=True),
    Column("rule", String(64), nullable=False),
    # accepted | dismissed | won | lost | reopened
    Column("status", String(16), nullable=False),
    Column("note", Text),
    Column("outcome_value", Float),
    Column("evidence", Text, nullable=False, server_default="[]"),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    TS("created_at", False),
)

# ============================================================================ website sessions, quotes, orders, privacy
web_sessions = Table(
    "web_sessions", metadata,
    Column("id", Integer, primary_key=True),
    Column("session_id", String(64), nullable=False, unique=True),
    TS("started_at", False),   # when the visit happened
    TS("ingested_at", False),  # when SUTRA learned about it
    Column("email", String(254), index=True),  # only when the visitor signed in or filled a form
    Column("ip_hash", String(64), index=True),  # keyed hash; the raw address is never stored
    Column("network", String(120)),
    Column("device", String(16)),
    Column("items", Text, nullable=False, server_default="[]"),  # JSON [{sku, views, seconds}]
    Column("cart_value", Float, nullable=False, server_default="0"),
    Column("origin", String(16), nullable=False, server_default="synthetic"),
)

quotes = Table(
    "quotes", metadata,
    Column("id", Integer, primary_key=True),
    Column("quote_no", String(32), nullable=False, unique=True),
    Column("account_id", Integer, nullable=False, index=True),
    # draft | sent | won | lost
    Column("status", String(16), nullable=False),
    Column("play", String(32)),
    Column("bill_to", Text, nullable=False),
    Column("lines", Text, nullable=False),
    Column("totals", Text, nullable=False),
    Column("note", Text),
    Column("total", Float, nullable=False),
    Column("max_discount", Float, nullable=False, server_default="0"),
    Column("approved_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    TS("created_at", False),
    TS("sent_at"),
    TS("closed_at"),
    TS("valid_until"),
    # payment terms, a key of quotes.TERMS. Empty on quotes made before terms were recorded.
    Column("terms", String(16)),
    # the proforma invoice shares the quote's items and totals, so only its number and date are kept
    Column("proforma_no", String(32), unique=True, index=True),
    TS("proforma_at"),
)

# What was agreed when the quote was won. Never edited: everything later is a row in order_events.
orders = Table(
    "orders", metadata,
    Column("id", Integer, primary_key=True),
    Column("order_no", String(32), nullable=False, unique=True),
    Column("account_id", Integer, nullable=False, index=True),
    Column("quote_id", Integer, ForeignKey("quotes.id", ondelete="SET NULL"), unique=True),
    Column("customer_po", String(64)),
    Column("bill_to", Text, nullable=False),
    Column("lines", Text, nullable=False),
    Column("totals", Text, nullable=False),
    Column("terms", String(16)),
    Column("promised_date", String(10), nullable=False),  # the first promise; later ones are events
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    TS("created_at", False),
)

# dispatch | payment | promise | cancel. ``n`` is the position in the order's history, so two people
# saving at the same moment cannot both win.
order_events = Table(
    "order_events", metadata,
    Column("id", Integer, primary_key=True),
    Column("order_id", Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
    Column("n", Integer, nullable=False),
    Column("kind", String(16), nullable=False),
    Column("day", String(10), nullable=False),
    Column("data", Text, nullable=False, server_default="{}"),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    TS("created_at", False),
    TS("undone_at"),
    Column("undone_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
    UniqueConstraint("order_id", "n"),
)

# A person asked for their data to be deleted. Only a keyed hash of the identifier is kept, so a later
# import of the same e-mail or phone can be dropped without storing the identifier itself.
privacy_suppressions = Table(
    "privacy_suppressions", metadata,
    Column("identifier_hash", String(64), primary_key=True),
    Column("kind", String(16), nullable=False),  # email | phone
    TS("created_at", False),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

# ============================================================================ integrations
connectors = Table(
    "connectors", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(120), nullable=False, unique=True),
    Column("provider", String(32), nullable=False),  # generic_rest | shopify | zoho_desk | ...
    Column("source", String(32), nullable=False),  # target raw source system
    Column("config", Text, nullable=False, server_default="{}"),  # non-secret settings
    Column("secret_env", String(128)),  # NAME of the env var holding the credential, never the credential
    Column("enabled", Boolean, nullable=False, server_default="0"),
    Column("schedule_minutes", Integer),
    Column("cursor", Text),  # incremental sync watermark
    TS("last_sync_at"),
    Column("last_status", String(24)),
    TS("created_at", False),
    Column("created_by", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

sync_runs = Table(
    "sync_runs", metadata,
    Column("id", Integer, primary_key=True),
    Column("connector_id", Integer, ForeignKey("connectors.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("kind", String(16), nullable=False),  # test | sync
    TS("started_at", False),
    TS("finished_at"),
    Column("status", String(16), nullable=False),  # running | success | failed | partial
    Column("fetched", Integer, nullable=False, server_default="0"),
    Column("ingested", Integer, nullable=False, server_default="0"),
    Column("skipped", Integer, nullable=False, server_default="0"),
    Column("pages", Integer, nullable=False, server_default="0"),
    Column("errors", Text, nullable=False, server_default="[]"),
    Column("cursor_before", Text),
    Column("cursor_after", Text),
    Column("batch_id", Integer, ForeignKey("import_batches.id", ondelete="SET NULL")),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="SET NULL")),
)

webhook_sources = Table(
    "webhook_sources", metadata,
    Column("id", Integer, primary_key=True),
    Column("slug", String(64), nullable=False, unique=True),
    Column("name", String(120), nullable=False),
    Column("signature_scheme", String(32), nullable=False, server_default="hmac_sha256"),  # hmac_sha256 | shopify | none
    Column("signature_header", String(64), nullable=False, server_default="X-Sutra-Signature"),
    Column("secret_env", String(128)),  # preferred: env var name
    Column("secret", String(128)),  # fallback: generated secret (shown masked)
    Column("enabled", Boolean, nullable=False, server_default="1"),
    Column("field_map", Text, nullable=False, server_default="{}"),
    TS("created_at", False),
)

webhook_events = Table(
    "webhook_events", metadata,
    Column("id", Integer, primary_key=True),
    Column("source_id", Integer, ForeignKey("webhook_sources.id", ondelete="CASCADE"), nullable=False),
    Column("event_id", String(128), nullable=False),  # idempotency key
    Column("event_type", String(64), nullable=False),
    TS("received_at", False),
    TS("processed_at"),
    Column("signature_valid", Boolean, nullable=False),
    # received | processed | failed | rejected | duplicate
    Column("status", String(16), nullable=False),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("payload", Text, nullable=False),
    Column("error", Text),
    Column("record_ids", Text, nullable=False, server_default="[]"),
    Column("payload_sha256", String(64), nullable=False),
    UniqueConstraint("source_id", "event_id", name="uq_webhook_events_source_event"),
)
Index("ix_webhook_events_status", webhook_events.c.status)

news_sources = Table(
    "news_sources", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(120), nullable=False),
    Column("url", String(500), nullable=False, unique=True),
    Column("kind", String(16), nullable=False, server_default="rss"),
    Column("enabled", Boolean, nullable=False, server_default="1"),
    TS("last_fetched_at"),
    Column("last_status", String(255)),
    TS("created_at", False),
)

news_items = Table(
    "news_items", metadata,
    Column("id", Integer, primary_key=True),
    Column("source_id", Integer, ForeignKey("news_sources.id", ondelete="SET NULL")),
    Column("url", String(1000), nullable=False),
    Column("url_hash", String(64), nullable=False, unique=True),
    Column("title_hash", String(64), nullable=False, index=True),
    Column("title", String(500), nullable=False),
    Column("summary", Text),
    TS("published_at"),
    TS("fetched_at", False),
    Column("kinds", Text, nullable=False, server_default="[]"),  # Funding | Grant | Hiring | ...
    Column("matched_account_id", Integer),
    Column("match_score", Float),
    Column("match_detail", Text),
    # unverified | linked | dismissed  (news is never treated as verified fact)
    Column("status", String(16), nullable=False, server_default="unverified"),
    Column("record_id", String(16)),
)

# ============================================================================ audit
audit_events = Table(
    "audit_events", metadata,
    Column("id", Integer, primary_key=True),
    TS("ts", False),
    Column("user_id", Integer),
    Column("user_email", String(254)),
    Column("action", String(64), nullable=False, index=True),
    Column("entity_type", String(32)),
    Column("entity_id", String(64)),
    Column("before", Text),
    Column("after", Text),
    Column("reason", Text),
    Column("related", Text, nullable=False, server_default="[]"),
    Column("ip", String(64)),
    Column("prev_hash", String(64), nullable=False),
    Column("hash", String(64), nullable=False, unique=True),
)
Index("ix_audit_events_entity", audit_events.c.entity_type, audit_events.c.entity_id)
Index("ix_audit_events_ts", audit_events.c.ts)

ALL_DATA_TABLES = [t.name for t in metadata.sorted_tables]
