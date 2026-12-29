import { useMemo, useState } from 'react'
import { useApi } from '../lib/api'
import { inr } from '../lib/format'
import { Link } from '../lib/router'
import { plural, type Machine, type MachinesPage } from '../lib/site'
import { How, Page } from '../components/site'
import { KitQuote } from '../components/KitQuote'
import { DOT, RobotDrawing, RobotStage } from '../components/Robot'
import { Empty, ErrorBox, Loading, cx } from '../components/ui'

const Pips = ({ r }: { r: Machine }) => <span className="flex gap-1" role="img" aria-label={`${r.have} of ${r.total} parts`}>{r.parts.map((p) => <span key={p.job} title={p.label} className={cx('h-2.5 w-2.5 rounded-full', p.state === 'bought' ? 'bg-cobalt' : p.state === 'asked' ? 'bg-[#5AA5CB]' : p.state === 'missing' ? 'bg-amber-400' : 'bg-slate-300')} />)}</span>

export default function Robots() {
  const { data: d, error } = useApi<MachinesPage>('/api/robots')
  const [kind, setKind] = useState<string | null>(null)
  const [id, setId] = useState<number | null>(null)
  const [n, setN] = useState(24)
  const rows = useMemo(() => (d?.items ?? []).filter((r) => !kind || r.machine === kind), [d, kind])
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Working out what they build" />
  const on = rows.find((r) => r.account_id === id) ?? rows.find((r) => r.total >= 6 && r.have >= 4 && r.value > 0) ?? rows.find((r) => r.have >= 3 && r.value > 0) ?? rows[0]
  const choose = (r: Machine) => { setId(r.account_id); document.getElementById('robot')?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }
  const c = d.check
  return (
    <Page title="Robot view" lead={`From the parts they bought, we work out what each customer is building and what is missing. ${plural(d.items.length, 'customer')} with a likely machine, ${inr(d.value)} in missing parts.`}>
      <ul className="stage grid grid-cols-3 gap-px !bg-none !bg-seam lg:grid-cols-6">{d.kinds.map((k) => (
        <li key={k.key} className="bg-night"><button disabled={!k.customers} aria-pressed={kind === k.key} onClick={() => { setKind(kind === k.key ? null : k.key); setId(null) }} className={cx('flex h-full w-full flex-col items-center px-2 pb-3 pt-3 text-center transition-colors disabled:cursor-default disabled:[&>*]:opacity-40', kind === k.key ? 'bg-plate' : 'hover:bg-plate/60')}>
          <RobotDrawing machine={k.key} label={k.name} className="h-20 sm:h-24" /><span className="mt-2 text-[14px] font-medium leading-tight">{k.name}</span><span className="num mt-0.5 text-[13.5px] text-mist">{plural(k.customers, 'customer')}</span></button></li>))}</ul>
      {!on ? <div className="mt-6"><Empty>No customer has bought enough robot parts yet to tell what they build.</Empty></div> : <>
        <div id="robot" className="mt-5 scroll-mt-20"><RobotStage key={on.account_id} r={on} withCompany action={<KitQuote r={on} />} /></div>
        <h2 className="mb-3 mt-8 text-[20px] font-semibold">{kind ? `Building ${on.a}` : 'Every customer with a likely machine'}</h2>
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{rows.slice(0, n).map((r) => (
          <li key={r.account_id}><button onClick={() => choose(r)} aria-current={r.account_id === on.account_id} className={cx('card flex h-full w-full items-center gap-3 p-3 text-left transition-colors hover:border-cobalt', r.account_id === on.account_id && 'border-cobalt bg-tint')}>
            <span className="grid h-19 w-19 shrink-0 place-items-center rounded-lg bg-night p-1"><RobotDrawing machine={r.machine!} parts={r.parts} open={false} label="" className="max-h-17" /></span>
            <span className="min-w-0 flex-1"><span className="block text-[15px] font-semibold leading-snug">{r.account}</span><span className="block text-[13.5px] text-slate-600">{r.name}, {r.stage.toLowerCase()}</span><span className="mt-1.5 flex items-center justify-between gap-2"><Pips r={r} />{r.value > 0 && <span className="num text-[13.5px] font-medium text-review">{inr(r.value)}</span>}</span></span></button></li>))}</ul>
        {rows.length > n && <button className="btn mt-4 w-full" onClick={() => setN(n + 30)}>Show more ({rows.length - n} left)</button>}
      </>}
      {d.unsure.length > 0 && !kind && <section className="card mt-6 p-4 sm:p-5"><h2 className="text-[17px] font-semibold">Not sure yet ({d.unsure.length})</h2><p className="mt-0.5 text-[14.5px] text-slate-600">Too few parts, or parts that fit several machines. We do not guess here.</p>
        <ul className="mt-3 flex flex-wrap gap-2">{d.unsure.slice(0, 30).map((r) => <li key={r.account_id}><Link to={`/companies/${r.account_id}`} className="btn whitespace-normal text-left">{r.account}</Link></li>)}</ul></section>}
      <div className="mt-6"><How title="How the machine is worked out, and how often it is right">
        <ol className="list-decimal space-y-2 pl-5">
          <li><span className="font-medium">Job of each part.</span> The words in a product name tell its job, such as “LiDAR” for the laser scanner. So it works with any price list.</li>
          <li><span className="font-medium">Best explanation.</span> We wrote the parts list of six machines. A naive Bayes model asks which machine explains their parts and industry best. Below 50% or with fewer than two of its parts, the answer is “not sure”.</li>
          <li><span className="font-medium">The gap.</span> The parts of that machine they never bought from you. The product offered is the one other builders of the same machine buy most.</li>
          <li><span className="font-medium">Stage.</span> The scarcest part tells how many machines they can build: up to 2 is a prototype, 10 or more is production.</li>
        </ol>
        {c.enough && c.found !== null && <p className="mt-4"><span className="font-medium">Tested on this data.</span> We hid one bought part at a time, {c.cases} times. It was listed as missing <strong className="num">{Math.round(c.found * 100)}%</strong> of the time. Picking as many parts at random finds <span className="num">{Math.round((c.random ?? 0) * 100)}%</span>.{c.fits !== null && c.customers >= 10 && ` For ${c.customers} customers the machine was worked out without their industry, and it fitted that industry ${Math.round(c.fits * 100)}% of the time.`}</p>}
        <p className="mt-3 text-slate-600">The parts lists are our own product knowledge, not learned from data. A product expert should check them before real use.</p>
        <ul className="mt-3 grid gap-x-8 gap-y-2 sm:grid-cols-2">{d.kinds.map((k) => <li key={k.key}><span className="font-medium">{k.name}:</span> {k.parts.join(', ').toLowerCase()}</li>)}</ul>
        <p className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[14px]">{([['bought', 'Bought'], ['asked', 'Asked for'], ['missing', 'Missing'], ['unsold', 'Not in your price list']] as const).map(([s, t]) => <span key={s} className="flex items-center gap-1.5"><span className={cx('h-3 w-3 rounded-full', DOT[s])} />{t}</span>)}</p>
      </How></div>
    </Page>
  )
}
