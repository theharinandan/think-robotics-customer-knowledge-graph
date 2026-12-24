import { useState, type FormEvent } from 'react'
import { LevelBadge } from '../components/field'
import { Badge, ErrorBox, Loading, Tabs, cx } from '../components/ui'
import { useApi } from '../lib/api'
import { fmtDate, inr, SOURCE_LABEL } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { pc, type Level } from '../lib/sales'

interface Score { match_rate: number; false_merge_rate: number; f1: number; mixed_accounts: number; accounts: number }
interface Rec { record_id: string; source: string; name: string; gstin: string | null; email: string | null; phone: string | null; city: string | null; pin: string | null }
interface Mistake { kind: string; case: string; a: Rec; b: Rec; score: number | null; reasons: { signal: string; weight: number; detail: string }[]; flagged: boolean; flag: string }
interface Bench {
  seed: number; records: number; companies: number; seconds: number; compared: number; possible: number; ours: Score; baselines: (Score & { name: string })[]; threshold: number; review_queue: number
  cases: { case: string; about: string; companies: number; whole: number; clean: number }[]; curve: (Score & { threshold: number })[]; calibration: { level: Level; accounts: number; correct: number }[]
  errors: { wrong_merges: number; missed: number; flagged: number; total: number; items: Mistake[] }
}

const p1 = (v: number) => `${(v * 100).toFixed(1)}%`

/** A value with its bar: the number carries the meaning, the bar only helps the eye compare. */
function Bar({ v, strong, label }: { v: number; strong?: boolean; label: string }) {
  return (
    <div className="flex items-center gap-2" title={`${label}: ${p1(v)}`}>
      <span className={cx('num w-14 shrink-0 text-right text-[13px]', strong && 'font-semibold')}>{p1(v)}</span>
      <span className="h-2 min-w-0 flex-1"><span className={cx('block h-2 rounded-r', strong ? 'bg-cobalt dark:bg-blue-400' : 'bg-slate-300 dark:bg-slate-600')} style={{ width: `${Math.max(0.5, v * 100)}%` }} /></span>
    </div>
  )
}

const FIELDS: [keyof Rec, string][] = [['name', 'Name'], ['gstin', 'GSTIN'], ['email', 'E-mail'], ['phone', 'Phone'], ['city', 'City'], ['pin', 'PIN']]
function MistakeRow({ m, about }: { m: Mistake; about?: string }) {
  return (
    <li className="p-4">
      <div className="flex flex-wrap items-center gap-2"><Badge tone={m.kind === 'wrong merge' ? 'alert' : 'review'}>{m.kind === 'wrong merge' ? 'Joined two companies' : 'Missed a match'}</Badge><Badge tone={m.flagged ? 'verified' : 'slate'}>{m.flagged ? 'It warned us' : 'No warning'}</Badge><span className="text-[13px] text-slate-600 dark:text-slate-300">{m.flag}</span></div>
      <p className="mt-1 text-[13px] text-slate-500">{about}{m.reasons.length > 0 && `. Evidence used: ${m.reasons.map((r) => r.signal.replace(/_/g, ' ').toLowerCase()).join(', ')}`}{m.score !== null && ` (score ${m.score.toFixed(2)})`}</p>
      <table className="mt-2 w-full table-fixed text-[13px]"><tbody>{FIELDS.map(([k, l]) => (m.a[k] || m.b[k]) && (
        <tr key={k} className="align-top"><th scope="row" className="w-16 py-0.5 pr-2 text-left font-normal text-slate-500">{l}</th><td className="break-words py-0.5 pr-2">{m.a[k] ?? <span className="text-slate-400">none</span>}</td><td className={cx('break-words py-0.5', m.a[k] && m.b[k] && m.a[k] !== m.b[k] && 'font-medium')}>{m.b[k] ?? <span className="text-slate-400">none</span>}</td></tr>
      ))}</tbody></table>
    </li>
  )
}

