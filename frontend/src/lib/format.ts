export function inr(v: number | null | undefined, compact = true): string {
  const n = Number(v ?? 0)
  if (compact) {
    if (n >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`
    if (n >= 1e5) return `₹${(n / 1e5).toFixed(2)} L`
  }
  return `₹${n.toLocaleString('en-IN', { maximumFractionDigits: n % 1 ? 2 : 0 })}`
}

/** Exact amount with paise, for anything that has to be paid. */
export const money = (v: number) => `${v < 0 ? '−' : ''}₹${Math.abs(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

export function inrAxis(v: number): string {
  if (v >= 1e7) return `${(v / 1e7).toFixed(1)}Cr`
  if (v >= 1e5) return `${(v / 1e5).toFixed(0)}L`
  if (v >= 1e3) return `${(v / 1e3).toFixed(0)}k`
  return String(v)
}

export function pct(v: number | null | undefined, digits = 1): string {
  return `${(Number(v ?? 0) * 100).toFixed(digits)}%`
}

export function fmtDate(d: string | null | undefined): string {
  if (!d) return '—'
  const dt = new Date(d.length <= 10 ? `${d}T00:00:00` : d)
  return dt.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
}

export function daysAgo(d: string | null | undefined, ref = '2026-12-06'): number {
  if (!d) return 9999
  return Math.round((new Date(`${ref}T00:00:00`).getTime() - new Date(`${d.slice(0, 10)}T00:00:00`).getTime()) / 86400000)
}

export const SOURCE_LABEL: Record<string, string> = {
  ERP_GST_INVOICE: 'ERP · GST Invoice', CRM_MASTER: 'CRM Master', SUPPORT_TICKET: 'Support Ticket', WEB_RFQ: 'Web RFQ', PUBLIC_EVIDENCE: 'Public Evidence',
}

export const SOURCE_TONE: Record<string, string> = {
  ERP_GST_INVOICE: 'bg-blue-50 text-blue-700 ring-blue-200 dark:bg-blue-950/50 dark:text-blue-300 dark:ring-blue-900',
  CRM_MASTER: 'bg-violet-50 text-violet-700 ring-violet-200 dark:bg-violet-950/50 dark:text-violet-300 dark:ring-violet-900',
  SUPPORT_TICKET: 'bg-rose-50 text-rose-700 ring-rose-200 dark:bg-rose-950/50 dark:text-rose-300 dark:ring-rose-900',
  WEB_RFQ: 'bg-amber-50 text-amber-700 ring-amber-200 dark:bg-amber-950/50 dark:text-amber-300 dark:ring-amber-900',
  PUBLIC_EVIDENCE: 'bg-teal-50 text-teal-700 ring-teal-200 dark:bg-teal-950/50 dark:text-teal-300 dark:ring-teal-900',
}

export function downloadText(filename: string, text: string, mime = 'text/plain') {
  const blob = new Blob([text], { type: mime })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function toCsv(rows: Record<string, unknown>[], cols: { key: string; label: string }[]): string {
  const esc = (v: unknown) => {
    const s = Array.isArray(v) ? v.join('; ') : String(v ?? '')
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  return [cols.map((c) => esc(c.label)).join(','), ...rows.map((r) => cols.map((c) => esc(r[c.key])).join(','))].join('\n')
}
