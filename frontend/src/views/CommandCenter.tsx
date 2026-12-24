import type { ReactNode } from 'react'
import { ArrowRight, BadgeCheck, Briefcase, Database, FlaskConical, IndianRupee, Map, Network, ShieldAlert, ShieldCheck, Target, Zap } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useApi, type Signal } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate } from '../lib/format'
import { inr, inrAxis, pct } from '../lib/format'
import { Link } from '../lib/router'
import { Badge, Card, CHART_GRID, CHART_INK, ErrorBox, EvList, Kpi, Loading, OriginBadge, PageHeader, ScoreBar, UrgencyBadge } from '../components/ui'

interface Dash {
  kpis: { accounts: number; prospects: number; lifetime_revenue: number; open_pipeline: number; raw_records: number; gstin_branches: number; open_critical: number; signals: number }
  trust: { resolution_trust_score: number; pairwise_precision: number; pairwise_recall: number; pairwise_f1: number; cluster_purity: number; over_merged_clusters: number; pending_review_pairs: number; flagged_invalid_gstins: number; auto_merged_pairs: number }
  priority_signals: Signal[]
  hub_revenue: { region: string; revenue: number; accounts: number }[]
  vertical_revenue: { vertical: string; revenue: number }[]
  ingestion?: { batches: { id: number; source: string; channel: string; filename: string | null; status: string; accepted: number; rejected: number; created_at: string }[]; webhook_failures: number; origins: Record<string, number> }
  data_quality?: { invalid_gstins: number; pending_review: number; unresolved_fragments: number; conflicting_fields: number }
  quick_launch: { top_account: { account_id: number; name: string } | null; multi_state_account: { account_id: number; name: string; branches: number } | null; territory_example: string }
}

function QuickCard({ to, icon, title, text }: { to: string; icon: ReactNode; title: string; text: string }) {
  return (
    <Link to={to} className="group card flex flex-col gap-2 p-4 transition hover:-translate-y-px hover:border-blue-200 hover:shadow-md">
      <div className="flex items-center justify-between"><span className="grid h-8 w-8 place-items-center rounded-lg bg-blue-50 text-cobalt dark:bg-blue-950/60">{icon}</span><ArrowRight className="h-4 w-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-cobalt" /></div>
      <div className="text-[13.5px] font-semibold">{title}</div>
      <p className="text-[12.5px] leading-snug text-slate-500 dark:text-slate-400">{text}</p>
    </Link>
  )
}