function HardTest() {
  const [seed, setSeed] = useState(26)
  const [typed, setTyped] = useState('26')
  const [n, setN] = useState(6)
  const { data: d, error, loading } = useApi<Bench>(`/api/proof/benchmark?seed=${seed}`)
  const submit = (e: FormEvent) => { e.preventDefault(); const s = Math.floor(Number(typed)); if (Number.isFinite(s) && s >= 0 && s < 1e6) setSeed(s) }
  const random = () => { const s = Math.floor(Math.random() * 999_999); setTyped(String(s)); setSeed(s) }
  if (error) return <ErrorBox error={error} />
  const about = Object.fromEntries((d?.cases ?? []).map((c) => [c.case, c.about]))
  return (
    <div className="space-y-5">
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col text-[13px] font-medium">Pick any number to make a new test<input value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" className="input num mt-1 h-10 w-40 text-[16px]" /></label>
        <button className="btn-primary h-10 px-4" disabled={loading}>Run</button><button type="button" className="btn h-10" onClick={random} disabled={loading}>Surprise me</button>
        {loading && <span className="pb-2.5 text-[13px] text-slate-500">Making and matching new records…</span>}
      </form>
      {!d ? <Loading label="Making 1,500 messy records and matching them" /> : (
        <div className={cx('space-y-5', loading && 'opacity-50')}>
          <p className="max-w-3xl text-[16px] leading-relaxed">On {d.records.toLocaleString('en-IN')} messy records from {d.companies} made-up companies, SUTRA found <strong className="font-semibold">{p1(d.ours.match_rate)}</strong> of the true matches and <strong className="font-semibold">{p1(d.ours.false_merge_rate)}</strong> of its joins were wrong. It took {d.seconds} seconds. Of its {d.errors.total} mistakes, it warned about <strong className="font-semibold">{d.errors.flagged}</strong>.</p>
          <div className="card overflow-x-auto p-4"><table className="w-full min-w-[520px]"><caption className="mb-2 text-left text-[14px] font-semibold">Against simpler methods, same records</caption>
            <thead><tr className="text-left text-[12.5px] text-slate-500"><th className="pb-1.5 font-medium">Method</th><th className="w-[32%] pb-1.5 pl-4 font-medium">True matches found (higher is better)</th><th className="w-[32%] pb-1.5 pl-4 font-medium">Joins that are wrong (lower is better)</th></tr></thead>
            <tbody>{[{ name: 'SUTRA', ...d.ours }, ...d.baselines].map((b, i) => <tr key={b.name} className="border-t border-slate-100 dark:border-slate-800"><th scope="row" className={cx('py-2.5 text-left text-[13.5px]', i ? 'font-normal' : 'font-semibold')}>{b.name}</th><td className="pl-4"><Bar v={b.match_rate} strong={!i} label={b.name} /></td><td className="pl-4"><Bar v={b.false_merge_rate} strong={!i} label={b.name} /></td></tr>)}</tbody></table></div>
          <div className="grid gap-5 lg:grid-cols-2">
            <div className="card p-4"><h2 className="text-[14px] font-semibold">Which cases are hard</h2><table className="mt-2 w-full"><thead><tr className="text-left text-[12.5px] text-slate-500"><th className="pb-1 font-medium">Case</th><th className="pb-1 text-right font-medium">Fully joined</th><th className="pb-1 pl-3 text-right font-medium">Not mixed up</th></tr></thead>
              <tbody>{d.cases.map((c) => <tr key={c.case} className="border-t border-slate-100 text-[13.5px] dark:border-slate-800"><td className="py-2">{c.about} <span className="num text-slate-400">{c.companies}</span></td><td className="num text-right">{pc(c.whole)}</td><td className="num pl-3 text-right">{pc(c.clean)}</td></tr>)}</tbody></table></div>
            <div className="space-y-5">
              <div className="card p-4"><h2 className="text-[14px] font-semibold">Does the confidence label mean anything?</h2><ul className="mt-2 space-y-1.5">{d.calibration.map((c) => <li key={c.level} className="flex items-center gap-3 text-[13.5px]"><span className="w-24"><LevelBadge level={c.level} /></span><span><span className="num font-medium">{p1(c.correct)}</span> of <span className="num">{c.accounts}</span> accounts really were one company</span></li>)}</ul></div>
              <div className="card p-4"><h2 className="text-[14px] font-semibold">If we were stricter or looser</h2><table className="mt-2 w-full text-[13.5px]"><thead><tr className="text-left text-[12.5px] text-slate-500"><th className="pb-1 font-medium">Join when score is above</th><th className="pb-1 text-right font-medium">Found</th><th className="pb-1 text-right font-medium">Wrong</th></tr></thead>
                <tbody>{d.curve.map((c) => <tr key={c.threshold} className={cx('border-t border-slate-100 dark:border-slate-800', c.threshold === d.threshold && 'font-semibold')}><td className="num py-1.5">{c.threshold.toFixed(2)}{c.threshold === d.threshold && <span className="font-sans"> (in use)</span>}</td><td className="num text-right">{p1(c.match_rate)}</td><td className="num text-right">{p1(c.false_merge_rate)}</td></tr>)}</tbody></table></div>
            </div>
          </div>
          <div><h2 className="text-[17px] font-semibold tracking-tight">What it got wrong</h2><p className="mt-0.5 text-[13.5px] text-slate-600 dark:text-slate-300">{d.errors.wrong_merges} wrong joins and {d.errors.missed} missed matches. The ones it did not warn about come first.</p>
            <ul className="card mt-2 divide-y divide-hairline dark:divide-slate-800">{d.errors.items.slice(0, n).map((m, i) => <MistakeRow key={i} m={m} about={about[m.case]} />)}</ul>
            {d.errors.items.length > n && <button className="btn mt-2" onClick={() => setN(n + 12)}>Show more</button>}</div>
          <p className="max-w-3xl text-[12.5px] leading-relaxed text-slate-500">We wrote the generator, so treat this as a stress test, not proof of how it will do on real Think Robotics data. The matcher never sees the labels. Real accuracy needs a sample your own team has labelled.</p>
        </div>
      )}
    </div>
  )
}

