import { useEffect, useRef, useState, type ReactNode } from 'react'
import { fmtDate } from '../lib/format'
import type { Rhythm } from '../lib/site'
import { cx } from './ui'

export const still = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** A number that counts up once, so the eye sees it being worked out. */
export function Count({ to, format = (n) => Math.round(n).toLocaleString('en-IN'), ms = 1100, from = 0 }: { to: number; format?: (n: number) => string; ms?: number; from?: number }) {
  const [v, setV] = useState(still() ? to : from)
  useEffect(() => {
    if (still()) { setV(to); return }
    let id = 0
    const t0 = performance.now()
    const step = (t: number) => { const p = Math.min(1, (t - t0) / ms); setV(from + (to - from) * (1 - (1 - p) ** 3)); if (p < 1) id = requestAnimationFrame(step) }
    id = requestAnimationFrame(step)
    const end = setTimeout(() => setV(to), ms + 200) // a hidden tab draws no frames
    return () => { cancelAnimationFrame(id); clearTimeout(end) }
  }, [to, ms, from])
  return <span className="num">{format(v)}</span>
}

/** A score as a ring. ``line`` marks the score that is needed. */
export function Ring({ value, max = 100, size = 56, text, line, dark, tone, label }: { value: number; max?: number; size?: number; text?: ReactNode; line?: number; dark?: boolean; tone?: string; label: string }) {
  const p = Math.max(0, Math.min(1, value / max))
  const col = tone ?? (dark ? '#7BE3CF' : p >= 0.6 ? '#0B6157' : p >= 0.4 ? '#C77A0A' : '#6F807B')
  const a = line === undefined ? 0 : (line / max) * 2 * Math.PI - Math.PI / 2
  return (
    <span className="relative inline-grid shrink-0 place-items-center" style={{ width: size, height: size }} role="img" aria-label={label}>
      <svg viewBox="0 0 40 40" className="absolute inset-0" aria-hidden>
        <circle cx="20" cy="20" r="17" fill="none" stroke={dark ? '#23413A' : '#E3E9E6'} strokeWidth="4" />
        <circle key={value} cx="20" cy="20" r="17" fill="none" stroke={col} strokeWidth="4" strokeLinecap="round" pathLength={100} strokeDasharray="100 100" strokeDashoffset={100 - p * 100} transform="rotate(-90 20 20)" className="ring-fill" />
        {line !== undefined && <line x1={20 + 13 * Math.cos(a)} y1={20 + 13 * Math.sin(a)} x2={20 + 20 * Math.cos(a)} y2={20 + 20 * Math.sin(a)} stroke={dark ? '#FFC266' : '#12211F'} strokeWidth="1.6" />}
      </svg>
      <span className="num relative font-semibold leading-none" style={{ fontSize: size * 0.27 }}>{text ?? Math.round(value)}</span>
    </span>
  )
}

/** The order rhythm of a customer: a dot for each order, then the silence. */
export function Heartbeat({ r, today, dark = true }: { r: Rhythm; today: string; dark?: boolean }) {
  const t = (d: string) => new Date(`${d}T00:00:00`).getTime()
  const from = t(r.days[0]), to = Math.max(t(today), t(r.expected))
  const x = (d: string) => 2 + ((t(d) - from) / Math.max(1, to - from)) * 96
  const late = !!r.level
  const red = '#FF8F7D'
  const good = dark ? '#7BE3CF' : '#0B6157'
  return (
    <div role="img" aria-label={`Orders about every ${r.usual} days. Last order ${fmtDate(r.last)}, ${r.since} days ago. The next was expected on ${fmtDate(r.expected)}.`}>
      <div className="relative h-12" aria-hidden>
        <span className="absolute top-1/2 h-0.5 -translate-y-1/2 rounded" style={{ left: `${x(r.days[0])}%`, width: `${x(r.last) - x(r.days[0])}%`, background: good }} />
        <span className="absolute top-1/2 -translate-y-1/2 border-t-2 border-dashed" style={{ left: `${x(r.last)}%`, width: `${x(today) - x(r.last)}%`, borderColor: late ? red : dark ? '#4C7A70' : '#A9BDB7' }} />
        {r.days.map((d, i) => <span key={d} className="pop absolute top-1/2 -ml-1.5 -mt-1.5 h-3 w-3 rounded-full" style={{ left: `${x(d)}%`, background: good, animationDelay: `${i * 90}ms` }} />)}
        <span className="absolute top-1/2 -ml-1.5 -mt-1.5 h-3 w-3 rounded-full border-2" style={{ left: `${x(r.expected)}%`, borderColor: dark ? '#FFC266' : '#A85B00', background: dark ? '#0B1715' : '#fff' }} />
        <span className="absolute top-1/2 -ml-0.5 h-7 w-0.5 -translate-y-1/2" style={{ left: `${x(today)}%`, background: late ? red : good }} />
        {late && <span className="beat absolute top-1/2 -ml-2 -mt-2 h-4 w-4 rounded-full" style={{ left: `${x(today)}%`, background: red }} />}
      </div>
      <div className={cx('flex flex-wrap gap-x-5 gap-y-1 text-[13.5px]', dark ? 'text-mist' : 'text-slate-600')} aria-hidden>
        <span><b className="mr-1.5 inline-block h-2 w-2 rounded-full" style={{ background: good }} />Last order {fmtDate(r.last)}</span><span><b className="mr-1.5 inline-block h-2 w-2 rounded-full border-2" style={{ borderColor: dark ? '#FFC266' : '#A85B00' }} />Expected {fmtDate(r.expected)}</span><span><b className="mr-1.5 inline-block h-3 w-0.5 align-middle" style={{ background: late ? red : good }} />Today {fmtDate(today)}</span>
      </div>
    </div>
  )
}

