import { useState, type ReactNode } from 'react'
import { ChevronDown, FileSearch } from 'lucide-react'
import { useUi } from '../lib/ui-store'
import type { Part, Reason } from '../lib/site'
import { cx } from './ui'

export function Page({ title, lead, action, children }: { title: string; lead?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <div>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-80">
          <h1 className="text-[26px] font-semibold leading-tight tracking-[-0.01em] sm:text-[30px]">{title}</h1>
          {lead && <p className="mt-1.5 max-w-[68ch] text-[15px] text-slate-600">{lead}</p>}
        </div>
        {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
      </div>
      {children}
    </div>
  )
}

/** The method behind a screen, closed until someone asks. */
export function How({ title = 'How this is worked out', children, open: start = false }: { title?: string; children: ReactNode; open?: boolean }) {
  const [open, setOpen] = useState(start)
  return (
    <section className="card">
      <button aria-expanded={open} onClick={() => setOpen(!open)} className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left text-[15px] font-semibold sm:px-5">
        {title}<ChevronDown className={cx('h-4.5 w-4.5 shrink-0 text-slate-500 transition-transform', open && 'rotate-180')} />
      </button>
      {open && <div className="border-t border-hairline px-4 py-4 text-[14.5px] leading-relaxed text-slate-700 sm:px-5">{children}</div>}
    </section>
  )
}

export function Proof({ ids: given, label = 'Evidence' }: { ids: string[]; label?: string }) {
  const { openEvidence } = useUi()
  const [all, setAll] = useState(false)
  if (!given.length) return null
  const ids = [...new Set(given.map((e) => e.replace(/^SRC-0*(\d{4,})$/, 'EV-$1')))]
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5 align-middle">
      <FileSearch className="h-3.5 w-3.5 opacity-50" aria-hidden /><span className="sr-only">{label}</span>
      {ids.slice(0, all ? 20 : 3).map((e) => <button key={e} onClick={(x) => { x.stopPropagation(); openEvidence(e) }} title="Open the original record" className="ev num rounded border border-hairline bg-white px-1.5 py-0.5 text-[12.5px] font-medium text-cobalt hover:border-cobalt">{e}</button>)}
      {ids.length > 3 && !all && <button onClick={() => setAll(true)} className="text-[12.5px] text-slate-500 hover:underline">{ids.length - 3} more</button>}
    </span>
  )
}

export function Bar({ value, max, tone = 'accent', className }: { value: number; max: number; tone?: 'accent' | 'amber' | 'grey'; className?: string }) {
  return (
    <span className={cx('block h-2 overflow-hidden rounded-full bg-slate-100', className)}>
      <span className={cx('block h-full rounded-full', tone === 'accent' ? 'bg-cobalt' : tone === 'amber' ? 'bg-amber-500' : 'bg-slate-400')} style={{ width: `${Math.max(0, Math.min(100, (value / max) * 100))}%` }} />
    </span>
  )
}

export function Parts({ parts }: { parts: Part[] }) {
  return (
    <ul className="space-y-3">
      {parts.map((p) => (
        <li key={p.name}>
          <div className="flex items-baseline justify-between gap-3 text-[14px]"><span className="font-medium">{p.name}</span><span className="num text-slate-600">{Math.round(p.score)} of {p.max}</span></div>
          <Bar value={p.score} max={p.max} className="mt-1" />
          <p className="mt-1 text-[13.5px] text-slate-600">{p.text}</p>
        </li>
      ))}
    </ul>
  )
}

export function Reasons({ reasons }: { reasons: Reason[] }) {
  return (
    <ul className="space-y-3">
      {reasons.map((r) => (
        <li key={r.kind} className="text-[14.5px]">
          <p><span className="font-medium">{r.label}.</span> {r.text}</p>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1"><Proof ids={r.evidence} /><span className="text-[13px] text-slate-500">{r.how}</span></div>
        </li>
      ))}
    </ul>
  )
}

export function Sure({ value, word = 'sure' }: { value: number; word?: string }) {
  return <span className={cx('num inline-flex items-baseline gap-1 text-[13.5px]', value >= 70 ? 'text-cobalt' : 'text-slate-600')}><strong className="text-[17px] font-semibold">{value}%</strong>{word}</span>
}

export function Tag({ children, tone = 'plain' }: { children: ReactNode; tone?: 'plain' | 'accent' | 'amber' | 'red' }) {
  return <span className={cx('inline-flex items-center whitespace-nowrap rounded px-1.5 py-0.5 text-[12.5px] font-medium', { plain: 'bg-slate-100 text-slate-700', accent: 'bg-tint text-cobalt', amber: 'bg-amber-100 text-amber-900', red: 'bg-red-50 text-alert' }[tone])}>{children}</span>
}

export function Pills<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; count?: number }[]; label: string }) {
  return (
    <div role="group" aria-label={label} className="-mx-4 flex gap-1.5 overflow-x-auto px-4 pb-1 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0">
      {items.map((i) => (
        <button key={i.id} aria-pressed={value === i.id} onClick={() => onChange(i.id)} className={cx('min-h-9 shrink-0 rounded-md border px-3 text-[14px] font-medium transition-colors', value === i.id ? 'border-ink bg-ink text-white' : 'border-hairline bg-white text-slate-600 hover:border-slate-400')}>
          {i.label}{i.count !== undefined && <span className={cx('num ml-1.5', value === i.id ? 'text-white/70' : 'text-slate-400')}>{i.count}</span>}
        </button>
      ))}
    </div>
  )
}
