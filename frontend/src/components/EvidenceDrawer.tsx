import { useEffect, useState } from 'react'
import { ExternalLink, X } from 'lucide-react'
import { api, type LineageField, type Pair } from '../lib/api'
import { useUi } from '../lib/ui-store'
import { Link } from '../lib/router'
import { fmtDate, inr, SOURCE_LABEL } from '../lib/format'
import { Loading, ErrorBox, cx } from './ui'
import { Proof, Tag } from './site'

interface EvidenceResp {
  id: string; record_id: string; ev: string; source: string; title: string
  record: Record<string, unknown> & { payload: Record<string, unknown>; event_date?: string; name?: string; gstin?: string; email?: string; phone?: string; city?: string; pin?: string; area?: string; contact_name?: string }
  account: { account_id: number; name: string } | null; gstin_check: { gstin: string; valid: boolean; errors: string[]; state_name: string | null } | null
  resolution_links: (Pair & { other: string; other_source: string; other_name: string })[]; survivorship_wins: LineageField[]
  origin?: string; external_id?: string | null; ingested_at?: string | null; batch?: { filename: string | null } | null
  raw_values?: Record<string, unknown> | null; normalized?: Record<string, unknown>
}

function Row({ k, v }: { k: string; v: unknown }) {
  if (v === null || v === undefined || v === '') return null
  return <div className="grid grid-cols-[110px_minmax(0,1fr)] gap-3 py-1.5 text-[14.5px]"><dt className="text-slate-500">{k}</dt><dd className="num break-words">{String(v)}</dd></div>
}
const H = ({ children }: { children: string }) => <h3 className="mb-1.5 text-[15px] font-semibold">{children}</h3>

function Details({ source, p }: { source: string; p: Record<string, unknown> }) {
  const lines = ((p.lines ?? p.items) as { sku: string; name: string; qty: number; amount?: number }[] | undefined) ?? []
  const url = String(p.url ?? '')
  const rows: Record<string, [string, unknown][]> = {
    ERP_GST_INVOICE: [['Invoice', p.invoice_no], ['Amount', p.amount ? inr(Number(p.amount)) : null], ['Payment', p.payment_status]],
    SUPPORT_TICKET: [['Ticket', p.ticket_no], ['Subject', p.subject], ['Severity', p.severity], ['Status', p.status]],
    WEB_RFQ: [['Enquiry', p.rfq_no], ['Status', p.status], ['Worth', p.est_value ? inr(Number(p.est_value)) : null]],
    PUBLIC_EVIDENCE: [['About', p.kind], ['Headline', p.title], ['Summary', p.excerpt]],
    CRM_MASTER: [['Industry', p.vertical], ['Owner', p.account_owner], ['Website', p.website]],
  }
  return (
    <>
      <dl className="divide-y divide-slate-100">{(rows[source] ?? []).map(([k, v]) => <Row key={k} k={k} v={v} />)}</dl>
      {lines.length > 0 && <ul className="mt-2 space-y-1.5 border-t border-hairline pt-2.5 text-[14.5px]">{lines.map((l, i) => <li key={l.sku + i} className="flex justify-between gap-3"><span><span className="num">{l.qty} × </span>{l.name}</span>{!!l.amount && <span className="num shrink-0">{inr(l.amount)}</span>}</li>)}</ul>}
      {source === 'PUBLIC_EVIDENCE' && <p className="mt-2 text-[14px] text-slate-500">Reported by others and not checked by us. {/^https?:/.test(url) && <a href={url} target="_blank" rel="noreferrer" className="link inline-flex items-center gap-1">Open the source <ExternalLink className="h-3.5 w-3.5" /></a>}</p>}
    </>
  )
}

