import { useCallback, useEffect, useRef, useState } from 'react'

export type Dict = Record<string, unknown>

export interface Reason { signal: string; weight: number; detail: string }
export interface Pair { rec_a: string; rec_b: string; score: number; band: string; status: string; reasons: Reason[] }
export interface SkuCard { sku: string; name: string; unit_price: number; category: string }
export interface GstinBranch { gstin: string; state_code: string; state_name: string; pan: string; valid: boolean; city?: string; area?: string; pin?: string; record_ids: string[] }
export interface LineageField {
  field: string; label: string; golden_value: string; winning_source: string; source_record_id: string
  updated_at: string | null; trust_rank: number; rule: string
  confidence?: number; level?: string; agree?: string[]; disagree?: string[]; single_source?: boolean; conflict?: boolean; previous_value?: string | null; previous_source?: string | null; override_id?: number
  competing_values: { value: string; source: string; record_id: string; updated_at: string | null; trust_rank: number }[]
}
export interface Signal {
  id: string; rule: string; title: string; rationale: string; trigger_evidence: string[]; recommended: SkuCard[]
  est_value: number; urgency: string; confidence: number; account_id: number; account_name: string; region: string
  vertical: string; health: number; gate: string | null; gate_evidence: string[]; gate_detail?: string
  feedback?: { status: string; note: string | null; at: string; by: string | null; outcome_value: number | null } | null
  inference?: string; peers?: { account_id: number; name: string }[]
}
export interface Invoice { ev: string; record_id: string; invoice_no: string; date: string; amount: number; payment_status: string; gstin: string; branch: string; lines: { sku: string; name: string; qty: number; amount: number; hsn?: string | null }[]
  bill_to?: Address | null; ship_to?: Address | null }
export interface Address { city: string | null; area: string | null; pin: string | null; state_code?: string | null }
export interface UpdateReport { mode: 'incremental' | 'full'; reason: string | null; new_records: number; records_regrouped: number; records_total: number; customers_rebuilt: number; customers_total: number; ms: number }
export interface Ticket { ev: string; record_id: string; ticket_no: string; date: string; severity: string; status: string; category: string; subject: string; contact?: string }
export interface Rfq { ev: string; record_id: string; rfq_no: string; date: string; status: string; items: { sku: string; name: string; qty: number }[]; est_value: number; channel?: string; email?: string }
export interface PublicSignal { ev: string; record_id: string; kind: string; date: string; title: string; excerpt: string; url: string; confidence: number }
export interface Contact { name: string; title: string; email: string; source: string; record_id: string; ev: string }
export interface PrepItem { text: string; evidence: string[] }

export interface Brief {
  account: {
    account_id: number; kind: string; name: string; legal_name: string; pan: string | null; entity_type: string | null; vertical: string
    city: string; area: string; state_code: string; state_name: string; pin: string; region: string; domain: string; phone: string | null
    health: number; health_factors: string[]; lifetime_revenue: number; last_order_date: string | null; open_rfq_value: number
    source_counts: Record<string, number>; record_ids: string[]; promoted: boolean
  }
  gstin_branches: GstinBranch[]; gstin_badge: string
  quarterly_spend: { quarter: string; amount: number }[]; categories: { category: string; amount: number }[]
  skus: { sku: string; name: string; qty: number; amount: number; orders: number; evidence: string[] }[]
  invoices: Invoice[]; open_rfqs: Rfq[]; active_quotes: Rfq[]; support_alerts: Ticket[]; tickets: Ticket[]
  contacts: Contact[]; public_momentum: PublicSignal[]; signals: Signal[]
  meeting_prep: { opening_hook: PrepItem; discovery_questions: PrepItem[]; risk_mitigation: PrepItem[]; cross_sell: PrepItem[] }
  lineage: Record<string, LineageField>; markdown: string; evidence_ids: string[]
  llm: { available: boolean; result: { provider: string; opening_hook: string } | null }
  data_origin?: string[]
  overrides?: { id: number; field: string; value: string | null; previous_value: string | null; reason: string; created_at: string; revoked_at?: string | null; user_email: string | null }[]
  assigned_to?: { id: number; name: string; email: string }[]
  monthly_spend?: { month: string; amount: number }[]
  yearly_spend?: { year: string; amount: number }[]
}

export interface Facet { type: string; value: unknown; label: string }
export interface TerritoryRow {
  account_id: number; name: string; region: string; city: string; area: string; pin: string; state_code: string; vertical: string
  revenue: number; last_order: string | null; health: number; open_tickets: number; signals: number; branches: number
  top_categories: string[]; open_pipeline: number; evidence: string[]; delivers_here?: { pin: string; area: string | null; orders: number }[]
}
export interface TerritoryResult {
  query: string; facets: Facet[]; ignored?: string[]; fts_query: string
  kpis: { matching_accounts: number; total_revenue: number; high_priority_signals: number; open_pipeline: number }
  hub_revenue: { region: string; revenue: number; accounts: number }[]; rows: TerritoryRow[]
}

export interface Lead {
  lead_id: string; type: string; account_id: number; name: string; vertical: string; region: string; city: string; area: string; pin: string
  domain: string; score: number; breakdown: { factor: string; score: number; max: number }[]; budget_note: string; reasoning: string[]
  recommended_bundle: SkuCard[]; lookalikes: { account_id: number; name: string }[]; evidence: string[]; triggers: PublicSignal[]
  est_value: number; promotable: boolean; category?: string; fact_status?: string
}

