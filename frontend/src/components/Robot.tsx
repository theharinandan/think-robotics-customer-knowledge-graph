import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { Layers, PackagePlus } from 'lucide-react'
import { inr } from '../lib/format'
import { Link } from '../lib/router'
import { plural, type Machine, type MachinePart } from '../lib/site'
import { Proof } from './site'
import { cx } from './ui'

/* Every machine is a list of solid shapes in space, drawn from the bottom to the top. x runs right-down, y left-down, z up. */
type Shape = { box: [number, number, number, number, number, number] } | { cyl: [number, number, number, number, number] } | { disc: [number, number, number, number, number] }
interface Layer { job?: string; lift: number; shapes: Shape[] }
const box = (...box: [number, number, number, number, number, number]): Shape => ({ box })
const cyl = (...cyl: [number, number, number, number, number]): Shape => ({ cyl })
const disc = (...d: [number, number, number, number, number]): Shape => ({ disc: d })
const four = (n: number, f: (x: number, y: number) => Shape): Shape[] => [f(-n, 0), f(0, -n), f(n, 0), f(0, n)]

export const MODELS: Record<string, Layer[]> = {
  amr: [
    { job: 'wheels', lift: 0, shapes: [disc(22, -9, 13, 13, 8), disc(92, -9, 13, 13, 8)] },
    { job: 'drive', lift: 20, shapes: [box(10, 12, 5, 26, 46, 13), box(78, 12, 5, 26, 46, 13)] },
    { job: 'wheels', lift: 0, shapes: [disc(22, 70, 13, 13, 9), disc(92, 70, 13, 13, 9)] },
    { lift: 48, shapes: [box(0, 0, 18, 114, 70, 7)] },
    { job: 'battery', lift: 66, shapes: [box(8, 12, 25, 46, 46, 18)] },
    { job: 'computer', lift: 66, shapes: [box(64, 14, 25, 40, 42, 6), box(74, 24, 31, 20, 22, 8)] },
    { lift: 104, shapes: [box(0, 0, 46, 114, 70, 7)] },
    { job: 'lidar', lift: 128, shapes: [cyl(28, 35, 53, 15, 12), cyl(28, 35, 65, 12, 12)] },
    { job: 'camera', lift: 128, shapes: [box(88, 28, 53, 7, 14, 22), box(84, 12, 75, 14, 46, 13)] },
  ],
  drone: [
    { job: 'frame', lift: 0, shapes: [box(-78, -5, 0, 156, 10, 6), box(-5, -78, 0, 10, 156, 6), box(-25, -25, -1, 50, 50, 8)] },
    { job: 'esc', lift: 26, shapes: four(46, (x, y) => box(x - 9, y - 9, 7, 18, 18, 5)) },
    { job: 'flight', lift: 40, shapes: [box(-15, -15, 7, 30, 30, 8), box(-6, -6, 15, 12, 12, 3)] },
    { job: 'rotor', lift: 58, shapes: four(74, (x, y) => cyl(x, y, 6, 9, 14)) },
    { job: 'battery', lift: 76, shapes: [box(-24, -13, 19, 48, 26, 15)] },
    { job: 'props', lift: 96, shapes: four(74, (x, y) => cyl(x, y, 21, 33, 2)) },
  ],
  arm: [
    { lift: 0, shapes: [box(-42, -42, -9, 150, 110, 9)] },
    { job: 'computer', lift: 22, shapes: [box(-34, 26, 0, 42, 32, 9), box(-24, 34, 9, 22, 16, 5)] },
    { job: 'arm', lift: 52, shapes: [cyl(0, 0, 0, 21, 14), box(-10, -10, 14, 20, 20, 50), box(-13, -13, 62, 26, 26, 16), box(13, -8, 65, 54, 16, 11), box(63, -10, 58, 20, 20, 22), box(68, -5, 38, 10, 10, 20)] },
    { job: 'gripper', lift: 24, shapes: [box(61, -9, 28, 24, 18, 9), box(61, -5, 12, 6, 10, 16), box(79, -5, 12, 6, 10, 16)] },
    { lift: 0, shapes: [cyl(84, 48, 0, 8, 3), cyl(84, 48, 3, 2.5, 44)] },
    { job: 'camera', lift: 34, shapes: [box(66, 41, 47, 36, 14, 13), disc(76, 55, 53, 4.5, 4), disc(92, 55, 53, 4.5, 4)] },
  ],
  motion: [
    { lift: 0, shapes: [box(0, 0, 0, 120, 92, 8)] },
    { job: 'driver', lift: 30, shapes: [box(8, 62, 8, 18, 20, 6), box(34, 62, 8, 18, 20, 6), box(60, 62, 8, 18, 20, 6)] },
    { job: 'board', lift: 30, shapes: [box(86, 54, 8, 28, 32, 4), box(94, 62, 12, 12, 14, 4)] },
    { lift: 0, shapes: [box(4, 20, 8, 10, 14, 62), box(106, 20, 8, 10, 14, 62), box(4, 20, 70, 112, 14, 12)] },
    { job: 'stepper', lift: 46, shapes: [box(-18, 18, 66, 19, 19, 19), box(50, 34, 62, 21, 19, 25), box(120, 18, 66, 19, 19, 19)] },
  ],
  learn: [
    { lift: 0, shapes: [disc(18, -8, 12, 12, 6), disc(76, -8, 12, 12, 6)] },
    { job: 'servo', lift: 22, shapes: [box(10, 6, 4, 17, 42, 13), box(68, 6, 4, 17, 42, 13)] },
    { lift: 0, shapes: [disc(18, 56, 12, 12, 7), disc(76, 56, 12, 12, 7)] },
    { lift: 46, shapes: [box(0, 0, 18, 96, 56, 6)] },
    { job: 'board', lift: 74, shapes: [box(12, 10, 24, 44, 36, 5), box(20, 18, 29, 14, 18, 4), box(42, 14, 29, 9, 9, 6)] },
    { job: 'sensors', lift: 74, shapes: [box(76, 6, 24, 9, 44, 22), cyl(80, 17, 46, 7, 7), cyl(80, 39, 46, 7, 7)] },
  ],
  vision: [
    { lift: 0, shapes: [box(0, 0, 0, 96, 70, 7)] },
    { job: 'computer', lift: 22, shapes: [box(12, 12, 7, 56, 46, 12), box(20, 18, 19, 7, 34, 7), box(34, 18, 19, 7, 34, 7), box(48, 18, 19, 7, 34, 7)] },
    { lift: 0, shapes: [cyl(84, 14, 7, 4, 58)] },
    { job: 'camera', lift: 50, shapes: [box(38, 6, 65, 52, 34, 26), disc(62, 40, 78, 11, 13)] },
  ],
}
const iso = (x: number, y: number, z: number): [number, number] => [(x - y) * 0.866, (x + y) * 0.5 - z]
const path = (p: [number, number][]) => `M${p.map((q) => q.map((n) => n.toFixed(1)).join(' ')).join('L')}Z`
const circle = (f: (c: number, s: number) => [number, number]) => Array.from({ length: 28 }, (_, i) => f(Math.cos((i / 28) * 2 * Math.PI), Math.sin((i / 28) * 2 * Math.PI)))