const SOURCES = ['CRM_MASTER', 'ERP_GST_INVOICE', 'SUPPORT_TICKET', 'WEB_RFQ', 'PUBLIC_EVIDENCE']
const LEVELS: Level[] = ['Confirmed', 'Likely', 'Weak', 'Unknown']
// one hue, dark to light, then grey for what is not known
const FILL: Record<Level, string> = { Confirmed: 'bg-blue-800 dark:bg-blue-400', Likely: 'bg-blue-500 dark:bg-blue-600', Weak: 'bg-blue-200 dark:bg-blue-900', Unknown: 'bg-slate-300 dark:bg-slate-600' }
interface Outage {
  source: string; records_lost: number; accounts: number; facts: number; before: Record<Level, number>; after: Record<Level, number>; split: number; wrong_merges: number; revenue_hidden: number
  changed: { account_id: number; name: string; drop: number; identity_before: number; identity_after: number; facts: { field: string; before: number; after: number; before_level: Level; after_level: Level; value: string; after_value: string | null }[] }[]
}

function Stack({ label, v, total }: { label: string; v: Record<Level, number>; total: number }) {
  return (
    <div className="mt-3"><div className="mb-1 text-[13.5px] font-medium">{label}</div>
      <div className="flex h-6 gap-0.5" role="img" aria-label={LEVELS.map((l) => `${l} ${v[l]}`).join(', ')}>{LEVELS.map((l) => v[l] > 0 && <span key={l} title={`${l}: ${v[l]} of ${total}`} className={cx('h-6 rounded-sm', FILL[l])} style={{ width: `${(100 * v[l]) / total}%` }} />)}</div></div>
  )
}

function SwitchOff() {
  const [s, setS] = useState('CRM_MASTER')
  const { data: d, error, loading } = useApi<Outage>(`/api/proof/outage?source=${s}`)
  if (error) return <ErrorBox error={error} />
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="System to switch off">{SOURCES.map((x) => <button key={x} aria-pressed={x === s} onClick={() => setS(x)} className={cx('rounded-lg border px-3 py-2 text-[13.5px] font-medium', x === s ? 'border-ink bg-ink text-white dark:border-blue-600 dark:bg-blue-600' : 'border-hairline bg-white dark:border-slate-700 dark:bg-slate-900')}>{SOURCE_LABEL[x]}</button>)}</div>
      {!d ? <Loading label="Rebuilding without it" /> : (
        <div className={cx('space-y-4', loading && 'opacity-50')}>
          <p className="max-w-3xl text-[16px] leading-relaxed">Without {SOURCE_LABEL[d.source]}, <strong className="font-semibold">{d.after.Unknown - d.before.Unknown}</strong> facts become unknown and confirmed facts go from <strong className="font-semibold">{d.before.Confirmed}</strong> to <strong className="font-semibold">{d.after.Confirmed}</strong>. {d.split > 0 ? `${d.split} accounts split into smaller ones.` : 'No account falls apart.'} {d.wrong_merges === 0 ? 'No two companies get mixed up.' : `${d.wrong_merges} accounts get mixed up.`}{d.revenue_hidden > 0 && ` ${inr(d.revenue_hidden)} of purchase history is no longer visible.`}</p>
          <div className="card p-4"><h2 className="text-[14px] font-semibold">How sure we are of {d.facts} key facts</h2>
            <Stack label="All systems on" v={d.before} total={d.facts} /><Stack label={`${SOURCE_LABEL[d.source]} off`} v={d.after} total={d.facts} />
            <table className="mt-4 w-full max-w-md text-[13.5px]"><thead><tr className="text-left text-[12.5px] text-slate-500"><th className="pb-1 font-medium">Level</th><th className="pb-1 text-right font-medium">On</th><th className="pb-1 text-right font-medium">Off</th></tr></thead><tbody>{LEVELS.map((l) => <tr key={l} className="border-t border-slate-100 dark:border-slate-800"><td className="flex items-center gap-2 py-1.5"><span className={cx('h-3 w-3 rounded-sm', FILL[l])} aria-hidden />{l}</td><td className="num text-right">{d.before[l]}</td><td className="num text-right">{d.after[l]}</td></tr>)}</tbody></table></div>
          <div><h2 className="text-[15px] font-semibold">Hit hardest</h2><ul className="card mt-2 divide-y divide-hairline dark:divide-slate-800">{d.changed.filter((c) => c.facts.length).slice(0, 5).map((c) => (
            <li key={c.account_id} className="p-3.5"><Link to={`/meet/${c.account_id}`} className="text-[14.5px] font-semibold hover:text-cobalt">{c.name}</Link><ul className="mt-1 space-y-0.5 text-[13.5px] text-slate-600 dark:text-slate-300">{c.facts.slice(0, 4).map((f) => <li key={f.field}>{f.field}: {f.before_level} <span className="num">{pc(f.before)}</span> to {f.after_level}{f.after > 0 && <span className="num"> {pc(f.after)}</span>}{f.after_value && f.after_value !== f.value && <> and now reads {f.after_value}</>}</li>)}</ul></li>
          ))}</ul></div>
          <p className="text-[12.5px] text-slate-500">This is a what-if. Nothing is changed or saved.</p>
        </div>
      )}
    </div>
  )
}

