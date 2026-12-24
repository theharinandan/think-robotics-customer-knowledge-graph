import { useEffect, useState } from 'react'
import { ArrowUpRight, ExternalLink, GitMerge, Layers, X } from 'lucide-react'
import { api, type LineageField, type Pair } from '../lib/api'
import { useUi, type DrawerTarget } from '../lib/ui-store'
import { Link } from '../lib/router'
import { fmtDate, inr, SOURCE_LABEL } from '../lib/format'
import { Badge, EvChip, EvList, GstinPill, HonestyBadge, Loading, ErrorBox, OriginBadge, SourceTag, cx } from './ui'

interface EvidenceResp {
  id: string; record_id: string; ev: string; source: string; title: string
  record: Record<string, unknown> & { payload: Record<string, unknown>; event_date?: string; name?: string; gstin?: string; email?: string; phone?: string; city?: string; pin?: string; area?: string; contact_name?: string; ingested?: number }
  account: { account_id: number; name: string; kind: string } | null
  gstin_check: { gstin: string; valid: boolean; errors: string[]; state_name: string | null; pan: string | null; pan_status: string | null } | null
  resolution_links: (Pair & { other: string; other_source: string; other_name: string })[]
  survivorship_wins: LineageField[]; badge: string
  origin?: string; origin_label?: string; external_id?: string | null; ingested_at?: string | null
  batch?: { id: number; source: string; channel: string; filename: string | null; status: string; created_at: string } | null
  raw_values?: Record<string, unknown> | null; normalized?: Record<string, unknown>; transformations?: string[]
  data_quality?: { level: 'ok' | 'warning' | 'error'; text: string }[]
}

function RawVsNormalized({ raw, norm }: { raw: Record<string, unknown>; norm: Record<string, unknown> }) {
  const keys = Object.keys(raw).filter((k) => raw[k] !== null && raw[k] !== '' && typeof raw[k] !== 'object')
  if (!keys.length) return null
  return (
    <table className="w-full text-[11.5px]"><thead><tr className="text-left text-slate-500"><th className="py-1 font-medium">Field</th><th className="font-medium">As received</th><th className="font-medium">Stored</th></tr></thead>
      <tbody>{keys.map((k) => {
        const n = norm[k]
        const changed = n !== undefined && n !== null && String(n) !== String(raw[k])
        return <tr key={k} className="border-t border-slate-100 align-top dark:border-slate-800"><td className="py-1 pr-2 text-slate-500">{k}</td><td className="num break-all pr-2">{String(raw[k])}</td>
          <td className={cx('num break-all', changed && 'text-cobalt dark:text-blue-300')}>{n === undefined ? '' : String(n ?? '')}</td></tr>
      })}</tbody></table>
  )
}

function Row({ k, v, mono }: { k: string; v: unknown; mono?: boolean }) {
  if (v === null || v === undefined || v === '') return null
  return (
    <div className="grid grid-cols-[120px_1fr] gap-3 py-1.5 text-[12.5px]">
      <dt className="text-slate-500">{k}</dt>
      <dd className={cx('min-w-0 break-words text-ink dark:text-slate-200', mono && 'num')}>{String(v)}</dd>
    </div>
  )
}

