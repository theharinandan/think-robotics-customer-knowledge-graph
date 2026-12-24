import { useMemo, useState } from 'react'
import { ArrowUpRight, Check, Cpu, Eye, GraduationCap, Plane, RotateCcw, ShieldAlert, ThumbsDown, Trophy, X } from 'lucide-react'
import { bumpData, post, useApi, type Signal } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useUi } from '../lib/ui-store'
import { fmtDate, inr } from '../lib/format'
import { Link } from '../lib/router'
import { Badge, ErrorBox, EvList, Kpi, Loading, Modal, PageHeader, ScoreBar, UrgencyBadge, cx } from '../components/ui'

interface Resp {
  signals: Signal[]; summary: { total: number; pipeline_value: number; immediate: number; gated: number; by_rule: Record<string, number> }
  outcomes?: Record<string, { count: number; value: number }>
}
type FbStatus = 'accepted' | 'dismissed' | 'won' | 'lost' | 'reopened'
const FB_META: Record<string, { label: string; tone: 'cobalt' | 'slate' | 'verified' | 'alert' }> = {
  accepted: { label: 'Accepted · in progress', tone: 'cobalt' }, dismissed: { label: 'Dismissed', tone: 'slate' },
  won: { label: 'Won', tone: 'verified' }, lost: { label: 'Lost', tone: 'alert' }, reopened: { label: 'Reopened', tone: 'slate' },
}

const RULE_META: Record<string, { icon: typeof Cpu; tone: string; text: string }> = {
  PROTOTYPE_TO_PRODUCTION: { icon: Cpu, tone: 'text-cobalt bg-blue-50 dark:bg-blue-950/60', text: 'Bought Orin Nano Super dev kits + recent hiring/funding → Orin NX / AGX production modules + PCB Stack' },
  PERCEPTION_STACK: { icon: Eye, tone: 'text-violet-700 bg-violet-50 dark:bg-violet-950/60', text: 'Jetson compute or Cobot without vision/ranging → Arducam Stereo + Industrial LiDAR' },
  DRONE_FLEET_SCALING: { icon: Plane, tone: 'text-teal-700 bg-teal-50 dark:bg-teal-950/60', text: 'Repeat motor-pack / survey-drone orders → Bulk Sourcing + Industrial 3D Printing' },
  LAB_TURNKEY_EXPANSION: { icon: GraduationCap, tone: 'text-amber-700 bg-amber-50 dark:bg-amber-950/60', text: 'University/R&D grant or STEAM lab launch → Build Box Turnkey Kits + YIHUA Soldering' },
}

