export type Level = 'Confirmed' | 'Likely' | 'Weak' | 'Unknown'

export interface QuoteLine { sku: string; name: string; qty: number; unit_price: number }
export interface Stage { stage: string; step: number; why: string; evidence: string[]; confidence: number; do: string }
export interface Message { en: string; hi: string; whatsapp_en: string; whatsapp_hi: string; mail: string }
export interface Action {
  id: string; rank: number; account_id: number; name: string; kind: string; vertical: string; area: string | null; city: string | null; pin: string | null
  play: string; play_name: string; go: 'ticket' | 'quote' | 'message'; headline: string; why: string[]; evidence: string[]; lines: QuoteLine[]
  value: number; rate: number; sure: number; urgency: number; expected: number; score: number; working: boolean; contact: string | null; health: number | null
  stage: Stage | null; identity: Level | null; also: { play: string; play_name: string; headline: string; expected: number }[]; message: Message
}
export interface PlayStat { play: string; name: string; about: string; count: number; value: number; expected: number; start: number; rate: number; won: number; lost: number }
export interface Today {
  as_of: string; items: Action[]; plays: PlayStat[]; prior_weight: number; territory: string[] | null; visits_unknown: { count: number; total: number }
  summary: { actions: number; expected_total: number; expected_top10: number; value_top10: number; stuck: number; stuck_value: number }
}

export interface PinInfo {
  status: 'ok' | 'conflict' | 'unlisted' | 'missing'; pin: string | null; note?: string; district?: string; state?: string
  suggestions?: { pin: string; district: string | null; state: string | null; confidence: number; why: string[] }[]
}
export interface Match { account_id: number; kind: string; name: string; vertical: string; area: string | null; city: string | null; pin: string | null; revenue: number; confidence: number; level: Level; why: string[]; from?: { records: number; joined: number | null; systems: number; last_seen: string | null; evidence: string[] } }
export interface Answer {
  query: string; read_as: string; status: 'found' | 'maybe' | 'unknown'; headline: string; matches: Match[]; also?: Match[]; checked: string[]; settle: string | null
  pin?: PinInfo; evidence?: string; new_branch?: boolean; new_contact?: boolean; facets?: { label: string }[]
}

export interface Fact { field: string; value: string | null; level: Level; confidence: number; agree: string[]; disagree: string[]; last_seen: string | null; competing: string[]; ev: string | null }
export interface Snapshot {
  account: { account_id: number; kind: string; name: string; vertical: string; area: string | null; city: string | null; pin: string | null; region: string; state_name: string | null; health: number; lifetime_revenue: number; last_order_date: string | null; branches: number; records: number }
  identity: { confidence: number; level: Level; why: string }; pin_check: PinInfo
  pin_issues: { ev: string; pin: string; status: string; note: string; suggestion: { pin: string; why: string[]; confidence: number } | null }[]
  unknown: string[]; stage: Stage; action: Action | null; say: { text: string; evidence: string[] }; ask: { text: string; evidence: string[] }[]; avoid: { text: string; evidence: string[] }; facts: Fact[]
  browsing: { when: string; days: number; device: string | null; items: { sku: string; name: string; views: number; seconds: number }[]; cart_value: number; confidence: number; reason: string; searches?: string[]; browser?: string | null }[]
  delivers_to?: { pin: string; city: string | null; area: string | null; orders: number; last: string; ev: string }[]
  bought: { sku: string; name: string; qty: number; orders: number; ev: string }[]; cycles: { name: string; gap: number; due_in: number }[]
  open_tickets: { no: string; severity: string; subject: string; days: number; ev: string }[]; waiting: { no: string; status: string; days: number; value: number; ev: string }[]
  contacts: { name: string; title: string | null; email: string; ev: string }[]; news: { kind: string; title: string; date: string; ev: string }[]; quotes: { id: number; quote_no: string; status: string; total: number }[]
}

export interface Totals { gross: number; discount: number; taxable: number; split: string; cgst: number; sgst: number; igst: number; tax: number; total: number; why: string }
export interface QuoteCalcLine extends QuoteLine { discount: number; effective_discount: number; gst_rate: number; taxable: number; tax: number; amount: number }
export interface BillTo { name: string; gstin: string | null; contact: string | null; area: string | null; city: string | null; pin: string | null; delivery_state: string; delivery_state_name: string }
export interface QuotePreview { lines: QuoteCalcLine[]; totals: Totals; max_discount: number; needs_approval: boolean; approval_above: number; bill_to: BillTo; warnings: string[] }
export interface Quote {
  id: number; quote_no: string; account_id: number; account_name?: string; status: 'draft' | 'sent' | 'won' | 'lost'; play: string | null; bill_to: BillTo; lines: QuoteCalcLine[]; totals: Totals; note: string | null; total: number
  max_discount: number; needs_approval: boolean; approval_above: number; created_by_name: string | null; approved_by_name: string | null; created_at: string; sent_at: string | null; closed_at: string | null; valid_until: string
  supplier: { name: string; state_code: string; state: string }
}

export const PLAY_TONE: Record<string, 'slate' | 'cobalt' | 'verified' | 'review' | 'alert' | 'violet' | 'teal'> = {
  FIX_FIRST: 'alert', STALE_QUOTE: 'cobalt', REORDER_DUE: 'verified', COLLECT: 'review', BROWSING: 'violet', NEXT_NEED: 'teal', WIN_BACK: 'slate', WHITESPACE: 'slate', NEW_LEAD: 'slate',
}
export const LEVEL_TONE: Record<Level, 'verified' | 'cobalt' | 'review' | 'slate'> = { Confirmed: 'verified', Likely: 'cobalt', Weak: 'review', Unknown: 'slate' }

export const pc = (v: number) => `${Math.round(v * 100)}%`
export const ago = (d: number) => (d <= 0 ? 'today' : d === 1 ? 'yesterday' : `${d} days ago`)