function PayloadView({ source, p }: { source: string; p: Record<string, unknown> }) {
  if (source === 'ERP_GST_INVOICE') {
    const lines = (p.lines as { sku: string; name: string; qty: number; amount: number }[]) ?? []
    return (
      <div className="space-y-2">
        <dl><Row k="Invoice" v={p.invoice_no} mono /><Row k="Amount" v={inr(Number(p.amount))} mono /><Row k="Payment" v={p.payment_status} /><Row k="Branch" v={p.branch} /></dl>
        <table className="w-full text-[12px]"><thead><tr className="text-left text-slate-500"><th className="py-1 font-medium">SKU</th><th className="font-medium">Qty</th><th className="text-right font-medium">Amount</th></tr></thead>
          <tbody>{lines.map((l) => <tr key={l.sku} className="border-t border-slate-100 dark:border-slate-800"><td className="py-1.5 pr-2"><div className="num text-[11px] text-slate-500">{l.sku}</div><div>{l.name}</div></td><td className="num">{l.qty}</td><td className="num text-right">{inr(l.amount)}</td></tr>)}</tbody></table>
      </div>
    )
  }
  if (source === 'SUPPORT_TICKET') return <dl><Row k="Ticket" v={p.ticket_no} mono /><Row k="Severity" v={p.severity} /><Row k="Status" v={p.status} /><Row k="Category" v={p.category} /><Row k="Subject" v={p.subject} /><Row k="SLA (hrs)" v={p.sla_hours} mono /></dl>
  if (source === 'WEB_RFQ') {
    const items = (p.items as { sku: string; name: string; qty: number }[]) ?? []
    return <dl><Row k="RFQ" v={p.rfq_no} mono /><Row k="Status" v={p.status} /><Row k="Channel" v={p.channel} /><Row k="Est. value" v={p.est_value ? inr(Number(p.est_value)) : null} mono />
      <Row k="Items" v={items.map((i) => `${i.qty}× ${i.sku}`).join(', ')} mono /></dl>
  }
  if (source === 'PUBLIC_EVIDENCE') return (
    <div>
      <dl><Row k="Trigger" v={p.kind} /><Row k="Headline" v={p.title} /><Row k="Confidence" v={p.confidence ? `${Math.round(Number(p.confidence) * 100)}%` : null} mono /></dl>
      {Boolean(p.excerpt) && <blockquote className="mt-2 border-l-2 border-teal-300 pl-3 text-[12.5px] italic text-slate-600 dark:text-slate-400">{String(p.excerpt)}</blockquote>}
      {Boolean(p.url) && <div className="mt-2 flex items-center gap-1 break-all font-mono text-[11px] text-slate-500"><ExternalLink className="h-3 w-3 shrink-0" />{String(p.url)}</div>}
    </div>
  )
  if (source === 'CRM_MASTER') {
    const contacts = (p.contacts as { name: string; title: string; email: string }[]) ?? []
    return <dl><Row k="Owner" v={p.account_owner} /><Row k="Lifecycle" v={p.lifecycle} /><Row k="Drift of" v={p.drift_of} />
      <Row k="Contacts" v={contacts.map((c) => `${c.name} (${c.title})`).join('; ')} /></dl>
  }
  return <pre className="overflow-x-auto rounded bg-slate-50 p-2 text-[11px] dark:bg-slate-800">{JSON.stringify(p, null, 2)}</pre>
}

