# Getting real data into SUTRA

SUTRA does not know which systems Think Robotics runs. Nothing is connected until someone with access to those systems configures it. Every record shows where it came from (synthetic, imported file, API connector, webhook, news), and the dashboard warns while everything is still synthetic.

## 1. File import (works today, no credentials needed)

**Imports** screen (Sales Manager, Data Reviewer, Super Admin):

1. Upload a `.csv` or `.xlsx` export and pick what it contains: customer master, GST invoices, support tickets, RFQs or public evidence.
2. Check the suggested column mapping. Mappings are remembered for files with the same headers.
3. Validate. Each row is shown as valid, warning, error, duplicate or merged (several invoice lines folded into one invoice). Normalisation steps are recorded per row: GSTIN clean-up, E.164 phones, state name to code, dates in many formats including Excel serials, ₹/lakh/crore amounts.
4. Commit the valid rows (optionally including warnings). Download rejected rows as CSV to fix and re-import.
5. A committed batch can be rolled back. Its records leave the graph, and the rollback is audited.

Duplicates are detected by external id, or by invoice, ticket, RFQ number or URL, both against the database and within the file.

## 2. API connectors (need credentials from the system owner)

**Integrations → Connectors** (Super Admin):

| Provider | Status |
|---|---|
| Generic REST | Works with any JSON API described by configuration. Tested with mocked servers. |
| Shopify Admin GraphQL (orders, customers) | Built from Shopify's public documentation (API version 2026-10). **Not tested against Think Robotics' store.** Public signals suggest the storefront runs on Shopify, but nobody has confirmed this or issued a token. |
| Zoho Desk (tickets) | Built from Zoho's public documentation. **Not tested against Think Robotics' help desk.** `help.thinkrobotics.com` looks like Zoho Desk, but that is unconfirmed. |

Credentials: put the token in an environment variable (for example `SHOPIFY_ADMIN_TOKEN`) and enter only the variable name in the connector. Restart the app after adding a variable. **Test** fetches one page without saving anything. **Sync** imports new records since the last watermark, and each run is recorded with counts and errors.

Generic REST settings (JSON):

```json
{
  "base_url": "https://crm.example.com/api",
  "path": "/v2/companies",
  "records_path": "data.items",
  "auth": {"type": "bearer"},
  "pagination": {"type": "page", "page_param": "page", "size_param": "per_page", "page_size": 100},
  "incremental": {"param": "updated_since", "record_field": "updated_at"},
  "rate_limit_per_sec": 2,
  "retries": 4,
  "field_map": {"external_id": "id", "name": "company_name", "gstin": "gst_number", "email": "email", "phone": "phone", "city": "address.city", "pin": "address.pincode"}
}
```

- Auth types: `none`, `bearer`, `api_key_header` (`header`), `api_key_query` (`param`), `basic` (variable holds `user:password`).
- Pagination types: `none`, `page`, `offset`, `cursor` (`cursor_param`, `cursor_path`), `link_header`.
- Retries use exponential back-off and honour `Retry-After`.
- `schedule_minutes` (5 to 10080) makes the background job sync it automatically.

## 3. Webhooks (need the sending system to be configured)

**Integrations → Webhooks**: create a source to get its URL (`/api/webhooks/<slug>`) and a signing secret, shown once.

- `hmac_sha256` scheme: send `X-Sutra-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>`. The body is `{"id": "...", "type": "customer.created", "data": {...}}`. Types: `customer.created/updated`, `order.created`, `invoice.created`, `ticket.created/updated`, `rfq.created`.
- `shopify` scheme: Shopify's own `X-Shopify-Hmac-Sha256`, `X-Shopify-Webhook-Id` and `X-Shopify-Topic` headers. Topics: `orders/create`, `orders/paid`, `customers/create`, `customers/update`.
- Repeated event ids are ignored. Failed events are listed and can be replayed. `ticket.updated` changes the existing ticket and records the change.

## 4. News and public signals (need feed URLs)

**Integrations → News**: add RSS or Atom feeds you are allowed to use (for example a publisher's public RSS feed or a Google Alerts RSS feed). No feeds are configured by default, and SUTRA does not scrape sites.

Items are classified (funding, grant, accelerator, hiring, launch, expansion) and matched to accounts by distinctive name tokens. Only near-certain matches link automatically. Everything else waits for a person to link or dismiss it. Linked news is labelled "Public news · unverified" everywhere.

## 5. GST registration status (needs a GSP contract)

GSTINs are always checked offline for format, state code, embedded PAN and the mod-36 check digit. Confirming that a GSTIN is currently registered needs a licensed GST Suvidha Provider. Set `SUTRA_GST_PROVIDER=http`, `SUTRA_GST_API_URL` (with `{gstin}` placeholder) and the key variable. Until then, registration status shows "unavailable". SUTRA never scrapes the GST portal.

## What cannot be done without the owners

| Needs | From whom |
|---|---|
| Shopify Admin API token (read orders and customers) | Store owner |
| Zoho Desk OAuth token and org id | Help desk admin |
| CRM / ERP / Tally API or regular exports | Finance and sales ops |
| News feed URLs | Marketing or sales |
| GSP account and API key | Finance / GST consultant |
| SMTP account for password-reset e-mail | IT |
