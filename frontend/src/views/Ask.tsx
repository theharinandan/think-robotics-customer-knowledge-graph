import { CheckCircle2, CircleHelp, HelpCircle } from 'lucide-react'
import { AskBox, LevelBadge } from '../components/field'
import { ErrorBox, EvChip, Loading } from '../components/ui'
import { useApi } from '../lib/api'
import { inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { pc, type Answer, type Match } from '../lib/sales'

const EXAMPLES = ['vaayu autonomus', 'procurement@gmail.com', '560190', 'KIT/ROB/118', 'jetson buyers in pune', 'Zomato']

function Row({ m }: { m: Match }) {
  return (
    <li>
      <Link to={m.kind === 'prospect' ? '/leads' : `/meet/${m.account_id}`} className="card flex items-start gap-3 p-3.5 transition hover:border-slate-300">
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-semibold leading-snug">{m.name}</div>
          <div className="mt-0.5 text-[13px] text-slate-500">{[m.vertical, m.area, m.city].filter(Boolean).join(' · ')}</div>
          {m.why.map((w) => <div key={w} className="mt-1 text-[13.5px] text-slate-700 dark:text-slate-300">{w}</div>)}
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1.5"><LevelBadge level={m.level} value={m.confidence} />{m.revenue > 0 && <span className="num text-[13px] text-slate-500">{inr(m.revenue)}</span>}</div>
      </Link>
    </li>
  )
}

function Result({ q }: { q: string }) {
  const { data: d, error } = useApi<Answer>(`/api/ask?q=${encodeURIComponent(q)}`)
  const { navigate } = useRouter()
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Looking" />
  const Icon = d.status === 'found' ? CheckCircle2 : d.status === 'maybe' ? HelpCircle : CircleHelp
  const tone = d.status === 'found' ? 'text-verified' : d.status === 'maybe' ? 'text-review' : 'text-slate-400'
  return (
    <div className="mt-5" aria-live="polite">
      <div className="flex items-start gap-2.5">
        <Icon className={`mt-0.5 h-6 w-6 shrink-0 ${tone}`} aria-hidden />
        <div className="min-w-0">
          <div className="text-[13px] text-slate-500">{d.status === 'found' ? 'Found' : d.status === 'maybe' ? 'Not certain' : 'We do not know'} · read as {/^[aeiou]/i.test(d.read_as) ? 'an' : 'a'} {d.read_as}</div>
          <h1 className="text-[20px] font-semibold leading-snug tracking-tight">{d.headline}</h1>
        </div>
      </div>
      {d.pin?.suggestions && d.pin.suggestions.length > 0 && (
        <ul className="mt-4 space-y-2">{d.pin.suggestions.map((s) => (
          <li key={s.pin}><button onClick={() => navigate(`/ask?q=${s.pin}`)} className="card flex w-full items-start gap-3 p-3.5 text-left hover:border-slate-300">
            <span className="num text-[16px] font-semibold">{s.pin}</span>
            <span className="min-w-0 flex-1 text-[13.5px]"><span className="block">{s.district}, {s.state}</span><span className="block text-slate-500">{s.why.join(', ')}</span></span>
            <span className="num text-[13px] text-slate-500">{pc(s.confidence)}</span>
          </button></li>
        ))}</ul>
      )}
      {d.matches.length > 0 && <ul className="mt-4 space-y-2">{d.matches.map((m) => <Row key={m.account_id} m={m} />)}</ul>}
      {d.open && <Link to={d.open.to} className="btn-primary mt-3 px-3.5 py-2">{d.open.label}</Link>}
      {d.evidence && <p className="mt-3 text-[13.5px]">Open the record: <EvChip id={d.evidence} /></p>}
      {d.settle && <div className="mt-4 rounded-xl bg-blue-50 p-3.5 text-[14px] text-blue-950 dark:bg-blue-950/40 dark:text-blue-100"><strong className="font-semibold">Next step:</strong> {d.settle}</div>}
      {d.also && d.also.length > 0 && <p className="mt-4 text-[13.5px] text-slate-600 dark:text-slate-300">Or did you mean {d.also.map((a, i) => <span key={a.account_id}>{i > 0 && ' or '}<Link to={`/meet/${a.account_id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">{a.name}</Link></span>)}?</p>}
      {d.checked.length > 0 && <div className="mt-4 text-[13px] text-slate-500"><div className="font-medium">What was checked</div><ul className="mt-1 list-disc space-y-0.5 pl-4">{d.checked.map((c) => <li key={c}>{c}</li>)}</ul></div>}
    </div>
  )
}

export default function Ask() {
  const { search } = useRouter()
  const q = search.get('q') ?? ''
  return (
    <div className="mx-auto max-w-2xl">
      {!q && <div className="mb-4"><h1 className="text-[24px] font-semibold tracking-tight">Who is this?</h1><p className="mt-1 text-[14.5px] text-slate-600 dark:text-slate-300">Type whatever you have, even if it is misspelt. If it is not enough to be sure, you will be told so.</p></div>}
      <AskBox key={q} initial={q} autoFocus={!q} examples={q ? undefined : EXAMPLES} />
      {q && <Result q={q} />}
    </div>
  )
}