export default function Signals() {
  const [showClosed, setShowClosed] = useState(false)
  const { data, error, loading } = useApi<Resp>(`/api/signals/next-need${showClosed ? '?include_dismissed=true' : ''}`)
  const { can } = useAuth()
  const { toast } = useUi()
  const [rule, setRule] = useState<string>('ALL')
  const [urg, setUrg] = useState<string>('ALL')
  const [act, setAct] = useState<{ s: Signal; status: FbStatus } | null>(null)
  const [note, setNote] = useState('')
  const [value, setValue] = useState('')
  const canAct = can('signals:act')
  const openAct = (s: Signal, status: FbStatus) => { setAct({ s, status }); setNote(''); setValue(status === 'won' ? String(Math.round(s.est_value)) : '') }
  const submit = async () => {
    if (!act) return
    try {
      await post('/api/signals/feedback', { account_id: act.s.account_id, rule: act.s.rule, status: act.status, note: note.trim() || null,
        outcome_value: act.status === 'won' && value ? Number(value) : null })
      toast(`Signal marked ${FB_META[act.status].label.toLowerCase()}`); setAct(null); bumpData()
    } catch (e) { toast((e as Error).message, 'err') }
  }
  const list = useMemo(() => (data?.signals ?? []).filter((s) => (rule === 'ALL' || s.rule === rule) && (urg === 'ALL' || s.urgency.startsWith(urg))), [data, rule, urg])
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading label="Evaluating signal rules" />
  if (!data) return null
  return (
    <div>
      <PageHeader eyebrow="Workflow 4" title="Next-Need Signals" subtitle="Rule-based inferences over purchase history, public triggers and support state, each with the evidence that fired it. They are prompts for a conversation, not guaranteed predictions. Any account with an unresolved Critical ticket is gated as “Resolve Support First”." />
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Kpi label="Active Signals" value={data.summary.total} />
        <Kpi label="Signal Pipeline" value={inr(data.summary.pipeline_value)} tone="cobalt" />
        <Kpi label="Immediate (0-30d)" value={data.summary.immediate} tone="alert" />
        <Kpi label="Support-Gated" value={data.summary.gated} tone="review" hint="Resolve Support First" />
      </div>
      {data.outcomes && Object.keys(data.outcomes).length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px] text-slate-500">
          <span className="eyebrow">Tracked outcomes</span>
          {Object.entries(data.outcomes).map(([k, o]) => <Badge key={k} tone={FB_META[k]?.tone ?? 'slate'}>{FB_META[k]?.label ?? k}: {o.count}{k === 'won' && o.value ? ` · ${inr(o.value)}` : ''}</Badge>)}
        </div>
      )}
      <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {Object.entries(RULE_META).map(([k, m]) => {
          const Icon = m.icon
          const title = data.signals.find((s) => s.rule === k)?.title ?? k
          const on = rule === k
          return (
            <button key={k} onClick={() => setRule(on ? 'ALL' : k)} className={cx('card p-3.5 text-left transition hover:border-blue-200', on && 'border-cobalt ring-2 ring-cobalt/15')}>
              <div className="flex items-center gap-2"><span className={cx('grid h-7 w-7 place-items-center rounded-lg', m.tone)}><Icon className="h-3.5 w-3.5" /></span><span className="text-[13px] font-semibold">{title}</span><span className="num ml-auto text-[13px] text-slate-500">{data.signals.filter((s) => s.rule === k).length}</span></div>
              <p className="mt-2 text-[11.5px] leading-snug text-slate-500 dark:text-slate-400">{m.text}</p>
            </button>
          )
        })}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-1.5">
        <span className="eyebrow mr-1">Urgency</span>
        {['ALL', 'Immediate', 'Near-Term', 'Quarterly'].map((u) => <button key={u} onClick={() => setUrg(u)} className={cx('rounded-full border px-2.5 py-0.5 text-[12px]', urg === u ? 'border-ink bg-ink text-white dark:border-blue-600 dark:bg-blue-600' : 'border-hairline text-slate-600 dark:border-slate-700 dark:text-slate-400')}>{u === 'ALL' ? 'All' : u}</button>)}
        <label className="ml-3 inline-flex items-center gap-1.5 text-[12px] text-slate-500"><input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} />Show dismissed and lost</label>
        <span className="num ml-auto text-[12px] text-slate-400">{list.length} shown</span>
      </div>
      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        {list.map((s) => {
          const m = RULE_META[s.rule]
          const Icon = m?.icon ?? Cpu
          return (
            <article key={s.id} className={cx('card p-4', s.gate && 'border-red-200 dark:border-red-900')}>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <Link to={`/briefs/${s.account_id}`} className="text-[14px] font-semibold hover:text-cobalt">{s.account_name}</Link>
                  <div className="text-[12px] text-slate-500">{s.vertical} · {s.region} · health <span className="num">{s.health}</span></div>
                </div>
                <div className="text-right"><div className="num text-[17px] font-semibold">{inr(s.est_value)}</div><div className="text-[10.5px] uppercase tracking-wide text-slate-400">est. deal</div></div>
              </div>
              <div className="mt-2.5 flex flex-wrap items-center gap-1.5"><span className={cx('inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11.5px] font-medium', m?.tone)}><Icon className="h-3 w-3" />{s.title}</span><UrgencyBadge urgency={s.urgency} />{s.gate && <Badge tone="alert"><ShieldAlert className="h-3 w-3" />{s.gate}</Badge>}
                {s.feedback && <Badge tone={FB_META[s.feedback.status]?.tone ?? 'slate'} className="ml-auto">{FB_META[s.feedback.status]?.label ?? s.feedback.status}{s.feedback.outcome_value ? ` · ${inr(s.feedback.outcome_value)}` : ''}</Badge>}</div>
              {s.feedback && <div className="mt-1 text-[11.5px] text-slate-500">{s.feedback.by ?? 'someone'} · {fmtDate(s.feedback.at)}{s.feedback.note ? ` · “${s.feedback.note}”` : ''}</div>}
              <p className="mt-2 text-[12.5px] leading-relaxed text-slate-700 dark:text-slate-300">{s.rationale}</p>
              {s.gate && <div className="mt-2 rounded-lg bg-red-50 px-2.5 py-1.5 text-[12px] text-red-800 dark:bg-red-950/40 dark:text-red-300">Blocked by: {s.gate_detail} <EvList ids={s.gate_evidence} /></div>}
              <div className="mt-3 flex flex-wrap gap-1.5">{s.recommended.map((r) => <span key={r.sku} className="rounded-lg border border-hairline px-2 py-1 text-[11.5px] dark:border-slate-700"><span className="num block text-[10px] text-slate-400">{r.sku}</span>{r.name.split(' (')[0]} <span className="num text-slate-500">· {inr(r.unit_price)}</span></span>)}</div>
              <div className="mt-3 flex flex-wrap items-center gap-3 border-t border-hairline pt-3 dark:border-slate-800">
                <span className="text-[11.5px] text-slate-500">Trigger evidence</span><EvList ids={s.trigger_evidence} max={5} />
                <div className="ml-auto flex items-center gap-2"><span className="text-[11.5px] text-slate-500">Confidence</span><ScoreBar value={s.confidence * 100} className="w-16" tone={s.confidence >= 0.8 ? 'verified' : 'cobalt'} /><span className="num text-[12px]">{Math.round(s.confidence * 100)}%</span>
                  <Link to={`/briefs/${s.account_id}`} className="text-cobalt" title="Open Account Brief"><ArrowUpRight className="h-4 w-4" /></Link></div>
              </div>
              {s.inference && <p className="mt-2 text-[11px] italic text-slate-400">{s.inference}</p>}
              {canAct && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {(!s.feedback || ['dismissed', 'lost', 'reopened'].includes(s.feedback.status)) && <button className="btn px-2 py-1 text-[12px]" onClick={() => openAct(s, 'accepted')}><Check className="h-3 w-3" />Accept</button>}
                  {s.feedback?.status === 'accepted' && <><button className="btn px-2 py-1 text-[12px]" onClick={() => openAct(s, 'won')}><Trophy className="h-3 w-3" />Won</button><button className="btn px-2 py-1 text-[12px]" onClick={() => openAct(s, 'lost')}><ThumbsDown className="h-3 w-3" />Lost</button></>}
                  {(!s.feedback || s.feedback.status === 'reopened') && <button className="btn px-2 py-1 text-[12px]" onClick={() => openAct(s, 'dismissed')}><X className="h-3 w-3" />Dismiss</button>}
                  {s.feedback && s.feedback.status !== 'reopened' && <button className="btn px-2 py-1 text-[12px]" onClick={() => openAct(s, 'reopened')}><RotateCcw className="h-3 w-3" />Reopen</button>}
                </div>
              )}
            </article>
          )
        })}
      </div>
      <Modal open={!!act} title={act ? `${FB_META[act.status].label.split(' ·')[0]}: ${act.s.title}` : ''} onClose={() => setAct(null)}
        footer={<><button className="btn" onClick={() => setAct(null)}>Cancel</button><button className="btn-primary" onClick={submit}>Save</button></>}>
        {act && <div className="space-y-3">
          <div className="text-[13px] text-slate-600 dark:text-slate-300">{act.s.account_name}</div>
          {act.status === 'won' && <label className="block"><span className="mb-1 block text-[12px] text-slate-500">Actual order value (₹)</span><input className="input" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value.replace(/[^\d.]/g, ''))} /></label>}
          <label className="block"><span className="mb-1 block text-[12px] text-slate-500">Note {act.status === 'dismissed' || act.status === 'lost' ? '(why? this helps tune the rules)' : '(optional)'}</span><textarea className="input min-h-[64px]" value={note} onChange={(e) => setNote(e.target.value)} /></label>
        </div>}
      </Modal>
    </div>
  )
}