/** The visible faces of a shape: [outline, shade]. */
function faces(s: Shape): [[number, number][], 'top' | 'left' | 'right'][] {
  if ('box' in s) {
    const [x, y, z, w, d, h] = s.box
    return [[[iso(x, y + d, z), iso(x + w, y + d, z), iso(x + w, y + d, z + h), iso(x, y + d, z + h)], 'left'], [[iso(x + w, y, z), iso(x + w, y + d, z), iso(x + w, y + d, z + h), iso(x + w, y, z + h)], 'right'],
      [[iso(x, y, z + h), iso(x + w, y, z + h), iso(x + w, y + d, z + h), iso(x, y + d, z + h)], 'top']]
  }
  if ('cyl' in s) {
    const [x, y, z, r, h] = s.cyl
    const [cx0, cy0] = iso(x, y, z), rx = r * 1.225, ry = r * 0.707
    const low = Array.from({ length: 15 }, (_, i): [number, number] => { const a = (i / 14) * Math.PI; return [cx0 + rx * Math.cos(a), cy0 + ry * Math.sin(a)] })
    return [[[[cx0 + rx, cy0 - h], ...low, [cx0 - rx, cy0 - h]], 'left'], [circle((c, q) => [cx0 + rx * c, cy0 - h + ry * q]), 'top']]
  }
  const [x, y, z, r, t] = s.disc
  const at = (yy: number) => circle((c, q) => iso(x + r * c, yy, z + r * q))
  return [...Array.from({ length: 5 }, (_, i): [[number, number][], 'right'] => [at(y + (t * i) / 5), 'right']), [at(y + t), 'top'], [circle((c, q) => iso(x + r * 0.4 * c, y + t, z + r * 0.4 * q)), 'left']]
}

