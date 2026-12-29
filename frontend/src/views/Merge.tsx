import { useEffect, useState, type FormEvent } from 'react'
import { ArrowRight, Check, Loader2, Play, SkipForward, X } from 'lucide-react'
import { bumpData, post, useApi } from '../lib/api'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { plural, type Clean, type MergePage, type PairView, type Rec, type Step, type Story } from '../lib/site'
import { Bar, How, Page, Proof, Tag } from '../components/site'
import { Count, Ring } from '../components/visual'
import { ErrorBox, Loading, cx } from '../components/ui'

const pc = (v: number) => `${Math.round(v * 100)}%`
const USED: Record<string, string> = { tax: 'Tax number', person: 'Person', points: 'Points', model: 'Trained model', only: 'Only match' }

function Field({ k, v, mark }: { k: string; v: string | null; mark?: boolean }) {
  if (!v) return null
  return <div className="flex gap-2 text-[14px]"><dt className="w-14 shrink-0 text-slate-500">{k}</dt><dd className={cx('num min-w-0 break-words', mark && 'font-semibold text-cobalt')}>{v}</dd></div>
}

/** One record as it arrived, with what it was read as underneath. */
function RecordBox({ r, same = [] }: { r: Rec; same?: string[] }) {
  const read = r.clean.filter((c) => c.after && !(c.field === 'Name' && c.after === c.before.toLowerCase()))
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 text-[13.5px] text-slate-500"><Tag>{r.source}</Tag><Proof ids={[r.ev]} /></div>
      <div className={cx('mt-1.5 break-words text-[17px] font-semibold leading-snug', same.includes('name') && 'text-cobalt')}>{r.name ?? 'No name given'}</div>
      <dl className="mt-1.5 space-y-0.5"><Field k="GSTIN" v={r.gstin} mark={same.includes('tax')} /><Field k="E-mail" v={r.email} mark={same.includes('mail')} /><Field k="Phone" v={r.phone} mark={same.includes('phone')} /><Field k="Place" v={[r.city, r.pin].filter(Boolean).join(' ') || null} mark={same.includes('place')} /></dl>
      {read.length > 0 && <p className="mt-2 text-[13.5px] text-slate-500">Read as {read.map((c) => `${c.field === 'GSTIN' ? 'PAN ' : ''}${c.after}`).join(', ')}</p>}
    </div>
  )
}

const same = (p: PairView | null) => !p ? [] : p.clues.flatMap((c) => c.label.includes('GSTIN') ? ['tax'] : c.label.includes('mail') || c.label.includes('domain') ? ['mail'] : c.label.includes('phone') ? ['phone'] : c.label.includes('name') && c.points > 0.33 ? ['name'] : c.label.includes('city') ? ['place'] : [])

/** The sum of points against the joining line, or the model's answer against its own line. */
export function Verdict({ p, line, joined }: { p: PairView; line: number; joined: boolean }) {
  const byModel = p.how === 'model' && p.model
  return (
    <div>
      <ul className="space-y-1.5">{p.clues.map((c) => (
        <li key={c.label} className="flex items-baseline justify-between gap-3 text-[14px]"><span>{c.label} {c.label === 'Similar name' && <span className="num text-slate-500">({c.detail})</span>}</span><span className={cx('num shrink-0 font-medium', c.points < 0 && 'text-alert')}>{c.points > 0 ? '+' : '−'}{Math.abs(c.points).toFixed(2)}</span></li>))}
        {p.clues.length === 0 && <li className="text-[14px] text-slate-600">No clue in common.</li>}
      </ul>
      <div className="relative mt-2.5">
        <Bar value={p.points} max={1} tone={p.points >= line ? 'accent' : 'grey'} />
        <span className="absolute -top-0.5 h-3 w-0.5 bg-ink" style={{ left: `${line * 100}%` }} title={`Joining line ${line}`} />
      </div>
      <p className="num mt-1 text-[13.5px] text-slate-600">{p.points.toFixed(2)} points{p.points >= 1 ? ' (1.00 is the most)' : ''}, {line} needed to join by points</p>
      {byModel && <div className="mt-3 rounded-md bg-tint p-3">
        <div className="flex items-baseline justify-between gap-3 text-[14px]"><span className="font-medium">Too few points alone, so the trained model decides</span><strong className="num text-[17px] text-cobalt">{pc(p.model!.sure)}</strong></div>
        <Bar value={p.model!.sure} max={1} className="mt-1.5 !bg-white" />
        {p.model!.looked_at.length > 0 && <p className="mt-1.5 text-[13.5px] text-slate-700">It looked most at {p.model!.looked_at.join(', ')}.</p>}
      </div>}
      <p className={cx('mt-3 flex items-start gap-1.5 text-[14.5px] font-semibold', joined ? 'text-cobalt' : 'text-alert')}>{joined ? <Check className="mt-0.5 h-4 w-4 shrink-0" /> : <X className="mt-0.5 h-4 w-4 shrink-0" />}
        {joined ? p.how === 'tax' ? 'Joined by tax number' : p.how === 'person' ? 'Joined by a person' : p.how === 'only' ? 'Joined: same name and PIN code, and no other company has this name' : p.how === 'model' ? `Joined by the trained model, ${pc(p.model?.sure ?? 0)} sure` : 'Joined by points' : p.said ?? 'Kept apart'}</p>
    </div>
  )
}