function EvidenceView({ id }: { id: string }) {
  const [d, setD] = useState<EvidenceResp | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { setD(null); setErr(null); api<EvidenceResp>(`/api/evidence/${id}`).then(setD).catch((e: Error) => setErr(e.message)) }, [id])
  const { closeDrawer } = useUi()
  if (err) return <ErrorBox error={err} />
  if (!d) return <Loading label="Resolving provenance" />
  const r = d.record
  return (
    <div className="space-y-5">
      <div>
        <div className="flex flex-wrap items-center gap-1.5"><SourceTag source={d.source} /><Badge mono>{d.ev}</Badge><Badge mono>{d.record_id}</Badge><OriginBadge origin={d.origin} /></div>
        <h3 className="mt-2 text-[15px] font-semibold leading-snug">{d.title}</h3>
        <div className="mt-1 text-[12px] text-slate-500">{fmtDate(r.event_date)} · {SOURCE_LABEL[d.source]}{d.ingested_at ? ` · received ${fmtDate(d.ingested_at)}` : ''}</div>
        {d.origin === 'synthetic' && <p className="mt-2 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11.5px] text-amber-800 dark:bg-amber-950/40 dark:text-amber-300">Synthetic demonstration record. It is not a real Think Robotics customer, invoice or ticket.</p>}
        {d.source === 'PUBLIC_EVIDENCE' && d.origin === 'news' && <p className="mt-2 rounded-lg bg-teal-50 px-2.5 py-1.5 text-[11.5px] text-teal-800 dark:bg-teal-950/40 dark:text-teal-300">Third-party report, not verified by Think Robotics. Treat it as a lead for a conversation, not a fact.</p>}
      </div>
      {d.data_quality && d.data_quality.length > 0 && (
        <ul className="space-y-1">{d.data_quality.map((q, i) => <li key={i} className={cx('rounded px-2 py-1 text-[11.5px]', q.level === 'error' ? 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300' : q.level === 'warning' ? 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300' : 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300')}>{q.text}</li>)}</ul>
      )}
      {d.account && (
        <Link to={d.account.kind === 'prospect' ? '/leads' : `/briefs/${d.account.account_id}`} className="flex items-center justify-between rounded-lg border border-hairline px-3 py-2 text-[13px] hover:border-blue-200 hover:bg-blue-50/40 dark:border-slate-700">
          <span><span className="eyebrow block">Resolved to golden account</span><span className="font-medium">{d.account.name}</span></span>
          <span onClick={closeDrawer}><ArrowUpRight className="h-4 w-4 text-cobalt" /></span>
        </Link>
      )}
      <section>
        <div className="eyebrow mb-1.5">Raw source fields</div>
        <dl className="divide-y divide-slate-100 dark:divide-slate-800">
          <Row k="Name (raw)" v={r.name} /><Row k="GSTIN (raw)" v={r.gstin} mono /><Row k="Email" v={r.email} mono /><Row k="Phone" v={r.phone} mono />
          <Row k="Contact" v={r.contact_name} /><Row k="Location" v={[r.area, r.city, r.pin].filter(Boolean).join(', ')} />
        </dl>
      </section>
      {d.gstin_check && (
        <section className="space-y-2">
          <div className="eyebrow">GSTIN validation</div>
          <GstinPill gstin={d.gstin_check.gstin} state={d.gstin_check.state_name ?? undefined} valid={d.gstin_check.valid} />
          {d.gstin_check.valid ? (
            <div className="text-[12px] text-slate-600 dark:text-slate-400">PAN <span className="num">{d.gstin_check.pan}</span> · {d.gstin_check.pan_status}</div>
          ) : (
            <ul className="space-y-1">{d.gstin_check.errors.map((e) => <li key={e} className="num rounded bg-red-50 px-2 py-1 text-[11.5px] text-red-700 dark:bg-red-950/40 dark:text-red-300">{e}</li>)}
              <li className="text-[11.5px] text-slate-500">Quarantined — excluded from GSTIN/PAN auto-merging.</li></ul>
          )}
          <HonestyBadge text={d.badge} />
        </section>
      )}
      {(d.batch || d.external_id) && (
        <section>
          <div className="eyebrow mb-1.5">Origin</div>
          <dl className="divide-y divide-slate-100 dark:divide-slate-800">
            <Row k="External id" v={d.external_id} mono />
            {d.batch && <Row k="Batch" v={`#${d.batch.id} · ${d.batch.channel}${d.batch.filename ? ` · ${d.batch.filename}` : ''} · ${d.batch.status}`} />}
          </dl>
        </section>
      )}
      {d.raw_values && d.normalized && (
        <section>
          <div className="eyebrow mb-1.5">Raw versus normalised</div>
          <RawVsNormalized raw={d.raw_values} norm={d.normalized} />
        </section>
      )}
      {d.transformations && d.transformations.length > 0 && (
        <section>
          <div className="eyebrow mb-1.5">Transformations applied</div>
          <ol className="list-decimal space-y-0.5 pl-5 text-[11.5px] text-slate-600 dark:text-slate-400">{d.transformations.map((t, i) => <li key={i}>{t}</li>)}</ol>
        </section>
      )}
      <section>
        <div className="eyebrow mb-1.5">Source payload</div>
        <PayloadView source={d.source} p={r.payload} />
      </section>
      {d.survivorship_wins.length > 0 && (
        <section>
          <div className="eyebrow mb-1.5 flex items-center gap-1"><Layers className="h-3 w-3" />Golden fields won by this record</div>
          <ul className="space-y-1">{d.survivorship_wins.map((w) => <li key={w.field} className="flex justify-between gap-2 rounded bg-emerald-50/60 px-2 py-1 text-[12px] dark:bg-emerald-950/30"><span className="text-slate-500">{w.label}</span><span className="truncate font-medium">{w.golden_value}</span></li>)}</ul>
        </section>
      )}
      {d.resolution_links.length > 0 && (
        <section>
          <div className="eyebrow mb-1.5 flex items-center gap-1"><GitMerge className="h-3 w-3" />Entity-resolution edges</div>
          <ul className="space-y-2">
            {d.resolution_links.map((l) => (
              <li key={`${l.rec_a}-${l.rec_b}`} className="rounded-lg border border-hairline p-2.5 dark:border-slate-700">
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-[12px]"><EvChip id={l.other} /><SourceTag source={l.other_source} /></span>
                  <Badge tone={l.score === 0 ? 'alert' : l.band === 'auto' ? 'verified' : 'review'} mono>{l.score.toFixed(2)} · {l.status !== 'system' ? l.status : l.band}</Badge>
                </div>
                <ul className="mt-1.5 space-y-0.5">{l.reasons.map((x, i) => <li key={i} className="flex justify-between gap-2 text-[11.5px]"><span className={cx(x.signal === 'CONFLICTING_VALID_PAN' ? 'text-alert' : x.signal === 'GUARD_NOTE' ? 'text-amber-700 dark:text-amber-400' : 'text-slate-600 dark:text-slate-400')}>{x.signal.replace(/_/g, ' ').toLowerCase()} — {x.detail}</span>{x.weight > 0 && <span className="num shrink-0 text-slate-500">+{x.weight.toFixed(2)}</span>}</li>)}</ul>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}

function LineageView({ accountId, field }: { accountId: number; field: string }) {
  const [d, setD] = useState<{ name: string; lineage: Record<string, LineageField> } | null>(null)
  useEffect(() => { api<{ name: string; lineage: Record<string, LineageField> }>(`/api/resolution/lineage/${accountId}`).then(setD) }, [accountId])
  if (!d) return <Loading label="Loading survivorship lineage" />
  const l = d.lineage[field]
  if (!l) return <div className="text-[13px] text-slate-500">No lineage for this field.</div>
  return (
    <div className="space-y-4">
      <div><div className="eyebrow">{d.name}</div><h3 className="mt-1 text-[15px] font-semibold">{l.label}</h3></div>
      <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3 dark:border-emerald-900 dark:bg-emerald-950/30">
        <div className="eyebrow mb-1">Golden value</div>
        <div className="text-[14px] font-semibold">{l.golden_value}</div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[12px]"><SourceTag source={l.winning_source} /><EvChip id={l.source_record_id} /><span className="text-slate-500">trust {l.trust_rank} · {fmtDate(l.updated_at)}</span></div>
        <div className="mt-2 text-[11.5px] text-slate-600 dark:text-slate-400">Rule: {l.rule}</div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {l.confidence !== undefined && <Badge tone={l.confidence >= 0.9 ? 'verified' : l.confidence >= 0.6 ? 'cobalt' : 'review'} mono>{l.level ?? 'confidence'} {Math.round(l.confidence * 100)}%</Badge>}
          {l.agree && l.agree.length > 1 && <Badge tone="verified">{l.agree.length} systems agree</Badge>}
          {l.single_source && <Badge tone="slate">Only one system says this</Badge>}
          {l.conflict && <Badge tone="review">Sources disagree</Badge>}
          {l.override_id && <Badge tone="violet">Manual correction</Badge>}
        </div>
        {l.previous_value && <div className="mt-2 text-[11.5px] text-slate-500">Previous value: <span className="font-medium">{l.previous_value}</span>{l.previous_source ? ` (${SOURCE_LABEL[l.previous_source] ?? l.previous_source})` : ''}</div>}
      </div>
      <div>
        <div className="eyebrow mb-1.5">Competing values ({l.competing_values.length})</div>
        <ul className="space-y-1.5">{l.competing_values.map((c) => <li key={c.record_id} className="flex items-center justify-between gap-2 rounded-lg border border-hairline px-2.5 py-1.5 text-[12px] dark:border-slate-700"><span className="min-w-0 truncate">{c.value}</span><span className="flex shrink-0 items-center gap-1"><SourceTag source={c.source} /><EvChip id={c.record_id} /></span></li>)}
          {l.competing_values.length === 0 && <li className="text-[12px] text-slate-500">Single source — no conflict.</li>}</ul>
      </div>
    </div>
  )
}

function NodeView({ data }: { data: Record<string, unknown> }) {
  const ev = (data.evidence as string[]) ?? []
  return (
    <div className="space-y-3">
      <Badge tone="cobalt">{String(data.nodeType ?? '').replace(/_/g, ' ')}</Badge>
      <h3 className="text-[15px] font-semibold">{String(data.label ?? '')}</h3>
      {Boolean(data.sub) && <p className="text-[13px] text-slate-600 dark:text-slate-400">{String(data.sub)}</p>}
      {typeof data.revenue === 'number' && <div className="num text-[13px]">Lifetime revenue {inr(data.revenue)}</div>}
      {ev.length > 0 && <div><div className="eyebrow mb-1">Evidence</div><EvList ids={ev} max={10} /></div>}
      {typeof data.account_id === 'number' && data.kind === 'account' && <Link to={`/briefs/${data.account_id}`} className="btn-primary">Open Account Brief <ArrowUpRight className="h-3.5 w-3.5" /></Link>}
    </div>
  )
}

function Body({ t }: { t: DrawerTarget }) {
  if (t.kind === 'evidence') return <EvidenceView id={t.id} />
  if (t.kind === 'lineage') return <LineageView accountId={t.accountId} field={t.field} />
  return <NodeView data={t.data} />
}

export function EvidenceDrawer() {
  const { drawer, closeDrawer } = useUi()
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') closeDrawer() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [closeDrawer])
  return (
    <>
      <div className={cx('fixed inset-0 z-40 bg-slate-900/10 transition-opacity', drawer ? 'opacity-100' : 'pointer-events-none opacity-0')} onClick={closeDrawer} />
      <aside className={cx('fixed right-0 top-0 z-50 flex h-screen w-full max-w-[460px] flex-col border-l border-hairline bg-white transition-[transform,visibility] duration-200 dark:border-slate-800 dark:bg-slate-950',
        drawer ? 'visible translate-x-0 shadow-drawer' : 'invisible translate-x-full')} aria-hidden={!drawer}>
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-hairline px-5 dark:border-slate-800">
          <div><div className="text-[13px] font-semibold">Where this came from</div><div className="text-[11px] text-slate-500">The original record behind each claim</div></div>
          <button onClick={closeDrawer} className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Close inspector"><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-5 py-4">{drawer && <Body t={drawer} />}</div>
      </aside>
    </>
  )
}
