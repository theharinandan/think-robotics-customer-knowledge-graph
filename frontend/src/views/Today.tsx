import { useState } from 'react'
import { ChevronDown, FileText, MessageCircle, Receipt, Truck } from 'lucide-react'
import { AskBox, MessageSheet, PlayBadge } from '../components/field'
import { Empty, ErrorBox, EvList, Loading, cx } from '../components/ui'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr } from '../lib/format'
import { Link } from '../lib/router'
import { pc, type Action, type PlayStat, type Today as TodayData } from '../lib/sales'
import { useUi } from '../lib/ui-store'

const AT_RISK = ['FIX_FIRST', 'DELIVERY']

function ActionCard({ a }: { a: Action }) {
  const [msg, setMsg] = useState(false)
  const [open, setOpen] = useState(false)
  const { toast } = useUi()
  const { can } = useAuth()
  const mark = async (status: string, text: string) => {
    try { await post('/api/today/feedback', { account_id: a.account_id, play: a.play, status, value: status === 'won' ? a.value : undefined }); toast(text); bumpData() } catch (e) { toast((e as Error).message, 'err') }
  }
  const quotable = a.go === 'quote' && a.kind === 'account'
  return (
    <li className="card p-4">
      <div className="flex items-start gap-3">
        <span className="num mt-0.5 w-6 shrink-0 text-[15px] font-semibold text-slate-400">{a.rank}</span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <Link to={a.kind === 'account' ? `/meet/${a.account_id}` : '/leads'} className="text-[15.5px] font-semibold leading-snug hover:text-cobalt">{a.name}</Link>
            {a.working && <span className="text-[12px] font-medium text-cobalt dark:text-blue-300">In progress</span>}
          </div>
          <div className="mt-0.5 text-[13px] text-slate-500">{[a.area, a.city].filter(Boolean).join(', ')}</div>
          <div className="mt-2 flex flex-wrap items-center gap-2"><PlayBadge play={a.play}>{a.play_name}</PlayBadge><span className="text-[14px] font-medium">{a.headline}</span></div>
          <ul className="mt-1.5 space-y-0.5 text-[13.5px] text-slate-600 dark:text-slate-300">{a.why.map((w) => <li key={w}>{w}</li>)}</ul>
          <button onClick={() => setOpen(!open)} aria-expanded={open} className="mt-2 inline-flex flex-wrap items-center gap-1 text-left text-[13px] text-slate-500 hover:text-ink dark:hover:text-slate-200">
            <span className="num font-semibold text-ink dark:text-slate-100">{inr(a.expected)}</span> expected<ChevronDown className={cx('h-3.5 w-3.5 transition', open && 'rotate-180')} />
          </button>
          {open && (
            <div className="mt-2 space-y-2 rounded-lg bg-slate-50 p-3 text-[13px] dark:bg-slate-800/60">
              <p><span className="num">{inr(a.value)}</span> {AT_RISK.includes(a.play) ? 'at risk' : 'order value'} × <span className="num">{pc(a.rate)}</span> {AT_RISK.includes(a.play) ? 'chance of losing it' : 'win rate'}{a.sure < 1 && <> × <span className="num">{pc(a.sure)}</span> sure of the evidence</>} = <span className="num font-semibold">{inr(a.expected)}</span></p>
              {a.evidence.length > 0 && <p className="flex flex-wrap items-center gap-1.5">Proof <EvList ids={a.evidence} /></p>}
              {a.also.length > 0 && <p>Later: {a.also.map((x) => `${x.play_name.toLowerCase()} (${x.headline}, ${inr(x.expected)})`).join('; ')}</p>}
              {can('signals:act') && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {!a.working && <button className="btn" onClick={() => mark('accepted', 'Marked in progress')}>I am on it</button>}
                  {a.play !== 'DELIVERY' && <>
                    <button className="btn" onClick={() => mark('won', 'Won. The win rate has been updated.')}>Won</button>
                    <button className="btn" onClick={() => mark('lost', 'Lost. The win rate has been updated.')}>Lost</button>
                    <button className="btn" onClick={() => mark('dismissed', 'Hidden from your list')}>Not relevant</button>
                  </>}
                </div>
              )}
            </div>
          )}
          <div className="mt-3 flex flex-wrap gap-2">
            {a.open
              ? <><Link to={a.open.to} className="btn-primary px-3.5 py-2"><Truck className="h-4 w-4" />{a.open.label}</Link><button className="btn py-2" onClick={() => setMsg(true)}><MessageCircle className="h-4 w-4" />Message</button></>
              : quotable
              ? <><Link to={`/quotes/new?account=${a.account_id}`} className="btn-primary px-3.5 py-2"><Receipt className="h-4 w-4" />Make quote</Link><button className="btn py-2" onClick={() => setMsg(true)}><MessageCircle className="h-4 w-4" />Message</button></>
              : <button className="btn-primary px-3.5 py-2" onClick={() => setMsg(true)}><MessageCircle className="h-4 w-4" />Message</button>}
            {a.kind === 'account' && <Link to={`/meet/${a.account_id}`} className="btn py-2"><FileText className="h-4 w-4" />Brief</Link>}
          </div>
        </div>
      </div>
      <MessageSheet open={msg} onClose={() => setMsg(false)} name={a.name} message={a.message} />
    </li>
  )
}

