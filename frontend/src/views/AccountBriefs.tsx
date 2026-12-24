import { useMemo, useState } from 'react'
import { AlertOctagon, ClipboardCopy, Download, FileText, Mail, Network, Pencil, Phone, Printer, Search, Sparkles, Undo2, UserRound, Wand2 } from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api, bumpData, del, downloadFrom, post, useApi, type Brief, type PrepItem } from '../lib/api'
import { useAuth } from '../lib/auth'
import { daysAgo, downloadText, fmtDate, inr, inrAxis } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import {
  Badge, Card, CHART_GRID, CHART_INK, ConfirmDialog, Empty, ErrorBox, EvList, GstinPill, HealthRing, HonestyBadge, Loading, Modal, OriginBadge, PageHeader,
  ScoreBar, SeverityBadge, SourceTag, UrgencyBadge, cx,
} from '../components/ui'

interface AccRow { account_id: number; kind: string; name: string; vertical: string; region: string; city: string; area: string; pin: string; lifetime_revenue: number; health: number; open_critical: number; open_high: number; branches: number; last_order_date: string | null }

function Picker() {
  const { data, error } = useApi<{ accounts: AccRow[] }>('/api/accounts?kind=account')
  const [q, setQ] = useState('')
  const rows = useMemo(() => (data?.accounts ?? []).filter((a) => `${a.name} ${a.vertical} ${a.region} ${a.area}`.toLowerCase().includes(q.toLowerCase())).sort((a, b) => b.lifetime_revenue - a.lifetime_revenue), [data, q])
  if (error) return <ErrorBox error={error} />
  return (
    <div>
      <PageHeader eyebrow="Workflow 1" title="Account Briefs" subtitle="Pick a golden account for an evidence-cited meeting brief: trust strip, spend timeline, support friction, stakeholders and deterministic meeting prep." />
      <Card bodyClass="p-0">
        <div className="flex items-center gap-2 border-b border-hairline px-4 py-2.5 dark:border-slate-800"><Search className="h-4 w-4 text-slate-400" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name, vertical, hub…" className="h-8 flex-1 bg-transparent text-[13px] outline-none" /><span className="num text-[12px] text-slate-400">{rows.length}</span></div>
        {!data ? <div className="px-4"><Loading /></div> : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr><th className="table-head">Account</th><th className="table-head">Vertical</th><th className="table-head">Hub</th><th className="table-head text-right">Revenue</th><th className="table-head">Health</th><th className="table-head">Branches</th><th className="table-head">Friction</th></tr></thead>
              <tbody>{rows.map((a) => (
                <tr key={a.account_id} className="hover:bg-slate-50/70 dark:hover:bg-slate-900">
                  <td className="table-cell"><Link to={`/briefs/${a.account_id}`} className="font-medium hover:text-cobalt">{a.name}</Link></td>
                  <td className="table-cell text-slate-600 dark:text-slate-400">{a.vertical}</td>
                  <td className="table-cell text-slate-600 dark:text-slate-400">{a.area}, {a.city} <span className="num text-slate-400">{a.pin}</span></td>
                  <td className="table-cell num text-right">{inr(a.lifetime_revenue)}</td>
                  <td className="table-cell"><div className="flex items-center gap-2"><ScoreBar value={a.health} tone={a.health >= 75 ? 'verified' : a.health >= 50 ? 'review' : 'alert'} className="w-16" /><span className="num text-[12px]">{a.health}</span></div></td>
                  <td className="table-cell num">{a.branches}</td>
                  <td className="table-cell">{a.open_critical ? <Badge tone="alert">Critical open</Badge> : a.open_high ? <Badge tone="review">High open</Badge> : <span className="text-[12px] text-slate-400">—</span>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}

function PrepList({ items, numbered }: { items: PrepItem[]; numbered?: boolean }) {
  return (
    <ol className="space-y-2">
      {items.map((it, i) => (
        <li key={i} className="flex gap-2 text-[13px] leading-relaxed">
          <span className={cx('mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-[10.5px] font-semibold', numbered ? 'bg-blue-50 text-cobalt dark:bg-blue-950' : 'bg-slate-100 text-slate-500 dark:bg-slate-800')}>{numbered ? i + 1 : '•'}</span>
          <span>{it.text} <EvList ids={it.evidence} max={4} /></span>
        </li>
      ))}
    </ol>
  )
}

const EDITABLE: { field: string; label: string }[] = [
  { field: 'name', label: 'Display name' }, { field: 'legal_name', label: 'Legal name' }, { field: 'vertical', label: 'Vertical' },
  { field: 'city', label: 'City' }, { field: 'area', label: 'Area / hub' }, { field: 'pin', label: 'PIN code' }, { field: 'state_code', label: 'State code' },
  { field: 'phone', label: 'Primary phone' }, { field: 'website', label: 'Website' }, { field: 'domain', label: 'Corporate e-mail domain' },
]

function CorrectionModal({ accountId, open, onClose }: { accountId: number; open: boolean; onClose: () => void }) {
  const { toast } = useUi()
  const [field, setField] = useState('legal_name')
  const [value, setValue] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    try { await post(`/api/accounts/${accountId}/overrides`, { field, value: value.trim() || null, reason: reason.trim() }); toast('Correction saved; source records are unchanged'); bumpData(); onClose(); setValue(''); setReason('') }
    catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  return (
    <Modal open={open} title="Correct a golden-record field" onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" disabled={busy || reason.trim().length < 3} onClick={save}>Save correction</button></>}>
      <div className="space-y-3">
        <p className="text-[12.5px] text-slate-500">A correction wins over every source for this field. The source records are not edited, the previous value is kept in the lineage, and the change can be revoked.</p>
        <label className="block"><span className="mb-1 block text-[12px] text-slate-500">Field</span>
          <select className="input" value={field} onChange={(e) => setField(e.target.value)}>{EDITABLE.map((f) => <option key={f.field} value={f.field}>{f.label}</option>)}</select></label>
        <label className="block"><span className="mb-1 block text-[12px] text-slate-500">Correct value</span><input className="input" value={value} maxLength={500} onChange={(e) => setValue(e.target.value)} /></label>
        <label className="block"><span className="mb-1 block text-[12px] text-slate-500">Reason (kept in the audit log)</span><textarea className="input min-h-[64px]" value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      </div>
    </Modal>
  )
}

function SpendChart({ data }: { data: Brief }) {
  const [grain, setGrain] = useState<'quarter' | 'month' | 'year'>('quarter')
  const series = grain === 'quarter' ? data.quarterly_spend.map((q) => ({ k: q.quarter, amount: q.amount }))
    : grain === 'month' ? (data.monthly_spend ?? []).map((m) => ({ k: m.month, amount: m.amount }))
    : (data.yearly_spend ?? []).map((y) => ({ k: y.year, amount: y.amount }))
  return (
    <>
      <div className="mb-2 flex justify-end gap-1">{(['month', 'quarter', 'year'] as const).map((g) => (
        <button key={g} onClick={() => setGrain(g)} className={cx('rounded-full border px-2 py-0.5 text-[11.5px]', grain === g ? 'border-ink bg-ink text-white dark:border-blue-600 dark:bg-blue-600' : 'border-hairline text-slate-500 dark:border-slate-700')}>{g === 'month' ? 'Monthly' : g === 'quarter' ? 'Quarterly' : 'Yearly'}</button>
      ))}</div>
      <div className="h-[220px]">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={series} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
            <defs><linearGradient id="spend" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#1D4ED8" stopOpacity={0.25} /><stop offset="100%" stopColor="#1D4ED8" stopOpacity={0} /></linearGradient></defs>
            <CartesianGrid vertical={false} stroke={CHART_GRID} strokeDasharray="3 3" />
            <XAxis dataKey="k" tick={{ fontSize: 11, fill: CHART_INK }} axisLine={false} tickLine={false} />
            <YAxis yAxisId="spend" tickFormatter={inrAxis} tick={{ fontSize: 11, fill: CHART_INK }} axisLine={false} tickLine={false} width={46} />
            <Tooltip formatter={(v) => [inr(Number(v)), 'Spend']} contentStyle={{ borderRadius: 8, border: '1px solid #E2E8F0', fontSize: 12 }} />
            <Area yAxisId="spend" type="monotone" dataKey="amount" stroke="#1D4ED8" strokeWidth={2} fill="url(#spend)" />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </>
  )
}

function Detail({ id }: { id: number }) {
  const { data, error, loading, setData } = useApi<Brief>(`/api/briefs/${id}`)
  const { toast, openDrawer } = useUi()
  const { navigate } = useRouter()
  const [enhancing, setEnhancing] = useState(false)
  const [correcting, setCorrecting] = useState(false)
  const [revoking, setRevoking] = useState<number | null>(null)
  const { can } = useAuth()
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading label="Composing account brief" />
  if (!data) return null
  const a = data.account
  const prep = data.meeting_prep
  const copy = async () => {
    try { await navigator.clipboard.writeText(data.markdown); toast('Markdown brief copied to clipboard') } catch { downloadText(`account-${a.account_id}-brief.md`, data.markdown, 'text/markdown'); toast('Clipboard blocked — downloaded .md instead', 'warn') }
  }
  const enhance = async () => {
    setEnhancing(true)
    try { const r = await api<Brief>(`/api/briefs/${id}?enhance=true`); setData(r); toast(r.llm.result ? `Enhanced via ${r.llm.result.provider}` : 'LLM unavailable — deterministic brief kept', r.llm.result ? 'ok' : 'warn') } finally { setEnhancing(false) }
  }
  const revoke = async (reason: string) => {
    try { await del(`/api/accounts/${a.account_id}/overrides/${revoking}`, { reason }); toast('Correction revoked; survivorship rules apply again'); bumpData() }
    catch (e) { toast((e as Error).message, 'err'); throw e }
  }
  const bundle = async () => {
    try { await downloadFrom(`/api/briefs/${a.account_id}/bundle`, `account-${a.account_id}-evidence.json`) } catch (e) { toast((e as Error).message, 'err') }
  }
  const lineageField = (f: string, label: string, value: string | null | undefined) => (
    <button onClick={() => data.lineage[f] && openDrawer({ kind: 'lineage', accountId: a.account_id, field: f })} className="group text-left" title="Open survivorship lineage">
      <div className="eyebrow">{label}</div>
      <div className="text-[13px] font-medium group-hover:text-cobalt group-hover:underline group-hover:decoration-dotted">{value || '—'}</div>
    </button>
  )
  return (
    <div>
      <div className="no-print mb-3 flex items-center gap-2 text-[12.5px] text-slate-500"><Link to="/briefs" className="hover:text-cobalt">Account Briefs</Link><span>/</span><span className="text-ink dark:text-slate-200">{a.name}</span></div>

      {/* Header & trust strip */}
      <section className="card p-5">
        <div className="flex flex-wrap items-start gap-5">
          <HealthRing value={a.health} size={64} />
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-[22px] font-semibold tracking-tight">{a.name}</h1>
              <Badge tone="cobalt">{a.vertical}</Badge>
              {a.entity_type && <Badge tone="violet">{a.entity_type}</Badge>}
              {a.promoted && <Badge tone="teal">Promoted lead</Badge>}
              {(data.data_origin ?? []).map((o) => <OriginBadge key={o} origin={o} />)}
            </div>
            <div className="mt-1 text-[13px] text-slate-500">{a.legal_name} · {a.area}, {a.city} <span className="num">{a.pin}</span> · {a.state_name}</div>
            {data.assigned_to && data.assigned_to.length > 0 && <div className="mt-1 flex items-center gap-1 text-[12px] text-slate-500"><UserRound className="h-3 w-3" />Owner: {data.assigned_to.map((u) => u.name).join(', ')}</div>}
            <div className="mt-3 flex flex-wrap gap-2">{data.gstin_branches.map((b) => <GstinPill key={b.gstin} gstin={b.gstin} state={`${b.state_name} (${b.state_code})`} />)}</div>
          </div>
          <div className="grid grid-cols-2 gap-x-6 gap-y-3 text-right">
            <div><div className="eyebrow">Lifetime revenue</div><div className="num text-[20px] font-semibold">{inr(a.lifetime_revenue)}</div></div>
            <div><div className="eyebrow">Open RFQ value</div><div className="num text-[20px] font-semibold text-cobalt">{inr(a.open_rfq_value)}</div></div>
            <div><div className="eyebrow">Last order</div><div className="num text-[13px]">{fmtDate(a.last_order_date)}</div></div>
            <div><div className="eyebrow">Source records</div><div className="num text-[13px]">{a.record_ids.length}</div></div>
          </div>
        </div>
        <div className="mt-4 grid gap-4 border-t border-hairline pt-4 sm:grid-cols-3 lg:grid-cols-6 dark:border-slate-800">
          {lineageField('pan', 'PAN (embedded)', a.pan)}
          {lineageField('legal_name', 'Legal name', a.legal_name)}
          {lineageField('primary_email_domain', 'Corporate domain', a.domain)}
          {lineageField('phone', 'Primary phone', a.phone)}
          {lineageField('pin', 'Primary hub PIN', `${a.area} · ${a.pin}`)}
          {lineageField('vertical', 'Vertical', a.vertical)}
        </div>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
          <HonestyBadge text={data.gstin_badge} />
          <div className="no-print flex flex-wrap gap-2">
            <button className="btn" onClick={() => navigate(`/graph?account=${a.account_id}`)}><Network className="h-3.5 w-3.5" />Ego-Graph</button>
            <button className="btn" onClick={copy}><ClipboardCopy className="h-3.5 w-3.5" />Copy Markdown</button>
            {can('accounts:edit') && <button className="btn" onClick={() => setCorrecting(true)}><Pencil className="h-3.5 w-3.5" />Correct a field</button>}
            {can('data:export') && <button className="btn" onClick={bundle}><Download className="h-3.5 w-3.5" />JSON Evidence Bundle</button>}
            <button className="btn" onClick={() => window.print()}><Printer className="h-3.5 w-3.5" />Print Executive View</button>
          </div>
        </div>
        {(data.overrides ?? []).length > 0 && (
          <div className="mt-4 border-t border-hairline pt-3 dark:border-slate-800">
            <div className="eyebrow mb-1.5">Manual corrections</div>
            <ul className="space-y-1">{data.overrides!.map((o) => (
              <li key={o.id} className={cx('flex flex-wrap items-center gap-2 text-[12px]', o.revoked_at && 'opacity-50 line-through')}>
                <Badge tone="violet">{EDITABLE.find((f) => f.field === o.field)?.label ?? o.field}</Badge>
                <span>{o.previous_value ?? '—'} → <span className="font-medium">{o.value ?? '(cleared)'}</span></span>
                <span className="text-slate-500">“{o.reason}” · {o.user_email ?? 'unknown'} · {fmtDate(o.created_at)}</span>
                {!o.revoked_at && can('accounts:edit') && <button className="ml-auto inline-flex items-center gap-1 text-cobalt no-underline" onClick={() => setRevoking(o.id)}><Undo2 className="h-3 w-3" />Revoke</button>}
              </li>
            ))}</ul>
          </div>
        )}
      </section>
      <CorrectionModal accountId={a.account_id} open={correcting} onClose={() => setCorrecting(false)} />
      <ConfirmDialog open={revoking !== null} title="Revoke this correction?" needReason confirmLabel="Revoke" body="The field goes back to the value chosen by the survivorship rules." onConfirm={revoke} onClose={() => setRevoking(null)} />

      {/* Friction banner */}
      {data.support_alerts.length > 0 && (
        <div className="mt-4 flex gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 dark:border-red-900 dark:bg-red-950/40">
          <AlertOctagon className="mt-0.5 h-5 w-5 shrink-0 text-alert" />
          <div className="flex-1">
            <div className="text-[13.5px] font-semibold text-red-800 dark:text-red-300">Resolve service friction before pitching upsells</div>
            <ul className="mt-1 space-y-1">{data.support_alerts.map((t) => (
              <li key={t.ticket_no} className="flex flex-wrap items-center gap-2 text-[13px] text-red-900 dark:text-red-200"><SeverityBadge severity={t.severity} /><span className="num">{t.ticket_no}</span><span>{t.subject}</span><span className="text-[12px] text-red-700/70">opened {daysAgo(t.date)}d ago</span><EvList ids={[t.ev]} /></li>
            ))}</ul>
          </div>
        </div>
      )}

      <div className="mt-4 grid gap-4 xl:grid-cols-[1.5fr_1fr]">
        <Card title="Commercial Footprint & Spend Timeline" eyebrow="ERP GST invoice spend (₹)">
          <SpendChart data={data} />
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <div>
              <div className="eyebrow mb-2">Top Think Robotics categories</div>
              <ul className="space-y-2">{data.categories.slice(0, 5).map((c) => (
                <li key={c.category}><div className="mb-1 flex justify-between text-[12.5px]"><span>{c.category}</span><span className="num text-slate-500">{inr(c.amount)}</span></div><ScoreBar value={c.amount} max={data.categories[0]?.amount || 1} /></li>
              ))}</ul>
            </div>
            <div>
              <div className="eyebrow mb-2">Top SKUs</div>
              <ul className="space-y-1.5">{data.skus.slice(0, 5).map((s) => (
                <li key={s.sku} className="flex items-center justify-between gap-2 text-[12.5px]"><span className="min-w-0"><span className="num block text-[10.5px] text-slate-400">{s.sku}</span><span className="block truncate">{s.name}</span></span><span className="flex shrink-0 items-center gap-1.5"><span className="num text-slate-500">{s.qty}×</span><EvList ids={s.evidence} max={1} /></span></li>
              ))}</ul>
            </div>
          </div>
          {(data.open_rfqs.length > 0 || data.active_quotes.length > 0) && (
            <div className="mt-4 border-t border-hairline pt-3 dark:border-slate-800">
              <div className="eyebrow mb-2">Open RFQs & active quotes</div>
              <ul className="space-y-1.5">{[...data.open_rfqs, ...data.active_quotes].map((r) => (
                <li key={r.rfq_no} className="flex flex-wrap items-center gap-2 text-[12.5px]"><Badge mono>{r.rfq_no}</Badge><Badge tone={r.status === 'Quoted' ? 'cobalt' : r.status === 'Open' ? 'review' : 'slate'}>{r.status}</Badge><span className="text-slate-600 dark:text-slate-400">{r.items.map((i) => `${i.qty}× ${i.sku}`).join(', ')}</span><span className="num ml-auto">{inr(r.est_value)}</span><EvList ids={[r.ev]} /></li>
              ))}</ul>
            </div>
          )}
        </Card>

        <div className="space-y-4">
          <Card title="Relationship Health" eyebrow="Explainable score">
            <ul className="space-y-1">{a.health_factors.map((f) => <li key={f} className={cx('num text-[12.5px]', f.startsWith('-') ? 'text-alert' : 'text-verified')}>{f}</li>)}</ul>
          </Card>
          <Card title="Stakeholders" eyebrow={`${data.contacts.length} resolved contacts`}>
            <ul className="space-y-2.5">{data.contacts.slice(0, 6).map((c) => (
              <li key={c.email} className="flex items-start justify-between gap-2">
                <div className="min-w-0"><div className="text-[13px] font-medium">{c.name}</div><div className="text-[12px] text-slate-500">{c.title}</div><div className="num flex items-center gap-1 truncate text-[11px] text-slate-400"><Mail className="h-3 w-3" />{c.email}</div></div>
                <div className="flex shrink-0 flex-col items-end gap-1"><SourceTag source={c.source} /><EvList ids={[c.ev]} /></div>
              </li>
            ))}</ul>
            {a.phone && <div className="num mt-3 flex items-center gap-1 text-[12px] text-slate-500"><Phone className="h-3 w-3" />{a.phone}</div>}
          </Card>
          <Card title="Public Momentum" eyebrow="Funding · grants · tenders · hiring">
            {data.public_momentum.length === 0 ? <div className="text-[12.5px] text-slate-500">No public triggers on record.</div> : (
              <ol className="relative space-y-3 border-l border-hairline pl-4 dark:border-slate-800">{data.public_momentum.map((p) => (
                <li key={p.ev}><span className="absolute -left-[5px] mt-1.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-teal-500 dark:border-slate-900" />
                  <div className="flex items-center gap-2 text-[11.5px] text-slate-500"><Badge tone="teal">{p.kind}</Badge>{fmtDate(p.date)}<EvList ids={[p.ev]} /></div>
                  <div className="mt-0.5 text-[13px] font-medium">{p.title}</div></li>
              ))}</ol>
            )}
          </Card>
        </div>
      </div>

      {/* Meeting prep */}
      <Card className="mt-4" title="Deterministic Meeting Prep" eyebrow="Computed offline from evidence — every line is cited"
        action={data.llm.available ? <button className="btn" onClick={enhance} disabled={enhancing}><Wand2 className="h-3.5 w-3.5" />{enhancing ? 'Enhancing…' : 'LLM polish'}</button> : <Badge>Offline mode · no API key</Badge>}>
        <div className="mb-4 rounded-lg border border-blue-200 bg-blue-50/60 px-4 py-3 dark:border-blue-900 dark:bg-blue-950/30">
          <div className="eyebrow mb-1 flex items-center gap-1 text-cobalt"><Sparkles className="h-3 w-3" />Opening hook</div>
          <p className="text-[13.5px] leading-relaxed">{data.llm.result?.opening_hook ?? prep.opening_hook.text} <EvList ids={prep.opening_hook.evidence} /></p>
        </div>
        <div className="grid gap-5 lg:grid-cols-3">
          <div><div className="eyebrow mb-2">Technical discovery questions</div><PrepList items={prep.discovery_questions} numbered /></div>
          <div><div className="eyebrow mb-2">Risk mitigation</div><PrepList items={prep.risk_mitigation} /></div>
          <div><div className="eyebrow mb-2">Cross-sell pitch</div><PrepList items={prep.cross_sell} /></div>
        </div>
      </Card>

      {data.signals.length > 0 && (
        <Card className="mt-4" title="Next-Need Signals for this account" eyebrow="Workflow 4" bodyClass="p-0">
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">{data.signals.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <Badge tone="cobalt">{s.title}</Badge>{s.gate && <Badge tone="alert">{s.gate}</Badge>}
              <span className="flex-1 text-[12.5px] text-slate-600 dark:text-slate-400">{s.recommended.map((r) => r.name.split(' (')[0]).join(' + ')}</span>
              <UrgencyBadge urgency={s.urgency} /><span className="num text-[13px] font-semibold">{inr(s.est_value)}</span><EvList ids={s.trigger_evidence} max={3} />
            </li>
          ))}</ul>
        </Card>
      )}

      <Card className="mt-4" title="Invoice ledger" eyebrow="ERP GST invoices" bodyClass="p-0">
        <div className="overflow-x-auto"><table className="w-full">
          <thead><tr><th className="table-head">Evidence</th><th className="table-head">Invoice</th><th className="table-head">Date</th><th className="table-head">GSTIN branch</th><th className="table-head">Lines</th><th className="table-head text-right">Amount</th><th className="table-head">Payment</th></tr></thead>
          <tbody>{data.invoices.map((i) => (
            <tr key={i.invoice_no}>
              <td className="table-cell"><EvList ids={[i.ev]} /></td><td className="table-cell num whitespace-nowrap">{i.invoice_no}</td><td className="table-cell num whitespace-nowrap">{fmtDate(i.date)}</td>
              <td className="table-cell num text-[12px]">{i.gstin}</td><td className="table-cell text-[12px] text-slate-600 dark:text-slate-400">{i.lines.map((l) => `${l.qty}× ${l.sku}`).join(', ')}</td>
              <td className="table-cell num whitespace-nowrap text-right">{inr(i.amount)}</td><td className="table-cell"><Badge tone={i.payment_status === 'Paid' ? 'verified' : i.payment_status === 'Overdue' ? 'alert' : 'review'}>{i.payment_status}</Badge></td>
            </tr>
          ))}</tbody>
        </table></div>
        {data.invoices.length === 0 && <div className="p-4"><Empty><FileText className="mx-auto mb-1 h-4 w-4" />No invoices — this account has not ordered yet.</Empty></div>}
      </Card>
    </div>
  )
}

export default function AccountBriefs({ accountId }: { accountId: number | null }) {
  return accountId ? <Detail id={accountId} /> : <Picker />
}