type State = MachinePart['state'] | 'body'
const PAINT: Record<State, { top: string; left: string; right: string; line: string }> = {
  bought: { top: '#2AA08F', left: '#1A7567', right: '#125549', line: '#7BE3CF' },
  asked: { top: '#2F7FA6', left: '#235F7D', right: '#1A475E', line: '#9AD6F5' },
  missing: { top: '#4A3512', left: '#33260F', right: '#281D0B', line: '#FFB13D' },
  unsold: { top: '#28322F', left: '#1E2725', right: '#171E1C', line: '#8FA39D' },
  body: { top: '#1F4139', left: '#16302B', right: '#0F2420', line: '#4C7A70' },
}

export function RobotDrawing({ machine, parts, open = true, pick, onPick, label, className }: { machine: string; parts?: MachinePart[]; open?: boolean; pick?: string | null; onPick?: (job: string) => void; label: string; className?: string }) {
  const model = MODELS[machine]
  const drawn = useMemo(() => model.map((l) => {
    const f = l.shapes.flatMap(faces)
    const pts = f.flatMap(([p]) => p)
    const each = l.shapes.map((q) => faces(q).flatMap(([p]) => p))
    const tip = each.reduce((a, b) => (Math.min(...b.map((p) => p[1])) < Math.min(...a.map((p) => p[1])) ? b : a))
    return { ...l, bx: (Math.min(...tip.map((p) => p[0])) + Math.max(...tip.map((p) => p[0]))) / 2, faces: f.map(([p, s]) => ({ d: path(p), s })), x0: Math.min(...pts.map((p) => p[0])), x1: Math.max(...pts.map((p) => p[0])), y0: Math.min(...pts.map((p) => p[1])), y1: Math.max(...pts.map((p) => p[1])) }
  }), [model])
  const x0 = Math.min(...drawn.map((l) => l.x0)) - 16, x1 = Math.max(...drawn.map((l) => l.x1)) + 16
  const y0 = Math.min(...drawn.map((l) => l.y0 - (parts ? l.lift : 0))) - 16, y1 = Math.max(...drawn.map((l) => l.y1)) + 12
  const state = (job?: string): State => (job ? parts?.find((p) => p.job === job)?.state ?? (parts ? 'missing' : 'bought') : 'body')
  const num = (job: string) => (parts?.findIndex((p) => p.job === job) ?? -1) + 1
  const last = (i: number) => !drawn.slice(i + 1).some((l) => l.job === drawn[i].job)
  return (
    <svg viewBox={`${x0} ${y0} ${x1 - x0} ${y1 - y0}`} className={cx('block w-full', className)} role={onPick ? 'group' : 'img'} aria-label={label}>
      {drawn.map((l, i) => {
        const s = state(l.job), c = PAINT[s], on = pick === l.job && !!l.job
        const dash = s === 'missing' || s === 'unsold'
        return (
          <g key={i} className="layer" style={{ transform: `translateY(${open && parts ? -l.lift : 0}px)`, cursor: l.job && onPick ? 'pointer' : undefined, opacity: pick && l.job && !on ? 0.55 : 1 }} onClick={l.job && onPick ? () => onPick(l.job!) : undefined}>
            {l.faces.map((f, k) => <path key={k} d={f.d} fill={c[f.s]} fillOpacity={dash ? 0.82 : 1} stroke={c.line} strokeWidth={on ? 1.7 : 0.9} strokeLinejoin="round" strokeDasharray={dash ? '3.5 2.5' : undefined} />)}
          </g>
        )
      })}
      {parts && drawn.map((l, i) => l.job && last(i) && <g key={`n${i}`} className="layer" style={{ transform: `translateY(${open ? -l.lift : 0}px)`, pointerEvents: 'none' }}><circle cx={l.bx} cy={l.y0 + 1} r={7.5} fill={PAINT[state(l.job)].line} stroke="#0B1715" /><text x={l.bx} y={l.y0 + 4.2} textAnchor="middle" fontSize={9.5} fontWeight={700} fill="#0B1715">{num(l.job)}</text></g>)}
    </svg>
  )
}