function Plays({ plays, on, set, weight }: { plays: PlayStat[]; on: string | null; set: (p: string | null) => void; weight: number }) {
  return (
    <div className="card p-4">
      <h2 className="text-[14px] font-semibold">Where the money is</h2>
      <ul className="mt-2 -mx-2">
        {plays.map((p) => (
          <li key={p.play}>
            <button onClick={() => set(on === p.play ? null : p.play)} aria-pressed={on === p.play} title={p.about}
              className={cx('flex w-full items-baseline gap-2 rounded-lg px-2 py-2 text-left text-[13.5px]', on === p.play ? 'bg-blue-50 dark:bg-blue-950/50' : 'hover:bg-slate-50 dark:hover:bg-slate-800/60')}>
              <span className="min-w-0 flex-1">{p.name} <span className="num text-slate-400">{p.count}</span></span>
              <span className="num shrink-0 font-medium">{inr(p.expected)}</span>
              <span className="num w-10 shrink-0 text-right text-[12px] text-slate-500">{pc(p.rate)}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[12px] leading-relaxed text-slate-500">The last column is the win rate used for ranking. It starts as our own estimate, worth {weight} past deals, and moves each time you mark one Won or Lost.</p>
    </div>
  )
}

export default function Today() {
  const { data, error } = useApi<TodayData>('/api/today')
  const { me } = useAuth()
  const [play, setPlay] = useState<string | null>(null)
  const [all, setAll] = useState(false)
  if (error) return <ErrorBox error={error} />
  if (!data) return <Loading label="Ranking today's actions" />
  const rows = data.items.filter((i) => !play || i.play === play)
  const shown = all || play ? rows : rows.slice(0, 10)
  return (
    <div>
      <div className="mb-4 max-w-2xl"><AskBox /></div>
      <div className="mb-4">
        <h1 className="text-[24px] font-semibold leading-tight tracking-tight">Do these {Math.min(10, data.items.length)} first</h1>
        <p className="mt-1 text-[14.5px] text-slate-600 dark:text-slate-300">
          After allowing for deals we lose, they are worth about <strong className="num font-semibold text-ink dark:text-slate-100">{inr(data.summary.expected_top10)}</strong>{data.territory ? ` in ${data.territory.join(', ')}` : ''}.
          {data.summary.stuck > 0 && <> {data.summary.stuck} customer{data.summary.stuck > 1 ? 's have' : ' has'} a critical problem open: fix it before selling.</>}
        </p>
        <p className="mt-1 text-[12.5px] text-slate-500">Demo data as of {fmtDate(data.as_of)}. One action per customer{me?.user.territory_scoped ? ', your territory only' : ''}.</p>
      </div>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div>
          {play && <button className="btn mb-3" onClick={() => setPlay(null)}>Show every kind of action</button>}
          {shown.length ? <ol className="space-y-3">{shown.map((a) => <ActionCard key={a.id} a={a} />)}</ol> : <Empty>Nothing left on the list. Every action is done or hidden.</Empty>}
          {!all && !play && rows.length > 10 && <button className="btn mt-3 w-full justify-center py-2.5" onClick={() => setAll(true)}>Show the other {rows.length - 10}</button>}
        </div>
        <aside className="space-y-4 lg:sticky lg:top-18 lg:self-start"><Plays plays={data.plays} on={play} set={(p) => { setPlay(p); window.scrollTo({ top: 0 }) }} weight={data.prior_weight} /></aside>
      </div>
    </div>
  )
}