function EvidenceView({ id }: { id: string }) {
  const [d, setD] = useState<EvidenceResp | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const { closeDrawer } = useUi()
  useEffect(() => { setD(null); setErr(null); api<EvidenceResp>(`/api/evidence/${id}`).then(setD).catch((e: Error) => setErr(e.message)) }, [id])
  if (err) return <ErrorBox error={err} />
  if (!d) return <Loading label="Opening the record" />
  const r = d.record
  const changed = Object.entries(d.raw_values ?? {}).filter(([k, v]) => v !== null && v !== '' && typeof v !== 'object' && d.normalized?.[k] != null && String(d.normalized[k]) !== String(v))
  const links = d.resolution_links.filter((l) => l.score > 0 || l.status !== 'system')
  return (
    <div className="space-y-6">
      <div>
        <div className="flex flex-wrap items-center gap-1.5"><Tag tone="accent">{SOURCE_LABEL[d.source] ?? d.source}</Tag><Tag>{d.ev}</Tag>{d.origin === 'synthetic' && <Tag>Synthetic sample</Tag>}</div>
        <h2 className="mt-2 text-[19px] font-semibold leading-snug">{d.title}</h2>
        <p className="mt-0.5 text-[14px] text-slate-500">{r.event_date && `Dated ${fmtDate(r.event_date)}`}{d.batch?.filename && `, from ${d.batch.filename}`}{d.ingested_at && `, loaded ${fmtDate(d.ingested_at)}`}</p>
        {d.account && <p className="mt-2 text-[14.5px]">Belongs to <Link to={`/companies/${d.account.account_id}`} className="link"><span onClick={closeDrawer}>{d.account.name}</span></Link></p>}
      </div>
      <section><H>What it says</H><Details source={d.source} p={r.payload} /></section>
      <section><H>Company details, as written</H><dl className="divide-y divide-slate-100"><Row k="Name" v={r.name} /><Row k="GSTIN" v={r.gstin} /><Row k="E-mail" v={r.email} /><Row k="Phone" v={r.phone} /><Row k="Person" v={r.contact_name} /><Row k="Place" v={[r.area, r.city, r.pin].filter(Boolean).join(', ')} /><Row k="Record number" v={d.external_id} /></dl>
        {d.gstin_check && (d.gstin_check.valid ? <p className="mt-2 text-[14px] text-slate-500">The GSTIN has a correct format and check digit ({d.gstin_check.state_name}).</p> : <p className="mt-2 text-[14px] text-alert">This GSTIN has a mistake, so it was not used to join records. {d.gstin_check.errors[0]}</p>)}</section>
      {changed.length > 0 && <section><H>Tidied when it was loaded</H><ul className="space-y-1.5 text-[14.5px]">{changed.slice(0, 10).map(([k, v]) => <li key={k}><span className="text-slate-500 line-through decoration-slate-300">{String(v)}</span> became <span className="font-medium">{String(d.normalized![k])}</span></li>)}</ul></section>}
      {links.length > 0 && <section><H>Joined with</H><ul className="divide-y divide-slate-100">{links.slice(0, 8).map((l) => <li key={`${l.rec_a}-${l.rec_b}`} className="py-2 text-[14.5px]"><div className="font-medium">{l.other_name}</div><div className="mt-0.5 flex flex-wrap items-center gap-2 text-[13.5px] text-slate-500">{SOURCE_LABEL[l.other_source] ?? l.other_source}<Proof ids={[l.other]} /></div></li>)}</ul>
        {d.account && <Link to={`/merge/${d.account.account_id}`} className="link text-[14.5px]"><span onClick={closeDrawer}>See how they merged</span></Link>}</section>}
    </div>
  )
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
      <div className={cx('fixed inset-0 z-[60] bg-ink/30 transition-opacity', drawer ? 'opacity-100' : 'pointer-events-none opacity-0')} onClick={closeDrawer} />
      <aside role="dialog" aria-label="Evidence" className={cx('fixed right-0 top-0 z-[70] flex h-dvh w-full max-w-[460px] flex-col bg-white transition-[transform,visibility] duration-200', drawer ? 'visible translate-x-0 shadow-drawer' : 'invisible translate-x-full')} aria-hidden={!drawer}>
        <div className="flex h-14 shrink-0 items-center justify-between border-b border-hairline px-5"><span className="text-[15px] font-semibold">Evidence: the original record</span><button onClick={closeDrawer} className="grid h-10 w-10 place-items-center rounded-md text-slate-500 hover:bg-slate-100" aria-label="Close"><X className="h-5 w-5" /></button></div>
        <div className="flex-1 overflow-y-auto px-5 py-5">{drawer?.kind === 'evidence' && <EvidenceView id={drawer.id} />}</div>
      </aside>
    </>
  )
}
