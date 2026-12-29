import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Search, X } from 'lucide-react'
import { useRouter } from '../lib/router'
import { api } from '../lib/api'
import type { Answer } from '../lib/sales'
import { cx } from './ui'

/** One box for everything: a name with mistakes in it, a GSTIN, a phone, an e-mail or a PIN code. */
export function Find({ big, onDone }: { big?: boolean; onDone?: () => void }) {
  const { navigate } = useRouter()
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<Answer | null>(null)
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (q.trim().length < 2) { setHits(null); return }
    let live = true
    const t = setTimeout(() => { api<Answer>(`/api/ask?q=${encodeURIComponent(q.trim())}`).then((r) => { if (live) { setHits(r); setOpen(true) } }).catch(() => undefined) }, 220)
    return () => { live = false; clearTimeout(t) }
  }, [q])
  useEffect(() => {
    const f = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', f)
    return () => document.removeEventListener('mousedown', f)
  }, [])
  const go = (to: string) => { setOpen(false); setQ(''); onDone?.(); navigate(to) }
  const list = [...(hits?.matches ?? []), ...(hits?.also ?? [])].slice(0, 7)
  const submit = (e: FormEvent) => { e.preventDefault(); if (list[0]) go(`/companies/${list[0].account_id}`); else if (q.trim()) go(`/territory?q=${encodeURIComponent(q.trim())}`) }
  return (
    <div ref={box} className="relative w-full">
      <form onSubmit={submit} role="search" className={cx('flex items-center gap-2 rounded-md border border-slate-300 bg-white px-3 focus-within:border-cobalt focus-within:ring-2 focus-within:ring-cobalt/15', big ? 'h-12' : 'h-10')}>
        <Search className="h-4.5 w-4.5 shrink-0 text-slate-400" aria-hidden />
        <input value={q} onChange={(e) => setQ(e.target.value)} onFocus={() => hits && setOpen(true)} onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }} autoFocus={big} aria-label="Find a company" placeholder="Company, GSTIN, phone, e-mail or PIN" autoComplete="off" className="min-w-0 flex-1 bg-transparent text-[16px] outline-none placeholder:text-slate-400 sm:text-[14.5px]" />
        {q && <button type="button" onClick={() => setQ('')} aria-label="Clear" className="p-1 text-slate-400"><X className="h-4 w-4" /></button>}
      </form>
      {open && hits && q.trim().length > 1 && (
        <div className="absolute inset-x-0 top-full z-50 mt-1.5 max-h-[60vh] overflow-y-auto rounded-lg border border-hairline bg-white shadow-xl">
          {list.length === 0
            ? <div className="px-4 py-3 text-[14px]"><p>{hits.headline}</p><button className="link mt-1 min-h-9" onClick={() => go(`/territory?q=${encodeURIComponent(q)}`)}>Search it as a territory question</button></div>
            : <ul>{list.map((m) => (
              <li key={m.account_id}><button onClick={() => go(`/companies/${m.account_id}`)} className="block w-full border-b border-slate-100 px-4 py-2.5 text-left hover:bg-slate-50">
                <span className="block text-[14.5px] font-medium">{m.name}</span>
                <span className="block truncate text-[13px] text-slate-500">{[m.city, m.vertical !== 'Unclassified' && m.vertical, m.why[0]].filter(Boolean).join(', ')}</span>
              </button></li>))}</ul>}
        </div>
      )}
    </div>
  )
}