function StepCard({ s, i, line }: { s: Step; i: number; line: number }) {
  return (
    <li className="join-in relative pl-9 sm:pl-11">
      <span className="num absolute left-0 top-4 z-10 grid h-6.5 w-6.5 place-items-center rounded-full bg-cobalt text-[13px] font-semibold text-white">{i + 1}</span>
      <div className="card p-4">
        {s.link ? (
          <div className="grid gap-4 md:grid-cols-2 md:gap-6">
            <RecordBox r={s.record} same={same(s.link)} />
            <div className="border-hairline max-md:border-t max-md:pt-4 md:border-l md:pl-6"><p className="mb-2 text-[14px] text-slate-600">Compared with <span className="font-medium text-ink">{s.to_name}</span> <span className="num">({s.to})</span></p><Verdict p={s.link} line={line} joined /></div>
          </div>
        ) : <><RecordBox r={s.record} /><p className="mt-2 text-[14px] text-slate-600">{i === 0 ? 'The record the others are compared with.' : 'Joined through another record.'}</p></>}
        {s.more > 0 && <p className="mt-3 border-t border-slate-100 pt-2.5 text-[13.5px] text-slate-500">{plural(s.more, 'more record')} with the same details joined the same way.</p>}
      </div>
    </li>
  )
}

const BY: Record<string, string> = { tax: 'Same tax number', person: 'A person said so', points: 'Enough points', model: 'The trained model is sure', only: 'Only company with this name here' }