interface Visit { session_id: string; started_at: string; email: string | null; network: string | null; device: string | null; items: { sku: string }[]; cart_value: number; account_id: number | null; account_name: string | null; confidence: number; reason: string; shared_with?: string[] }
function Visits() {
  const { data: d, error } = useApi<{ items: Visit[]; linked: number; total: number }>('/api/visits')
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Loading visits" />
  const rows = [...d.items].sort((a, b) => Number(!!b.shared_with) - Number(!!a.shared_with) || Number(!!a.account_id) - Number(!!b.account_id) || b.started_at.localeCompare(a.started_at))
  return (
    <div className="space-y-3">
      <p className="max-w-3xl text-[16px] leading-relaxed"><strong className="font-semibold">{d.linked} of {d.total}</strong> website visits were tied to a customer. The rest stay unknown, because a shared network or an anonymous visit is not proof of who it is.</p>
      <ul className="card divide-y divide-hairline dark:divide-slate-800">{rows.map((v) => (
        <li key={v.session_id} className="flex items-start gap-3 p-3.5"><div className="min-w-0 flex-1">
          <div className="text-[14.5px] font-semibold">{v.account_id ? <Link to={`/meet/${v.account_id}`} className="hover:text-cobalt">{v.account_name}</Link> : <span className="text-slate-500">Unknown visitor</span>}</div>
          <div className="text-[13.5px] text-slate-600 dark:text-slate-300">{v.reason}{v.shared_with && `: ${v.shared_with.join(', ')}`}</div>
          <div className="num mt-0.5 break-words text-[12.5px] text-slate-500">{fmtDate(v.started_at)} · {v.items.map((i) => i.sku).join(', ')}{v.cart_value > 0 && ` · cart ${inr(v.cart_value)}`}</div></div>
          {v.account_id ? <span className="num text-[13.5px] font-medium">{pc(v.confidence)}</span> : <Badge>Not linked</Badge>}</li>
      ))}</ul>
      <p className="text-[12.5px] text-slate-500">Only a one-way code of the network address is stored, never the address.</p>
    </div>
  )
}

type Tab = 'test' | 'off' | 'visits'
export default function Proof() {
  const { search, navigate } = useRouter()
  const tab = (['test', 'off', 'visits'].includes(search.get('tab') ?? '') ? search.get('tab') : 'test') as Tab
  return (
    <div className="mx-auto max-w-5xl">
      <h1 className="mb-3 text-[24px] font-semibold tracking-tight">Proof</h1>
      <Tabs<Tab> value={tab} onChange={(t) => navigate(`/proof?tab=${t}`)} tabs={[{ id: 'test', label: 'Hard test' }, { id: 'off', label: 'Switch a system off' }, { id: 'visits', label: 'Website visitors' }]} />
      {tab === 'test' ? <HardTest /> : tab === 'off' ? <SwitchOff /> : <Visits />}
    </div>
  )
}
