import { useEffect, useMemo, useRef, useState } from 'react'
import { Building2, CornerDownLeft, FileSearch, Search } from 'lucide-react'
import { api } from '../lib/api'
import { useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { ADMIN_NAV, NAV } from './Shell'
import { useAuth } from '../lib/auth'
import { cx, Badge } from './ui'

interface Hit { type: 'account' | 'evidence'; id: number | string; label: string; sub?: string; kind?: string; account_id?: number }
interface Item { key: string; label: string; sub?: string; icon: 'nav' | 'account' | 'evidence'; badge?: string; run: () => void }

export function CommandPalette() {
  const { paletteOpen, setPaletteOpen, openEvidence } = useUi()
  const { navigate } = useRouter()
  const { can } = useAuth()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<Hit[]>([])
  const [idx, setIdx] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => { if (paletteOpen) { setQ(''); setIdx(0); setTimeout(() => inputRef.current?.focus(), 10) } }, [paletteOpen])
  useEffect(() => {
    if (!paletteOpen || !q.trim()) { setHits([]); return }
    const t = setTimeout(() => {
      api<{ hits: Hit[] }>(`/api/search?q=${encodeURIComponent(q)}`).then((r) => setHits(r.hits)).catch(() => setHits([]))
    }, 120)
    return () => clearTimeout(t)
  }, [q, paletteOpen])

  const items = useMemo<Item[]>(() => {
    const close = () => setPaletteOpen(false)
    const nav = [...NAV, ...ADMIN_NAV].filter((n) => (!n.perm || can(n.perm)) && (!q || n.label.toLowerCase().includes(q.toLowerCase())))
      .map((n) => ({ key: `nav-${n.to}`, label: n.label, sub: 'Go to view', icon: 'nav' as const, run: () => { navigate(n.to); close() } }))
    const acc = hits.map((h) => h.type === 'account'
      ? { key: `a-${h.id}`, label: h.label, sub: h.sub, icon: 'account' as const, badge: h.kind, run: () => { navigate(h.kind === 'prospect' ? '/leads' : `/meet/${h.id}`); close() } }
      : { key: `e-${h.id}`, label: h.label, sub: 'Open provenance', icon: 'evidence' as const, run: () => { openEvidence(String(h.id)); close() } })
    const ask = q.trim() ? [{ key: 'ask', label: `Ask: ${q.trim()}`, sub: 'Handles misspellings, phone numbers, PINs and questions', icon: 'nav' as const, run: () => { navigate(`/ask?q=${encodeURIComponent(q.trim())}`); close() } }] : []
    return [...acc, ...ask, ...nav]
  }, [hits, q, navigate, setPaletteOpen, openEvidence, can])

  if (!paletteOpen) return null
  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center bg-slate-900/30 px-4 pt-[12vh] backdrop-blur-[2px]" onClick={() => setPaletteOpen(false)}>
      <div className="w-full max-w-xl overflow-hidden rounded-xl border border-hairline bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-2 border-b border-hairline px-4 dark:border-slate-800">
          <Search className="h-4 w-4 text-slate-400" />
          <input ref={inputRef} value={q} onChange={(e) => { setQ(e.target.value); setIdx(0) }}
            onKeyDown={(e) => {
              if (e.key === 'Escape') setPaletteOpen(false)
              if (e.key === 'ArrowDown') { e.preventDefault(); setIdx((i) => Math.min(items.length - 1, i + 1)) }
              if (e.key === 'ArrowUp') { e.preventDefault(); setIdx((i) => Math.max(0, i - 1)) }
              if (e.key === 'Enter') items[idx]?.run()
            }}
            placeholder="Try “Vayu”, “ESP32-S3”, “Bhosari”, a GSTIN, or EV-0012" className="h-12 flex-1 bg-transparent text-[14px] outline-none placeholder:text-slate-400" />
          <kbd className="rounded border border-hairline px-1.5 font-mono text-[10.5px] text-slate-400 dark:border-slate-700">esc</kbd>
        </div>
        <ul className="max-h-[50vh] overflow-y-auto p-1.5">
          {items.length === 0 && <li className="px-3 py-6 text-center text-[13px] text-slate-400">No matches</li>}
          {items.map((it, i) => (
            <li key={it.key}>
              <button onMouseEnter={() => setIdx(i)} onClick={it.run}
                className={cx('flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left', i === idx ? 'bg-blue-50 dark:bg-blue-950/50' : '')}>
                <span className="grid h-7 w-7 place-items-center rounded-md bg-slate-100 text-slate-500 dark:bg-slate-800">
                  {it.icon === 'account' ? <Building2 className="h-3.5 w-3.5" /> : it.icon === 'evidence' ? <FileSearch className="h-3.5 w-3.5" /> : <CornerDownLeft className="h-3.5 w-3.5" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium text-ink dark:text-slate-100">{it.label}</span>
                  {it.sub && <span className="block truncate text-[11.5px] text-slate-500">{it.sub}</span>}
                </span>
                {it.badge && <Badge tone={it.badge === 'prospect' ? 'teal' : 'cobalt'}>{it.badge}</Badge>}
              </button>
            </li>
          ))}
        </ul>
        <div className="border-t border-hairline px-4 py-2 text-[11px] text-slate-400 dark:border-slate-800">↑↓ to move, ↵ to open. Alt+1 to 9 jumps between screens.</div>
      </div>
    </div>
  )
}