/** The record that just arrived flies in, its score rises to the line, and it joins the pile. */
function Snap({ s, shown, line }: { s: Story; shown: number; line: number }) {
  const x = s.steps[Math.min(shown, s.steps.length) - 1]
  const p = x.link
  const model = p?.how === 'model' && p.model
  const value = !p ? 100 : model ? p.model!.sure * 100 : p.how === 'tax' || p.how === 'person' ? 100 : p.how === 'only' ? 90 : p.points * 100
  const joined = s.steps.slice(0, shown).reduce((n, y) => n + 1 + y.more, 0)
  const alike = same(p)
  const r = x.record
  return (
    <section className="stage mt-4 p-4 sm:p-6" aria-live="polite">
      <div className="grid items-center gap-5 md:grid-cols-[minmax(0,1.1fr)_auto_minmax(0,1fr)]">
        <div key={r.id} className="fly-in rounded-xl border border-[#4C7A70] bg-plate p-4">
          <div className="text-[13.5px] text-mist">{shown === 1 ? 'First record' : `Record ${shown}`}, {r.source.toLowerCase()}</div>
          <div className={cx('mt-0.5 break-words text-[19px] font-semibold leading-snug', alike.includes('name') && 'text-glow')}>{r.name ?? 'No name given'}</div>
          <div className="num mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5 text-[14px] text-mist">{([['tax', r.gstin], ['mail', r.email], ['phone', r.phone], ['place', [r.city, r.pin].filter(Boolean).join(' ')]] as const).filter(([, v]) => v).map(([k, v]) => <span key={k} className={cx('break-all', alike.includes(k) && 'font-semibold text-glow')}>{v}</span>)}</div>
        </div>
        <div className="flex items-center justify-center gap-3 md:flex-col md:gap-2">
          <Ring key={r.id} dark size={112} value={value} line={p?.how === 'points' ? line * 100 : undefined} text={p ? (p.how === 'points' ? p.points.toFixed(2) : p.how === 'tax' || p.how === 'person' || p.how === 'only' ? <Check className="h-9 w-9 text-glow" /> : `${Math.round(value)}%`) : '1'} label={p ? BY[p.how] : 'First record'} />
          <span className="max-w-40 text-[14px] font-medium leading-snug md:text-center">{p ? BY[p.how] : 'Every other record is compared with this'}{p?.how === 'points' && <span className="block font-normal text-mist">{line} needed</span>}</span>
        </div>
        <div className="text-center">
          <div className="relative mx-auto h-24 w-full max-w-60" aria-hidden>{s.steps.slice(0, shown).slice(-7).map((y, i, all) => <span key={y.record.id} className={cx('absolute inset-x-4 h-14 rounded-lg border bg-plate', i === all.length - 1 ? 'pop border-glow' : 'border-[#3B6259]')} style={{ top: 34 - (all.length - 1 - i) * 5.5, transform: `scale(${1 - (all.length - 1 - i) * 0.045})`, zIndex: i }}>{i === all.length - 1 && <span className="flex h-full items-center justify-center px-3 text-[14.5px] font-semibold leading-tight">{s.name}</span>}</span>)}</div>
          <div className="text-[26px] font-semibold leading-tight text-glow"><Count key={joined} to={joined} from={Math.max(0, joined - 1 - x.more)} ms={500} /></div><div className="text-[14px] text-mist">of {s.records} records in one company</div>
        </div>
      </div>
      {s.steps.length > 1 && <div className="mt-4 flex gap-1" aria-hidden>{s.steps.map((y, i) => <span key={y.record.id} className={cx('h-1 flex-1 rounded-full transition-colors duration-500', i < shown ? 'bg-glow' : 'bg-seam')} />)}</div>}
    </section>
  )
}

function StoryView({ id, line }: { id: number; line: number }) {
  const { data: s, error } = useApi<Story>(`/api/merge/${id}`)
  const [shown, setShown] = useState(1)
  const [playing, setPlaying] = useState(false)
  const total = s?.steps.length ?? 1
  useEffect(() => { setShown(1); setPlaying(false) }, [id])
  useEffect(() => { if (s && s.account_id === id && s.steps.length > 1) setPlaying(true) }, [s, id])
  useEffect(() => {
    if (!playing) return
    if (shown >= total) { setPlaying(false); return }
    const t = setTimeout(() => setShown((n) => n + 1), 1900)
    return () => clearTimeout(t)
  }, [playing, shown, total])
  if (error) return <ErrorBox error={error} />
  if (!s || s.account_id !== id) return <Loading label="Reading the records" />
  const done = shown >= total
  return (
    <div>
      <div className="card flex flex-wrap items-center justify-between gap-3 p-4">
        <div className="min-w-0"><h2 className="text-[20px] font-semibold leading-snug">{s.name}</h2><p className="text-[14.5px] text-slate-600">{plural(s.records, 'record')}{s.city && `, ${s.city}`}</p></div>
        <div className="flex flex-wrap gap-2">
          {done ? <button className="btn" onClick={() => { setShown(1); setPlaying(true) }}><Play className="h-4 w-4" />Play again</button> : <>
            <button className="btn-primary" onClick={() => setPlaying(!playing)}><Play className="h-4 w-4" />{playing ? 'Pause' : 'Play the merge'}</button>
            <button className="btn" onClick={() => { setPlaying(false); setShown((n) => n + 1) }}>Next record<ArrowRight className="h-4 w-4" /></button>
            <button className="btn" onClick={() => { setPlaying(false); setShown(total) }}><SkipForward className="h-4 w-4" />Show all</button></>}
        </div>
      </div>
      <Snap s={s} shown={shown} line={line} />
      <ol className="relative mt-4 space-y-4 before:absolute before:bottom-4 before:left-3 before:top-6 before:w-0.5 before:bg-blue-200">{(done ? s.steps : s.steps.slice(Math.max(0, shown - 1), shown)).map((x, i) => <StepCard key={x.record.id} s={x} i={done ? i : shown - 1} line={line} />)}</ol>
      {!done && <p className="mt-3 pl-9 text-[14px] text-slate-500 sm:pl-11">{plural(total - shown, 'record')} still to compare</p>}
      {done && <div className="join-in mt-4 space-y-4">
        <section className="card border-cobalt p-4 sm:p-5">
          <h3 className="text-[17px] font-semibold">Result: one company</h3>
          <p className="mt-0.5 text-[14px] text-slate-600">When the records disagree, the more trusted source wins, then the newer one.</p>
          <dl className="mt-3 grid gap-x-8 gap-y-2.5 sm:grid-cols-2">{s.result.map((f) => <div key={f.label}><dt className="text-[13.5px] text-slate-500">{f.label}</dt><dd className="break-words text-[15px] font-medium">{f.value}</dd><dd className="text-[13.5px] text-slate-500">From: {f.from.toLowerCase()}{f.level && `. ${f.level}`}</dd></div>)}</dl>
          <Link to={`/companies/${s.account_id}`} className="btn-primary mt-4">Open {s.name}</Link>
        </section>
        {s.apart.length > 0 && <section className="card p-4 sm:p-5"><h3 className="text-[17px] font-semibold">Looked similar, but kept apart</h3><ul className="mt-3 divide-y divide-slate-100">{s.apart.map((x) => <li key={x.account.account_id} className="grid gap-4 py-4 first:pt-0 last:pb-0 md:grid-cols-2"><RecordBox r={x.record} same={same(x)} /><Verdict p={x} line={line} joined={false} /></li>)}</ul></section>}
      </div>}
    </div>
  )
}