const WORD: Record<MachinePart['state'], string> = { bought: 'Bought from you', asked: 'Asked you for it', missing: 'Never bought from you', unsold: 'Not in your price list' }
export const DOT: Record<MachinePart['state'], string> = { bought: 'bg-glow text-night', asked: 'bg-[#9AD6F5] text-night', missing: 'bg-flare text-night', unsold: 'bg-[#8FA39D] text-night' }

/** The machine a customer is building, pulled apart: what they have from us, and what is missing. */
export function RobotStage({ r, withCompany, action }: { r: Machine; withCompany?: boolean; action?: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [pick, setPick] = useState<string | null>(null)
  useEffect(() => { setOpen(false); setPick(null); const t = setTimeout(() => setOpen(true), 700); return () => clearTimeout(t) }, [r.account_id])
  if (!r.machine) return null
  const gap = r.parts.filter((p) => p.state === 'missing')
  return (
    <section className="stage p-4 sm:p-6" aria-label={`What ${r.account} is building`}>
      <div className="grid gap-x-8 gap-y-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
        <div className="lg:order-2">
          {withCompany && <Link to={`/companies/${r.account_id}`} className="text-[15px] font-medium text-glow hover:underline">{r.account}</Link>}
          <h2 className="text-[25px] font-semibold leading-tight tracking-[-0.01em] sm:text-[30px]">{r.level} building {r.a}</h2>
          <p className="mt-2 text-[15px] text-mist">{r.why}{r.industry && ` Their industry is ${r.industry}.`}</p>
          <dl className="mt-4 flex flex-wrap gap-x-7 gap-y-3">
            {([['Parts from you', `${r.have} of ${r.total}`], ['Stage', r.stage], ['Enough parts for', `about ${r.units}`], ...(r.value ? [['Missing parts', inr(r.value)]] : [])] as [string, string][]).map(([k, v]) => <div key={k}><dt className="text-[13.5px] text-mist">{k}</dt><dd className={cx('num text-[20px] font-semibold', k === 'Missing parts' && 'text-flare')}>{v}</dd></div>)}
          </dl>
          <ol className="mt-4 divide-y divide-seam border-y border-seam">
            {r.parts.map((p, i) => (
              <li key={p.job}>
                <button aria-expanded={pick === p.job} onClick={() => setPick(pick === p.job ? null : p.job)} className="flex w-full items-start gap-3 py-2.5 text-left">
                  <span className={cx('num mt-0.5 grid h-5.5 w-5.5 shrink-0 place-items-center rounded-full text-[12.5px] font-bold', DOT[p.state])}>{i + 1}</span>
                  <span className="min-w-0 flex-1"><span className="flex items-baseline justify-between gap-3"><span className="text-[15.5px] font-medium">{p.label}</span><span className={cx('shrink-0 text-[13.5px]', p.state === 'missing' ? 'text-flare' : 'text-mist')}>{WORD[p.state]}</span></span>
                    {pick === p.job && p.products[0] && <span className="block text-[14px] text-mist">{p.state === 'missing' ? `${p.qty} × ${p.products[0]}, ${inr(p.value)}` : `${p.products.join(', ')}, ${plural(p.qty, 'piece')}`}</span>}
                  </span>
                </button>
                {pick === p.job && <div className="pb-3 pl-8.5 text-[14px] text-mist">
                  {p.evidence.length > 0 ? <Proof ids={p.evidence} /> : p.state === 'unsold' ? 'A machine like this needs it, but you do not sell it.' : p.of ? `${p.peers} of ${p.of} other customers building this buy it from you, so this one may be buying it elsewhere.` : 'They may be buying it elsewhere.'}
                </div>}
              </li>))}
          </ol>
          {r.extra.length > 0 && <p className="mt-3 text-[14px] text-mist">Also bought: {r.extra.map((e) => e.label.toLowerCase()).join(', ')}.</p>}
        </div>
        <div className="flex min-w-0 flex-col">
          <RobotDrawing machine={r.machine} parts={r.parts} open={open} pick={pick} onPick={(j) => setPick(pick === j ? null : j)} label={`${r.name} in parts. ${r.parts.map((p) => `${p.label}: ${WORD[p.state]}`).join('. ')}`} className="mx-auto max-h-[420px] flex-1 lg:max-h-[520px]" />
          <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
            <button className="btn" onClick={() => setOpen(!open)}><Layers className="h-4 w-4" />{open ? 'Put it together' : 'Take it apart'}</button>
            {gap.length > 0 && action}
          </div>
        </div>
      </div>
    </section>
  )
}

export const QuoteIcon = PackagePlus
