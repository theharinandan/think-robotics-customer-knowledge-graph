import { useEffect, useState } from 'react'
import { Building2, ChevronRight, Cpu, FileStack, Globe, LifeBuoy, MapPin, MessageSquareText, Newspaper, ReceiptText, Sparkles, User } from 'lucide-react'
import { useApi } from '../lib/api'
import { inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { ErrorBox, Loading, cx } from './ui'

interface Other { account_id: number; name: string }
interface Item { label: string; sub: string; email?: string | null; evidence?: string | null; others?: Other[]; account_id?: number; alert?: boolean }
interface Branch { key: string; label: string; link: string; total: number; items: Item[] }
interface MapData { account_id: number; name: string; kind: string; vertical: string; city: string; revenue: number; health: number; records: number; systems: number; branches: Branch[] }

const ICON: Record<string, typeof User> = {
  records: FileStack, orders: ReceiptText, products: Cpu, needs: Sparkles, people: User, problems: LifeBuoy, enquiries: MessageSquareText, places: MapPin, news: Newspaper, visits: Globe, similar: Building2,
}
/** Names that fit under a small circle. The list beside the picture uses the full ones. */
const SHORT: Record<string, string> = { records: 'Records', visits: 'Visits', similar: 'Similar' }
const W = 390, H = 404, CX = W / 2, CY = 194, RX = 138, RY = 138

/** The customer's name over at most three lines inside the centre circle. */
function lines(name: string): string[] {
  const words = name.replace(/\s+(Pvt\.?|Private|Ltd\.?|Limited|LLP).*$/i, '').split(' ')
  const out: string[] = []
  for (const w of words) {
    if (out.length && (out[out.length - 1] + ' ' + w).length <= 12) out[out.length - 1] += ` ${w}`
    else out.push(w)
  }
  return out.slice(0, 3).map((l, i) => (i === 2 && out.length > 3) || l.length > 13 ? `${l.slice(0, 11)}…` : l)
}

export function CustomerMap({ id }: { id: number }) {
  const { data, error } = useApi<MapData>(`/api/graph/customer/${id}`)
  const { navigate } = useRouter()
  const { openEvidence } = useUi()
  const [pick, setPick] = useState('products')
  const [open, setOpen] = useState<number | null>(null)
  useEffect(() => { setOpen(null) }, [id, pick])
  if (error) return <ErrorBox error={error} />
  if (!data || data.account_id !== id) return <Loading label="Drawing the graph" />
  const on = data.branches.find((b) => b.key === pick) ?? data.branches[0]
  const spots = data.branches.map((b, i) => {
    const a = -Math.PI / 2 + (2 * Math.PI * i) / data.branches.length
    return { b, a, x: CX + RX * Math.cos(a), y: CY + RY * Math.sin(a) }
  })
  const name = lines(data.name)
  return (
    <div>
      <p className="text-[14px] text-slate-600 dark:text-slate-400">
        {[data.vertical, data.city].filter(Boolean).join(' · ')} · <span className="num">{inr(data.revenue)}</span> ordered. Joined from {data.records} record{data.records === 1 ? '' : 's'} in {data.systems} system{data.systems === 1 ? '' : 's'}. <Link to={`/merge/${id}`} className="font-medium text-cobalt hover:underline">See how they merged</Link>
      </p>
      <div className="mt-3 grid gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] lg:items-start">
        <div className="stage p-2 lg:sticky lg:top-20">
          <svg viewBox={`0 0 ${W} ${H}`} className="mx-auto block w-full max-w-[560px]" role="group" aria-label={`Graph of ${data.name}`}>
            <defs><radialGradient id="core"><stop offset="0" stopColor="#2AA08F" /><stop offset="1" stopColor="#125549" /></radialGradient></defs>
            {spots.map(({ b, x, y }) => <g key={b.key}><line x1={CX} y1={CY} x2={x} y2={y} stroke={b.key === on.key ? '#7BE3CF' : '#2C4A43'} strokeWidth={b.key === on.key ? 2 : 1.2} /><line x1={CX} y1={CY} x2={x} y2={y} className="flow" stroke={b.key === on.key ? '#E8F3F0' : '#5E9488'} strokeWidth={b.key === on.key ? 2.4 : 1.4} strokeLinecap="round" /></g>)}
            {spots.map(({ b, x, y, a }) => Array.from({ length: Math.min(9, b.total) }, (_, i, ) => { const t = a + (i - (Math.min(9, b.total) - 1) / 2) * 0.3; const sel = b.key === on.key; return <circle key={b.key + i} cx={x + Math.cos(t) * 33} cy={y + Math.sin(t) * 33} r={sel ? 2.6 : 1.8} fill={b.items[i]?.alert ? '#FF9C8A' : sel ? '#7BE3CF' : '#4C7A70'} className={sel ? 'pop' : undefined} style={{ transformBox: 'fill-box', transformOrigin: 'center', animationDelay: `${i * 50}ms` }} /> }))}
            <circle cx={CX} cy={CY} r={47} fill="none" stroke="#7BE3CF" className="beat" style={{ transformBox: 'fill-box', transformOrigin: 'center', animationDuration: '3.2s' }} opacity={0.4} />
            <circle cx={CX} cy={CY} r={47} fill="url(#core)" stroke="#7BE3CF" strokeWidth={1.4} />
            {name.map((l, i) => <text key={l + i} x={CX} y={CY + 4 + (i - (name.length - 1) / 2) * 14} textAnchor="middle" fill="#fff" fontSize={11.5} fontWeight={600}>{l}</text>)}
            {spots.map(({ b, x, y }) => {
              const Icon = ICON[b.key] ?? Building2
              const sel = b.key === on.key
              const alert = b.items.some((i) => i.alert)
              return (
                <g key={b.key} role="button" tabIndex={0} aria-pressed={sel} aria-label={`${b.label}, ${b.total}${alert ? ', some open' : ''}`} className="cursor-pointer outline-none [&:focus-visible>circle:nth-child(2)]:stroke-[3]"
                  onClick={() => setPick(b.key)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setPick(b.key) } }}>
                  <circle cx={x} cy={y + 6} r={36} fill="transparent" />
                  <circle cx={x} cy={y} r={sel ? 24 : 21} className={cx('transition-all', sel ? 'fill-glow stroke-glow' : 'fill-plate stroke-[#4C7A70]')} strokeWidth={1.5} />
                  <Icon x={x - 9} y={y - 9} width={18} height={18} className={sel ? 'text-night' : 'text-mist'} />
                  <circle cx={x + 17} cy={y - 15} r={9} className={alert ? 'fill-[#D9493A]' : 'fill-[#35564E]'} />
                  <text x={x + 17} y={y - 11.5} textAnchor="middle" fill="#fff" fontSize={10} fontWeight={700}>{b.total}</text>
                  <text x={x} y={y + (Math.sin(Math.atan2(y - CY, x - CX)) > 0.3 ? 49 : 38)} textAnchor="middle" fontSize={11} fontWeight={sel ? 700 : 500} fill={sel ? "#7BE3CF" : "#E8F3F0"} stroke="#0B1715" strokeWidth={3} paintOrder="stroke">{SHORT[b.key] ?? b.label}</text>
                </g>
              )
            })}
          </svg>
        </div>
        <section className="card overflow-hidden" aria-live="polite">
          <h2 className="border-b border-hairline px-4 py-3 text-[15px] dark:border-slate-800"><span className="text-slate-500">{lines(data.name).join(' ').replace('…', '')} {on.link}</span> <strong className="font-semibold">{on.total} {on.label.toLowerCase()}</strong></h2>
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {on.items.map((it, i) => (
              <li key={i} className="px-4 py-3">
                <div className="flex items-start gap-3">
                  <div className="min-w-0 flex-1">
                    {it.account_id
                      ? <button className="text-left text-[14.5px] font-medium text-cobalt hover:underline dark:text-blue-300" onClick={() => navigate(`/companies/${it.account_id}`)}>{it.label}</button>
                      : <div className="text-[14.5px] font-medium">{it.label}</div>}
                    <div className={cx('break-words text-[13px]', it.alert ? 'text-alert dark:text-red-400' : 'text-slate-500')}>{[it.sub, it.email].filter(Boolean).join(' · ')}</div>
                  </div>
                  {it.evidence && <button className="btn shrink-0 py-1.5" onClick={() => openEvidence(it.evidence!)}>Evidence</button>}
                </div>
                {!!it.others?.length && (
                  <div className="mt-1.5">
                    <button aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)} className="inline-flex items-center gap-1 py-1 text-[13px] font-medium text-cobalt dark:text-blue-300"><ChevronRight className={cx('h-3.5 w-3.5 transition', open === i && 'rotate-90')} />{it.others.length} other customer{it.others.length === 1 ? '' : 's'} {on.key === 'places' ? 'at this PIN' : 'bought this'}</button>
                    {open === i && <div className="mt-1 flex flex-wrap gap-1.5">{it.others.slice(0, 12).map((o) => <button key={o.account_id} className="btn whitespace-normal py-1.5 text-left" onClick={() => { navigate(`/companies/${o.account_id}`) }}>{o.name}</button>)}</div>}
                  </div>
                )}
              </li>
            ))}
          </ul>
          {on.total > on.items.length && <p className="border-t border-hairline px-4 py-2.5 text-[13px] text-slate-500 dark:border-slate-800">Showing {on.items.length} of {on.total}.</p>}
        </section>
      </div>
    </div>
  )
}