const BLANK = { name: '', city: '', pin: '', phone: '', email: '', gstin: '' }
const START = [{ ...BLANK, name: 'Kaveri Institute of Technology', city: 'Bengaluru', phone: '98450 11223' }, { ...BLANK, name: 'Kaveri Instt of Tecnology', city: 'Bangalore' }]
function Compare({ line }: { line: number }) {
  const [two, setTwo] = useState(START)
  const [r, setR] = useState<{ same: boolean; link: PairView; clean: Clean[][] } | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const go = async (e: FormEvent) => { e.preventDefault(); setBusy(true); setErr(null); try { setR(await post('/api/merge/compare', { a: two[0], b: two[1] })) } catch (x) { setErr((x as Error).message) } finally { setBusy(false) } }
  const set = (i: number, k: string, v: string) => { setR(null); setTwo(two.map((t, j) => (j === i ? { ...t, [k]: v } : t))) }
  return (
    <section className="card p-4 sm:p-5">
      <h2 className="text-[17px] font-semibold">Test two records yourself</h2>
      <p className="mt-0.5 text-[14px] text-slate-600">Type them with spelling mistakes. They go through the same matching, and nothing is saved.</p>
      <form onSubmit={go} className="mt-4 grid gap-5 md:grid-cols-2">
        {[0, 1].map((i) => <fieldset key={i} className="grid grid-cols-2 gap-2"><legend className="mb-1.5 text-[14px] font-medium">{i ? 'Second record' : 'First record'}</legend>
          {(['name', 'city', 'pin', 'phone', 'email', 'gstin'] as const).map((k) => <input key={k} required={k === 'name'} minLength={k === 'name' ? 2 : undefined} className={cx('input', k === 'name' && 'col-span-2')} value={two[i][k]} onChange={(e) => set(i, k, e.target.value)} placeholder={{ name: 'Company name', city: 'City', pin: 'PIN code', phone: 'Phone', email: 'E-mail', gstin: 'GSTIN' }[k]} aria-label={`${i ? 'Second' : 'First'} record: ${k}`} />)}</fieldset>)}
        <button className="btn-primary md:col-span-2 md:justify-self-start" disabled={busy}>{busy && <Loader2 className="h-4 w-4 animate-spin" />}Compare them</button>
      </form>
      {err && <div className="mt-3"><ErrorBox error={err} /></div>}
      {r && <div role="status" className="join-in mt-4 rounded-md border border-hairline p-4"><h3 className="text-[17px] font-semibold">{r.same ? 'The same company' : 'Two different companies'}</h3><div className="mt-3"><Verdict p={r.link} line={line} joined={r.same} /></div></div>}
    </section>
  )
}