export interface Metrics {
  pairwise_precision: number; pairwise_recall: number; pairwise_f1: number; cluster_purity: number; over_merged_clusters: number
  under_merged_entities: number; true_pairs: number; predicted_pairs: number; true_positive_pairs: number; labeled_records: number
  auto_merged_pairs: number; self_decided_joined: number; self_decided_apart: number; manual_approved_pairs: number; manual_rejected_pairs: number
  flagged_invalid_gstins: number; bridge_edges_pruned: number; pan_conflict_splits: number; raw_records: number; clusters: number
  resolved_accounts: number; prospects: number; unresolved_fragments: number; resolution_trust_score: number; valid_gstins: number
  blocking: { blocks: number; candidate_pairs: number; naive_pairs: number }
  thresholds: { auto_merge: number; review_min: number; bridge_prune_below: number }
  negative_trap_checks: { checked: number; violations: number; by_case: Record<string, { pairs: number; satisfied: number }> }
  pruned_edges?: { rec_a: string; rec_b: string; score: number; reason: string; detail: string }[]
  engine?: string; engine_note?: string | null; er_config?: Record<string, number>; conflict_pairs?: number; evaluation_note?: string
}

export interface RecSummary { record_id: string; ev: string; source: string; name: string | null; gstin: string | null; email: string | null; phone: string | null; city: string | null; pin: string | null; account_id: number | null; account_name: string | null; account_kind: string | null }

export interface GraphNodeData {
  nodeType: string; label: string; sub?: string; evidence?: string[]; account_id?: number; kind?: string; revenue?: number
  health?: number; severity?: string; status?: string; gated?: boolean; verified?: boolean; peer?: boolean; region?: string; vertical?: string
  [key: string]: unknown
}
export interface GraphPayload {
  view: string; nodes: { id: string; type: string; position: { x: number; y: number }; data: GraphNodeData }[]
  edges: { id: string; source: string; target: string; label?: string; animated?: boolean; data: { rel: string; evidence: string[] } }[]
  counts: Record<string, number>; regions?: string[]; center?: string
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

function readCookie(name: string): string | null {
  const m = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`))
  return m ? decodeURIComponent(m[1]) : null
}

/** Session expiry bus: the auth layer listens and shows the sign-in screen. */
const authListeners = new Set<() => void>()
export function onAuthExpired(fn: () => void) { authListeners.add(fn); return () => { authListeners.delete(fn) } }

async function raw(path: string, init?: RequestInit): Promise<Response> {
  const method = (init?.method ?? 'GET').toUpperCase()
  const headers = new Headers(init?.headers)
  if (!(init?.body instanceof FormData) && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  if (method !== 'GET' && method !== 'HEAD') {
    const csrf = readCookie('sutra_csrf')
    if (csrf) headers.set('X-CSRF-Token', csrf)
  }
  const res = await fetch(path, { ...init, headers, credentials: 'same-origin' })
  if (!res.ok) {
    let msg = res.statusText
    try { const j = await res.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail) } catch { /* non-JSON error body */ }
    if (res.status === 401 && !path.startsWith('/api/auth/')) authListeners.forEach((l) => l())
    throw new ApiError(res.status, msg)
  }
  return res
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await raw(path, init)
  return res.json() as Promise<T>
}

export const post = <T,>(path: string, body: unknown) => api<T>(path, { method: 'POST', body: JSON.stringify(body) })
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: 'PUT', body: JSON.stringify(body) })
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: 'PATCH', body: JSON.stringify(body) })
export const del = <T,>(path: string, body?: unknown) => api<T>(path, { method: 'DELETE', body: body === undefined ? undefined : JSON.stringify(body) })
export const upload = <T,>(path: string, form: FormData) => api<T>(path, { method: 'POST', body: form })

/** Download a server-generated file (CSV / JSON) with the session and CSRF headers. */
export async function downloadFrom(path: string, filename: string, body?: unknown) {
  const res = await raw(path, body === undefined ? undefined : { method: 'POST', body: JSON.stringify(body) })
  const blob = await res.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** Global data-version bus: any mutation bumps it so every view refetches live data. */
type Listener = () => void
const listeners = new Set<Listener>()
let dataVersion = 0
export function bumpData() { dataVersion += 1; listeners.forEach((l) => l()) }
export function useDataVersion() {
  const [v, setV] = useState(dataVersion)
  useEffect(() => { const l = () => setV(dataVersion); listeners.add(l); return () => { listeners.delete(l) } }, [])
  return v
}

export function useApi<T>(path: string | null) {
  const version = useDataVersion()
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(!!path)
  const seq = useRef(0)
  const load = useCallback(() => {
    if (!path) { setLoading(false); return }
    const my = ++seq.current
    setLoading(true)
    api<T>(path)
      .then((d) => { if (my === seq.current) { setData(d); setError(null) } })
      .catch((e: Error) => { if (my === seq.current) setError(e.message) })
      .finally(() => { if (my === seq.current) setLoading(false) })
  }, [path])
  useEffect(() => { load() }, [load, version])
  return { data, error, loading, reload: load, setData }
}

export interface Me {
  user: { id: number; email: string; name: string; role: string; role_label: string; territories: string[]; permissions: string[]
    must_change_password: boolean; territory_scoped: boolean; masks_pii: boolean; assigned_accounts: number[] }
  csrf_token: string
  roles: Record<string, { label: string; scope: string; permissions: string[] }>
  permissions: Record<string, string>
}

export interface Paged<T> { items: T[]; total: number; page: number; page_size?: number }
