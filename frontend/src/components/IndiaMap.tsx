import { useMemo, useState } from 'react'
import { useApi } from '../lib/api'
import { inr } from '../lib/format'
import { plural } from '../lib/site'
import { cx } from './ui'

interface City { city: string; lat: number; lon: number; customers: number; leads: number; sales: number; accounts: number[] }
interface MapData { dots: [number, number][]; cities: City[]; unplaced: number }
const K = 13, X0 = 67.6, Y0 = 37.6
const at = (lat: number, lon: number) => [(lon - X0) * 0.93 * K, (Y0 - lat) * K] as const

/** India drawn with its own PIN codes. Each circle is a city: the larger, the more sales. */
export function IndiaMap({ shown, filtered, onCity }: { shown: Set<number> | null; filtered: boolean; onCity: (c: string) => void }) {
  const { data: d } = useApi<MapData>('/api/map')
  const [hot, setHot] = useState<string | null>(null)
  const dots = useMemo(() => (d?.dots ?? []).map(([a, b]) => { const [x, y] = at(a, b); return `M${x.toFixed(1)} ${y.toFixed(1)}h0` }).join(''), [d])
  if (!d) return <div className="stage h-[420px]" />
  const top = Math.max(...d.cities.map((c) => c.sales), 1)
  const lit = (c: City) => !filtered || !shown || c.accounts.some((a) => shown.has(a))
  const list = d.cities.filter((c) => c.customers && lit(c))
  // a label goes right of its circle, else left, below or above, and never over another circle or label
  const names: { city: string; x: number; y: number; w: number }[] = []
  const round = d.cities.map((c) => { const [x, y] = at(c.lat, c.lon); return { city: c.city, x, y, r: 4 + 15 * Math.sqrt(c.sales / top) } })
  for (const c of [...list].sort((a, b) => b.sales - a.sales).slice(0, 14)) {
    const me = round.find((o) => o.city === c.city)!, w = c.city.length * 7
    const spot = [[me.x + me.r + 4, me.y], [me.x - me.r - 4 - w, me.y], [me.x - w / 2, me.y + me.r + 10], [me.x - w / 2, me.y - me.r - 9]].find(([x, y]) => x > -4 && x + w < 368
      && names.every((n) => Math.abs(n.y - y) > 14 || x > n.x + n.w + 3 || x + w < n.x - 3)
      && round.every((o) => o.city === c.city || Math.hypot(Math.max(x - o.x, 0, o.x - x - w), Math.max(y - 5 - o.y, 0, o.y - y - 5)) > o.r))
    if (spot) names.push({ city: c.city, x: spot[0], y: spot[1], w })
  }
  const h = d.cities.find((c) => c.city === hot)
  return (
    <section className="stage grid gap-x-6 p-4 sm:p-6 md:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)] md:items-center">
      <svg viewBox="-4 0 372 408" className="mx-auto block max-h-[520px] w-full" role="group" aria-label="Map of India with your customers">
        <path d={dots} stroke="#2F574E" strokeWidth={3.1} strokeLinecap="round" />
        {d.cities.map((c, i) => {
          const [x, y] = at(c.lat, c.lon), r = 4 + 15 * Math.sqrt(c.sales / top), on = lit(c)
          return <g key={c.city} role="button" tabIndex={0} aria-label={`${c.city}: ${plural(c.customers, 'customer')}, ${inr(c.sales)}`} className="pop cursor-pointer outline-none [&:focus-visible>circle]:stroke-white" style={{ transformBox: 'fill-box', transformOrigin: 'center', animationDelay: `${i * 40}ms` }} onMouseEnter={() => setHot(c.city)} onMouseLeave={() => setHot(null)} onFocus={() => setHot(c.city)} onBlur={() => setHot(null)} onClick={() => onCity(c.city)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onCity(c.city) } }}>
            <circle cx={x} cy={y} r={Math.max(r, 11)} fill="transparent" /><circle cx={x} cy={y} r={r} fill={c.customers ? '#2AA08F' : '#FFC266'} fillOpacity={on ? 0.72 : 0.12} stroke={c.customers ? '#7BE3CF' : '#FFC266'} strokeOpacity={on ? 1 : 0.25} strokeWidth={hot === c.city ? 2.6 : 1.2} />{on && <circle cx={x} cy={y} r={1.8} fill="#fff" />}</g>
        })}
        {names.map((n) => <text key={n.city} x={n.x} y={n.y + 4} fontSize={12.5} fontWeight={600} fill="#E8F3F0" stroke="#0B1715" strokeWidth={3} paintOrder="stroke" pointerEvents="none">{n.city}</text>)}
      </svg>
      <div>
        <h2 className="text-[21px] font-semibold leading-snug">{h ? h.city : filtered ? `${plural(list.length, 'city', 'cities')} in this answer` : `Customers in ${plural(list.length, 'city', 'cities')}`}</h2>
        <p className="mt-0.5 min-h-6 text-[14.5px] text-mist">{h ? `${plural(h.customers, 'customer')}, ${inr(h.sales)} in sales${h.leads ? `, ${plural(h.leads, 'lead')}` : ''}` : 'A larger circle means more sales. Choose a city to see its customers. The small dots are areas with a PIN code.'}</p>
        <ul className="mt-3 grid grid-cols-2 gap-x-6 md:grid-cols-1">{list.slice(0, 8).map((c) => <li key={c.city}><button onClick={() => onCity(c.city)} onMouseEnter={() => setHot(c.city)} onMouseLeave={() => setHot(null)} className={cx('block w-full py-1.5 text-left', hot === c.city && 'text-glow')}><span className="flex items-baseline justify-between gap-2 text-[14.5px]"><span className="truncate font-medium">{c.city}</span><span className="num shrink-0 text-mist">{inr(c.sales)}</span></span><span className="mt-1 block h-1 overflow-hidden rounded bg-seam"><span className="block h-full rounded bg-glow" style={{ width: `${(c.sales / top) * 100}%` }} /></span></button></li>)}</ul>
        {d.unplaced > 0 && !filtered && <p className="mt-3 text-[13.5px] text-mist">{plural(d.unplaced, 'company has', 'companies have')} no usable PIN code and {d.unplaced === 1 ? 'is' : 'are'} not on the map.</p>}
      </div>
    </section>
  )
}