export default function CommandCenter() {
  const { data, error, loading } = useApi<Dash>('/api/dashboard')
  const { can } = useAuth()
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading />
  if (!data) return null
  const { kpis, trust, quick_launch: q } = data
  const maxVert = Math.max(...data.vertical_revenue.map((v) => v.revenue), 1)
  return (
    <div>
      <PageHeader eyebrow="Precision Robotics Intelligence Studio" title="Command Center"
        subtitle={<>One trusted customer graph for Think Robotics: <span className="num">{kpis.raw_records}</span> source records resolved into <span className="num">{kpis.accounts}</span> golden accounts with field-level provenance.</>} />
      {data.ingestion && Object.keys(data.ingestion.origins).every((o) => o === 'synthetic') && (
        <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[12.5px] text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          Every record shown is synthetic demonstration data. Revenue, invoices and customers here are not real Think Robotics business facts. Import real files or connect a source to replace them.
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Golden Accounts" value={kpis.accounts} hint={<><span className="num">{kpis.prospects}</span> net-new prospects</>} icon={<Database className="h-4 w-4" />} />
        <Kpi label="Lifetime Revenue" value={inr(kpis.lifetime_revenue)} hint="ERP GST invoices" icon={<IndianRupee className="h-4 w-4" />} />
        <Kpi label="Open Pipeline" value={inr(kpis.open_pipeline)} hint="Signals + open RFQs" tone="cobalt" icon={<Target className="h-4 w-4" />} />
        <Kpi label="GSTIN Branches" value={kpis.gstin_branches} hint="Mod-36 verified" tone="verified" icon={<BadgeCheck className="h-4 w-4" />} />
        <Kpi label="Next-Need Signals" value={kpis.signals} hint="Evidence-backed" icon={<Zap className="h-4 w-4" />} />
        <Kpi label="Critical Tickets" value={kpis.open_critical} hint="Gate upsells" tone={kpis.open_critical ? 'alert' : 'verified'} icon={<ShieldAlert className="h-4 w-4" />} />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1.05fr_1.6fr]">
        <Card title="Resolution Trust Score" eyebrow="Ground-truth evaluated" action={<Link to="/resolution" className="text-[12px] font-medium text-cobalt hover:underline">Audit →</Link>}>
          <div className="flex items-center gap-5">
            <div className="relative grid h-28 w-28 shrink-0 place-items-center rounded-full" style={{ background: `conic-gradient(#059669 ${trust.resolution_trust_score * 3.6}deg, #E2E8F0 0deg)` }}>
              <div className="grid h-[92px] w-[92px] place-items-center rounded-full bg-white dark:bg-slate-900">
                <div className="text-center"><div className="num text-[24px] font-semibold leading-none">{trust.resolution_trust_score}</div><div className="mt-0.5 text-[10px] uppercase tracking-wider text-slate-500">of 100</div></div>
              </div>
            </div>
            <div className="flex-1 space-y-2.5">
              {[['Pairwise Precision', trust.pairwise_precision], ['Pairwise Recall', trust.pairwise_recall], ['Pairwise F1', trust.pairwise_f1], ['Cluster Purity', trust.cluster_purity]].map(([k, v]) => (
                <div key={k as string}>
                  <div className="mb-1 flex justify-between text-[12px]"><span className="text-slate-500">{k}</span><span className="num font-medium">{pct(v as number)}</span></div>
                  <ScoreBar value={(v as number) * 100} tone="verified" />
                </div>
              ))}
            </div>
          </div>
          <div className="mt-4 grid grid-cols-3 gap-2 border-t border-hairline pt-3 dark:border-slate-800">
            <div className="rounded-lg bg-emerald-50 px-3 py-2 dark:bg-emerald-950/40"><div className="num text-[20px] font-semibold text-verified">{trust.over_merged_clusters}</div><div className="text-[11px] text-emerald-800 dark:text-emerald-300">Over-merged clusters</div></div>
            <div className="rounded-lg bg-amber-50 px-3 py-2 dark:bg-amber-950/40"><div className="num text-[20px] font-semibold text-review">{trust.pending_review_pairs}</div><div className="text-[11px] text-amber-800 dark:text-amber-300">Pending review</div></div>
            <div className="rounded-lg bg-red-50 px-3 py-2 dark:bg-red-950/40"><div className="num text-[20px] font-semibold text-alert">{trust.flagged_invalid_gstins}</div><div className="text-[11px] text-red-800 dark:text-red-300">GSTINs quarantined</div></div>
          </div>
        </Card>

        <Card title="Regional Hub Revenue" eyebrow="Lifetime ₹ by corridor" action={<Link to="/territory" className="text-[12px] font-medium text-cobalt hover:underline">Territory →</Link>}>
          <div className="h-[260px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.hub_revenue} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
                <CartesianGrid vertical={false} stroke={CHART_GRID} strokeDasharray="3 3" />
                <XAxis dataKey="region" tick={{ fontSize: 12, fill: CHART_INK }} axisLine={false} tickLine={false} />
                <YAxis yAxisId="rev" tickFormatter={inrAxis} tick={{ fontSize: 11, fill: CHART_INK }} axisLine={false} tickLine={false} width={48} />
                <Tooltip cursor={{ fill: 'rgba(29,78,216,0.06)' }} formatter={(v) => [inr(Number(v)), 'Revenue']} contentStyle={{ borderRadius: 8, border: '1px solid #E2E8F0', fontSize: 12 }} />
                <Bar yAxisId="rev" dataKey="revenue" fill="#1D4ED8" radius={[6, 6, 0, 0]} maxBarSize={56} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-2 flex flex-wrap gap-2">{data.hub_revenue.map((h) => <Badge key={h.region}>{h.region} · <span className="num">{h.accounts}</span> accts</Badge>)}</div>
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Card title="Priority Next-Need Signals" eyebrow="Ranked by urgency × confidence × value" action={<Link to="/signals" className="text-[12px] font-medium text-cobalt hover:underline">All signals →</Link>} bodyClass="p-0">
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {data.priority_signals.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2"><Link to={`/briefs/${s.account_id}`} className="text-[13px] font-semibold hover:text-cobalt">{s.account_name}</Link><Badge tone="cobalt">{s.title}</Badge>{s.gate && <Badge tone="alert">{s.gate}</Badge>}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[12px] text-slate-500"><span className="truncate">{s.recommended.map((r) => r.name.split(' (')[0]).join(' + ')}</span><EvList ids={s.trigger_evidence} max={3} /></div>
                </div>
                <div className="flex items-center gap-3"><UrgencyBadge urgency={s.urgency} /><span className="num w-20 text-right text-[13px] font-semibold">{inr(s.est_value)}</span></div>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Revenue by Vertical" eyebrow="Industry mix">
          <ul className="space-y-3">
            {data.vertical_revenue.map((v) => (
              <li key={v.vertical}>
                <div className="mb-1 flex justify-between gap-2 text-[12.5px]"><span className="truncate">{v.vertical}</span><span className="num shrink-0 whitespace-nowrap text-slate-600 dark:text-slate-300">{inr(v.revenue)}</span></div>
                <ScoreBar value={v.revenue} max={maxVert} />
              </li>
            ))}
          </ul>
        </Card>
      </div>

      {data.ingestion && data.data_quality && (
        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          <Card title="Data sources" eyebrow="Where the records came from" action={can('records:import') && <Link to="/imports" className="text-[12px] text-cobalt">Import history →</Link>}>
            <div className="flex flex-wrap gap-2">{Object.entries(data.ingestion.origins).map(([o, n]) => <span key={o} className="inline-flex items-center gap-1.5"><OriginBadge origin={o} /><span className="num text-[12.5px]">{n}</span></span>)}</div>
            {data.ingestion.webhook_failures > 0 && <div className="mt-2 text-[12px] text-alert">{data.ingestion.webhook_failures} webhook events failed processing. Check Integrations.</div>}
            {data.ingestion.batches.length > 0 && (
              <ul className="mt-3 divide-y divide-slate-100 text-[12px] dark:divide-slate-800">{data.ingestion.batches.map((b) => (
                <li key={b.id} className="flex flex-wrap items-center gap-2 py-1.5">
                  <span className="num text-slate-400">#{b.id}</span><Badge>{b.channel}</Badge><span className="min-w-0 flex-1 truncate">{b.filename ?? b.source}</span>
                  <Badge tone={b.status === 'committed' ? 'verified' : b.status === 'rolled_back' ? 'slate' : 'review'}>{b.status.replace('_', ' ')}</Badge>
                  <span className="num text-slate-500">{b.accepted} ok{b.rejected ? ` · ${b.rejected} rejected` : ''}</span><span className="num text-slate-400">{fmtDate(b.created_at)}</span>
                </li>
              ))}</ul>
            )}
            {data.ingestion.batches.length === 0 && <p className="mt-3 text-[12px] text-slate-500">No files, connectors or webhooks have delivered data yet.</p>}
          </Card>
          <Card title="Data quality" eyebrow="Needs attention">
            <div className="grid grid-cols-2 gap-3">
              <Link to="/resolution" className="rounded-lg border border-hairline p-3 hover:border-blue-200 dark:border-slate-800"><div className="eyebrow">Pairs awaiting review</div><div className="num mt-1 text-[20px] font-semibold text-review">{data.data_quality.pending_review}</div></Link>
              <Link to="/resolution" className="rounded-lg border border-hairline p-3 hover:border-blue-200 dark:border-slate-800"><div className="eyebrow">Quarantined GSTINs</div><div className="num mt-1 text-[20px] font-semibold text-alert">{data.data_quality.invalid_gstins}</div></Link>
              <div className="rounded-lg border border-hairline p-3 dark:border-slate-800"><div className="eyebrow">Fields where sources disagree</div><div className="num mt-1 text-[20px] font-semibold">{data.data_quality.conflicting_fields}</div></div>
              <div className="rounded-lg border border-hairline p-3 dark:border-slate-800"><div className="eyebrow">Unlinked fragments</div><div className="num mt-1 text-[20px] font-semibold">{data.data_quality.unresolved_fragments}</div></div>
            </div>
          </Card>
        </div>
      )}

      <div className="mt-6">
        <div className="eyebrow mb-2">Quick launch</div>
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
          {q.multi_state_account && <QuickCard to={`/briefs/${q.multi_state_account.account_id}`} icon={<Briefcase className="h-4 w-4" />} title={`Brief: ${q.multi_state_account.name}`} text={`${q.multi_state_account.branches} state GSTIN branches resolved under one PAN, with support friction surfaced before upsell.`} />}
          {q.top_account && <QuickCard to={`/graph?account=${q.top_account.account_id}`} icon={<Network className="h-4 w-4" />} title="Explore the Ego-Graph" text="Branches, contacts, categories, tickets, public triggers and Next-Need nodes in one interactive canvas." />}
          <QuickCard to={`/territory?q=${encodeURIComponent(q.territory_example)}`} icon={<Map className="h-4 w-4" />} title="Run a Territory Query" text={`“${q.territory_example}” becomes editable filters over full-text search.`} />
          {can('records:import') && <QuickCard to="/ingest" icon={<FlaskConical className="h-4 w-4" />} title="Live Ingestion Sandbox" text="Push new records and watch validation, resolution, graph mutation and signal firing live." />}
        </div>
      </div>
      <div className="mt-4 flex items-center gap-2 text-[12px] text-slate-500"><ShieldCheck className="h-3.5 w-3.5 text-verified" />Auto-merged pairs: <span className="num">{trust.auto_merged_pairs}</span> · thresholds are calibrated in System Settings</div>
    </div>
  )
}