function Unsure({ d }: { d: MergePage }) {
  const { toast } = useUi()
  const [busy, setBusy] = useState(false)
  if (!d.unsure.length) return null
  const say = async (x: MergePage['unsure'][0], yes: boolean) => {
    setBusy(true)
    try { await post(`/api/resolution/${yes ? 'approve' : 'reject'}`, { rec_a: x.a.id, rec_b: x.b.id, note: yes ? 'Confirmed as one company' : 'Confirmed as two companies' }); bumpData(); toast(yes ? 'Joined into one company' : 'Kept as two companies') } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  return (
    <section className="card p-4 sm:p-5">
      <h2 className="text-[17px] font-semibold">Possibly the same company ({d.unsure.length})</h2>
      <p className="mt-0.5 text-[14px] text-slate-600">Not sure enough to join. {d.can_decide ? 'Your answer is kept and wins over the model.' : 'A data reviewer can decide these.'}</p>
      <ul className="mt-3 divide-y divide-slate-100">{d.unsure.slice(0, 10).map((x) => (
        <li key={x.a.id + x.b.id} className="py-4 first:pt-0 last:pb-0"><div className="grid gap-4 md:grid-cols-2"><RecordBox r={x.a} /><RecordBox r={x.b} /></div>
          <div className="mt-3 flex flex-wrap items-center justify-between gap-3"><p className="text-[14px] text-slate-600">{x.said}</p>{d.can_decide && <div className="flex gap-2"><button className="btn" disabled={busy} onClick={() => say(x, true)}>Same company</button><button className="btn" disabled={busy} onClick={() => say(x, false)}>Two companies</button></div>}</div></li>))}</ul>
    </section>
  )
}

function Method({ d }: { d: MergePage }) {
  const m = d.model, t = m.tested
  return (
    <How title="Which algorithm and model, and how accurate">
      <ol className="list-decimal space-y-2 pl-5">
        <li><span className="font-medium">Tidy.</span> Names lose “Pvt Ltd”, phones and cities get one form, and the check digit of every GSTIN is tested.</li>
        <li><span className="font-medium">Shortlist.</span> Only records that share something are compared: tax number, phone, e-mail domain, or a similar name nearby, even with a wrong first letter. That is {d.funnel.compared.toLocaleString('en-IN')} pairs here, not {d.funnel.possible.toLocaleString('en-IN')}.</li>
        <li><span className="font-medium">Points.</span> Each clue has fixed points. At {d.line} or more the records join. We set these from how strong each clue is; they are not learned.</li>
        <li><span className="font-medium">Trained model.</span> When the points are too few, a gradient-boosted tree model ({m.trees} trees, {m.clues} clues) gives a chance that both are one company. It learned from {m.trained_on?.toLocaleString('en-IN')} example pairs. It joins at {pc(m.join)}, or at {pc(m.alone)} when no other company nearby has that name and nothing disagrees. The very same name in the same city needs {pc(m.ask)}.</li>
        <li><span className="font-medium">Only match.</span> A record with only a name and a place joins when the PIN code is the same and just one known company there has that name.</li>
        <li><span className="font-medium">Limits.</span> Two different PANs are never joined, whatever the score. A person's decision always wins.</li>
      </ol>
      <div className="mt-5 grid gap-6 lg:grid-cols-2">
        <div><h3 className="font-semibold">Points for each clue</h3><table className="mt-2 w-full text-[14px]"><tbody>{d.weights.map((w) => <tr key={w.clue} className="border-t border-slate-100 align-top"><td className="py-2 pr-3">{w.clue}<div className="text-[13.5px] text-slate-500">{w.why}</div></td><td className={cx('num py-2 text-right font-medium', w.points < 0 && 'text-alert')}>{w.points < 0 ? '−' : ''}{Math.abs(w.points).toFixed(2)}</td></tr>)}</tbody></table></div>
        {t && <div><h3 className="font-semibold">Tested accuracy</h3>
          <table className="mt-2 w-full text-[14px]"><thead><tr className="text-left text-[13px] text-slate-500"><th className="py-1.5 font-medium">Test data</th><th className="py-1.5 pl-3 text-right font-medium">Matches found</th><th className="py-1.5 pl-3 text-right font-medium">Wrong joins</th></tr></thead><tbody>{t.map((v) => <tr key={v.name} className="border-t border-slate-100 align-top"><td className="py-2 pr-2">{v.name}<div className="text-[13.5px] text-slate-500">Points alone: {(v.rules.found * 100).toFixed(1)}% found, {(v.rules.wrong * 100).toFixed(1)}% wrong</div></td><td className="num py-2 pl-3 text-right font-semibold">{(v.both.found * 100).toFixed(1)}%</td><td className="num py-2 pl-3 text-right">{(v.both.wrong * 100).toFixed(1)}%</td></tr>)}</tbody></table>
          <p className="mt-2 text-[13.5px] text-slate-600">Each figure is the average of 8 synthetic data sets that the model was not trained on. Accuracy on real company data has not been measured yet.</p></div>}
      </div>
    </How>
  )
}

export default function MergeView() {
  const { data: d, error } = useApi<MergePage>('/api/merge')
  const { path, navigate } = useRouter()
  const [q, setQ] = useState('')
  const asked = Number(path.split('/')[2]) || null
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Reading the merges" />
  const id = asked ?? d.companies[0]?.account_id
  const list = d.companies.filter((c) => [c.name, ...c.names].join(' ').toLowerCase().includes(q.toLowerCase()))
  const f = d.funnel
  const parts = Object.entries(d.decided)
  const all = parts.reduce((s, [, n]) => s + n, 0)
  return (
    <Page title="Record merging" lead="The same company arrives under many spellings, from many sheets. See how its records were joined, on which clues and with what score.">
      <section className="stage p-4 sm:p-6">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-[15px] text-mist"><strong className="num text-[34px] font-semibold text-[#E8F3F0]">{f.records.toLocaleString('en-IN')}</strong>records<ArrowRight className="h-4 w-4 self-center" aria-label="became" /><strong className="num text-[34px] font-semibold text-glow">{f.companies.toLocaleString('en-IN')}</strong>companies, {f.merged} of them joined from more than one record</div>
        {all > 0 && <>
          <div className="mt-4 flex h-4 gap-0.5 overflow-hidden rounded-full" aria-hidden>{parts.map(([k, n], i) => <span key={k} className={['bg-glow', 'bg-[#1E8A78]', 'bg-flare', 'bg-[#9AB8FF]', 'bg-[#8FA39D]'][i]} style={{ width: `${(n / all) * 100}%` }} />)}</div>
          <ul className="mt-2.5 flex flex-wrap gap-x-6 gap-y-1.5 text-[14px]">{parts.map(([k, n], i) => <li key={k} className="flex items-center gap-2"><span className={cx('h-2.5 w-2.5 rounded-full', ['bg-glow', 'bg-[#1E8A78]', 'bg-flare', 'bg-[#9AB8FF]', 'bg-[#8FA39D]'][i])} />{k} joined <strong className="num font-semibold">{n}</strong></li>)}</ul></>}
      </section>
      {id ? (
        <div className="mt-6 grid gap-6 lg:grid-cols-[270px_minmax(0,1fr)] lg:items-start">
          <section className="card overflow-hidden max-lg:order-2 lg:sticky lg:top-20">
            <div className="border-b border-hairline p-3"><input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a merged company" aria-label="Find a merged company" /></div>
            <ul className="max-h-52 divide-y divide-slate-100 overflow-y-auto lg:max-h-[calc(100vh-11rem)]">{list.slice(0, 80).map((c) => <li key={c.account_id}><button onClick={() => navigate(`/merge/${c.account_id}`)} aria-current={c.account_id === id} className={cx('block w-full px-3.5 py-2.5 text-left', c.account_id === id ? 'bg-tint' : 'hover:bg-slate-50')}><span className="block text-[14.5px] font-medium leading-snug">{c.name}</span><span className="block text-[13px] text-slate-500">{plural(c.records, 'record')}, {plural(c.spellings, 'spelling')}{c.used.includes('model') && `, ${USED.model.toLowerCase()}`}</span></button></li>)}{list.length === 0 && <li className="p-4 text-[14px] text-slate-500">No merged company has this name.</li>}</ul>
          </section>
          <StoryView key={id} id={id} line={d.line} />
        </div>
      ) : <p className="mt-6">No records were joined in this data. Every company has one record.</p>}
      <div className="mt-6 space-y-6"><Unsure d={d} /><Compare line={d.line} /><Method d={d} /></div>
    </Page>
  )
}
