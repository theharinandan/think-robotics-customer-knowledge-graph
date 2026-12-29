import type { Message, Stage } from './sales'

export interface Reason { kind: string; label: string; text: string; how: string; evidence: string[] }
export interface Need {
  kind: string; label: string; sku: string; name: string; category: string; qty: number; value: number; sure: number; reasons: Reason[]; due_in?: number; url?: string | null
  because?: { sku: string; name: string; both: number; of: number; share: number; usual: number; lift: number }; peers?: { account_id: number; name: string }[]; first_fix: { text: string; ev: string } | null
  account_id?: number; account?: string; industry?: string; city?: string | null; contact?: string | null
}
export interface Tested { cases: number; customers: number; products: number; used: string; methods: { method: string; name: string; hit3: number | null }[]; random: number; enough: boolean }
export interface NeedsPage { items: Need[]; tested: Tested; pairs: { a: string; b: string; both: number; of: number; share: number; usual: number; lift: number }[]; kinds: Record<string, number>; customers: number; value: number }

export interface Part { key?: string; name: string; score: number; max: number; text: string }
export interface Lead {
  account_id: number; name: string; industry: string | null; city: string | null; pin: string | null; score: number; level: string; parts: Part[]; reasons: { kind: string; date: string; title: string; ev: string; url: string | null }[]; sources: string[]
  alike: { account_id: number; name: string; similarity: number; industry: string; bought: string[] }[]; offer: { sku: string; name: string; price: number; from: string }[]
  contact: { name: string | null; email: string | null; phone: string | null }; evidence: string[]; message: Message
}
export interface LeadsPage { items: Lead[]; held: number; customers: number; tested: { customers: number; hit: number | null; popular: number | null }; levels: Record<string, number> }

export interface Company {
  account_id: number; name: string; industry: string | null; city: string | null; pin: string | null; revenue: number; orders: number; last_order: string | null; records: number; sources: number
  open_problems: number; open_enquiries: number; customer: boolean; gstin: string | null
}
export interface CompanyNext { needs: Need[]; lead: Lead | null; stage: Stage; card: Company; robot: Machine | null; rhythm: Rhythm | null }

export interface MachinePart { job: string; label: string; state: 'bought' | 'asked' | 'missing' | 'unsold'; products: string[]; qty: number; evidence: string[]; sku?: string | null; price?: number | null; value?: number; peers?: number; of?: number }
export interface Machine {
  account_id: number; account: string; city: string | null; industry: string | null; chance: number; guesses: { key: string; name: string; chance: number }[]; machine: string | null; name: string | null; a: string | null; level: string; parts: MachinePart[]
  extra: { job: string; label: string; products: string[]; evidence: string[] }[]; have: number; total: number; value: number; units: number; stage: string; why: string
}
export interface MachinesPage { items: Machine[]; unsure: Machine[]; kinds: { key: string; name: string; customers: number; value: number; parts: string[] }[]; value: number; check: { cases: number; found: number | null; random: number | null; customers: number; fits: number | null; not_sure: number; enough: boolean } }

export interface Rhythm { account_id: number; usual: number; since: number; times: number; rare: number | null; level: string | null; expected: string; last: string; orders: number; days: string[]; why: { kind: string; text: string; do: string; ev: string }[] }
export interface Quiet extends Rhythm { account: string; city: string | null; region: string | null; industry: string | null; year_value: number; phone: string | null; contact: string | null; evidence: string[] }
export interface LeavingPage { items: Quiet[]; watched: number; customers: number; span: number; enough: boolean; need_days: number; need_orders: number; at_risk: number; today: string; tested: { flagged: number; flagged_silent: number; other: number; right: number | null; normal: number | null; enough: boolean } | null }

export interface Info { records: number; sources: { key: string; label: string; records: number }[]; from: string | null; to: string | null; as_of: string; sample: boolean; file: string | null; loaded_at: string | null; products: number; max_mb: number; can_replace: boolean }

export interface Clean { field: string; before: string; after: string; note: string }
export interface Rec { id: string; ev: string; source: string; date: string | null; name: string | null; gstin: string | null; email: string | null; phone: string | null; city: string | null; pin: string | null; clean: Clean[] }
export interface PairView { a: string; b: string; how: string; points: number; clues: { label: string; points: number; detail: string }[]; model: { sure: number; looked_at: string[] } | null; said: string | null; notes: string[] }
export interface Step { record: Rec; to: string | null; to_name: string | null; how: string | null; link: PairView | null; more: number }
export interface Story {
  account_id: number; name: string; legal_name: string; pan: string | null; city: string | null; records: number; steps: Step[]; hidden: number
  apart: (PairView & { record: Rec; account: { account_id: number; name: string } })[]; result: { label: string; value: string; from: string; level: string | null; others: number }[]
}
export interface MergePage {
  funnel: { records: number; possible: number; compared: number; companies: number; merged: number }; decided: Record<string, number>; conflicts: number; bad_gstins: number; line: number; can_decide: boolean
  companies: { account_id: number; name: string; city: string | null; records: number; spellings: number; names: string[]; sources: number; used: string[] }[]
  unsure: (Omit<PairView, 'a' | 'b'> & { a: Rec; b: Rec; account_a: { account_id: number; name: string }; account_b: { account_id: number; name: string } })[]
  weights: { clue: string; points: number; why: string }[]
  model: { join: number; alone: number; ask: number; clues: number; trees: number; trained_on: number; tested: { name: string; sets: number; rules: { found: number; wrong: number }; both: { found: number; wrong: number } }[] | null }
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString('en-IN')} ${n === 1 ? one : many}`