export interface Group { name: string; of: string; names: string[] }
export const SOURCE_DOT: Record<string, { c: string; t: string }> = { i: { c: '#7BE3CF', t: 'Invoices' }, c: { c: '#9AB8FF', t: 'Customer list' }, s: { c: '#FF9C8A', t: 'Support tickets' }, w: { c: '#FFC266', t: 'Website enquiries' }, p: { c: '#D8B4FE', t: 'Public information' } }

/** Every dot is one real record. They start apart, as they arrived, and fly together into the companies they belong to. */
export function Gather({ groups, run }: { groups: Group[]; run: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const el = ref.current
    const g = el?.getContext('2d')
    if (!el || !g) return
    const quiet = still()
    let id = 0, w = 0, h = 0
    const gold = Math.PI * (3 - Math.sqrt(5))
    let seed = 7
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647
    const noise = groups.flatMap((q) => [...q.of].map(() => [rnd(), rnd(), rnd()]))
    const size = () => { const r = el.getBoundingClientRect(), k = Math.min(2, window.devicePixelRatio || 1); w = r.width; h = r.height; el.width = w * k; el.height = h * k; g.setTransform(k, 0, 0, k, 0, 0) }
    const draw = (time: number) => {
      const s = Math.min(1, time / 1000)
      g.clearRect(0, 0, w, h)
      const n = groups.length, total = groups.reduce((x, q) => x + q.of.length, 0), gap = Math.min(5.4, 0.62 * Math.sqrt((w * h) / Math.max(1, total)) * 0.52)
      let i = 0
      groups.forEach((q, k) => {
        const a = k * gold, d = Math.sqrt((k + 0.5) / n)
        const hx = w / 2 + Math.cos(a) * d * (w / 2 - 18), hy = h / 2 + Math.sin(a) * d * (h / 2 - 18)
        const start = 0.7 + d * 1.1, p = Math.max(0, Math.min(1, (time / 1000 - start) / 1.3)), e = p < 0.5 ? 4 * p ** 3 : 1 - (-2 * p + 2) ** 3 / 2
        const m = q.of.length
        const pts = [...q.of].map((c, j) => {
          const [u, v, z] = noise[i++]
          const sx = u * w + Math.sin(time / 900 + z * 9) * 5, sy = v * h + Math.cos(time / 1100 + z * 7) * 5
          const b = j * gold + time / 6500, rr = gap * Math.sqrt(j)
          return [sx + (hx + Math.cos(b) * rr - sx) * e, sy + (hy + Math.sin(b) * rr - sy) * e, c] as const
        })
        if (e > 0.02 && m > 1) { g.strokeStyle = `rgba(123,227,207,${0.28 * e})`; g.lineWidth = 0.8; g.beginPath(); pts.forEach(([x, y]) => { g.moveTo(hx, hy); g.lineTo(x, y) }); g.stroke() }
        pts.forEach(([x, y, c]) => { g.globalAlpha = s * (0.5 + 0.5 * Math.max(e, 0.35)); g.fillStyle = SOURCE_DOT[c]?.c ?? '#fff'; g.beginPath(); g.arc(x, y, Math.max(1.3, gap * 0.42), 0, 7); g.fill() })
        g.globalAlpha = 1
      })
    }
    size()
    if (quiet) { draw(9000); return }
    const t0 = performance.now()
    const loop = (t: number) => { draw(t - t0); if (t - t0 < 30000) id = requestAnimationFrame(loop) }
    id = requestAnimationFrame(loop)
    const end = setTimeout(() => { if (document.hidden) draw(9000) }, 3500)
    const o = new ResizeObserver(() => { size(); draw(performance.now() - t0) })
    o.observe(el)
    return () => { cancelAnimationFrame(id); clearTimeout(end); o.disconnect() }
  }, [groups, run])
  return <canvas ref={ref} className="absolute inset-0 h-full w-full" aria-hidden />
}
