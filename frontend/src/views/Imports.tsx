import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, CheckCircle2, Download, FileSpreadsheet, Loader2, RotateCcw, Upload, XCircle } from 'lucide-react'
import { api, bumpData, downloadFrom, post, upload, useApi } from '../lib/api'
import { SOURCE_LABEL, fmtDate } from '../lib/format'
import { useUi } from '../lib/ui-store'
import { Badge, Card, ConfirmDialog, Empty, ErrorBox, Loading, PageHeader, Pager, Tabs, cx } from '../components/ui'

interface FieldsResp { sources: string[]; fields: Record<string, string[]>; required: Record<string, string[]> }
interface UploadResp { batch_id: number; headers: string[]; rows: number; suggested_mapping: Record<string, string>; fields: string[]; required: string[]; sample: Record<string, string>[]; already_imported: { id: number; created_at: string } | null }
interface Batch { id: number; source: string; channel: string; filename: string; status: string; row_count: number; accepted: number; rejected: number; warnings: number; created_at: string; committed_at: string | null; rolled_back_at: string | null; user_email?: string; summary: { counts?: Record<string, number>; headers?: string[]; repeated_gstins?: Record<string, number>; invoice_lines_merged?: number }; mapping: Record<string, string> }
interface Row { id: number; row_no: number; status: string; errors: string[]; warnings: string[]; raw: Record<string, string>; normalized: Record<string, unknown>; record_id: string | null }

const FIELD_LABEL: Record<string, string> = {
  external_id: 'Source record ID', name: 'Company name', gstin: 'GSTIN', email: 'E-mail', phone: 'Phone', city: 'City', area: 'Area / address',
  state: 'State (name)', state_code: 'GST state code', pin: 'PIN code', contact_name: 'Contact person', contact_title: 'Designation', vertical: 'Industry',
  website: 'Website', event_date: 'Date', invoice_no: 'Invoice no.', amount: 'Invoice total', payment_status: 'Payment status', branch: 'Branch',
  sku: 'SKU / item code', item_name: 'Item name', category: 'Category', qty: 'Quantity', line_amount: 'Line amount', ticket_no: 'Ticket no.',
  severity: 'Severity / priority', status: 'Status', subject: 'Subject', rfq_no: 'RFQ no.', est_value: 'Estimated value', channel: 'Channel',
  kind: 'Event kind', title: 'Headline', excerpt: 'Excerpt', url: 'Source URL', confidence: 'Confidence', account_owner: 'Account owner', account_status: 'Account status',
}
const STATUS_TONE: Record<string, 'verified' | 'review' | 'alert' | 'slate' | 'cobalt'> = { ok: 'verified', warning: 'review', error: 'alert', duplicate: 'slate', merged: 'cobalt', pending: 'slate' }

function Wizard({ onDone }: { onDone: () => void }) {
  const { data: meta } = useApi<FieldsResp>('/api/imports/fields')
  const { toast } = useUi()
  const [source, setSource] = useState('CRM_MASTER')
  const [file, setFile] = useState<File | null>(null)
  const [up, setUp] = useState<UploadResp | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [batch, setBatch] = useState<Batch | null>(null)
  const [rows, setRows] = useState<Row[]>([])
  const [filter, setFilter] = useState<string>('all')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [includeWarn, setIncludeWarn] = useState(true)

  const doUpload = async () => {
    if (!file) return
    setBusy(true); setErr(null); setBatch(null)
    const f = new FormData(); f.append('source', source); f.append('file', file)
    try { const r = await upload<UploadResp>('/api/imports', f); setUp(r); setMapping(r.suggested_mapping) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const validate = async () => {
    if (!up) return
    setBusy(true); setErr(null)
    try {
      const clean = Object.fromEntries(Object.entries(mapping).filter(([, v]) => v))
      const r = await post<{ batch: Batch; preview: Row[] }>(`/api/imports/${up.batch_id}/validate`, { mapping: clean })
      setBatch(r.batch); setRows(r.preview); setFilter('all')
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const loadRows = async (st: string) => {
    if (!up) return
    setFilter(st)
    const r = await api<{ rows: Row[] }>(`/api/imports/${up.batch_id}/rows?page_size=200${st === 'all' ? '' : `&status=${st}`}`)
    setRows(r.rows)
  }
  const commit = async () => {
    if (!up) return
    setBusy(true); setErr(null)
    try {
      const r = await post<{ committed: number; linked_to_existing: number }>(`/api/imports/${up.batch_id}/commit`, { include_warnings: includeWarn })
      toast(`Imported ${r.committed} records · ${r.linked_to_existing} linked to existing accounts`)
      bumpData(); setUp(null); setBatch(null); setFile(null); onDone()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const required = up?.required ?? []
  const missingReq = required.filter((r) => !mapping[r])
  const counts = batch?.summary.counts ?? {}

  return (
    <Card title="New import" eyebrow="CSV or Excel export from CRM, ERP/Tally, support desk, RFQ forms or news lists">
      <ol className="mb-4 flex flex-wrap gap-2 text-[12px]">
        {['Upload', 'Map columns', 'Validate & preview', 'Commit'].map((s, i) => {
          const step = batch ? 3 : up ? 1 : 0
          return <li key={s} className={cx('rounded-full border px-2.5 py-0.5', i <= step ? 'border-cobalt text-cobalt' : 'border-hairline text-slate-400 dark:border-slate-700')}>{i + 1}. {s}</li>
        })}
      </ol>
      {err && <div className="mb-3"><ErrorBox error={err} /></div>}
      {!up && (
        <div className="grid gap-3 md:grid-cols-[220px_1fr_auto] md:items-end">
          <label className="block"><span className="eyebrow mb-1 block">Source system</span>
            <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
              {(meta?.sources ?? []).map((s) => <option key={s} value={s}>{SOURCE_LABEL[s] ?? s}</option>)}
            </select></label>
          <label className="block"><span className="eyebrow mb-1 block">File (.csv or .xlsx, first sheet)</span>
            <input type="file" accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" className="input py-1.5" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></label>
          <button className="btn-primary" disabled={!file || busy} onClick={doUpload}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}Upload</button>
        </div>
      )}
      {up && !batch && (
        <div>
          <div className="mb-3 flex flex-wrap items-center gap-2 text-[12.5px]"><FileSpreadsheet className="h-4 w-4 text-slate-400" /><span className="font-medium">{file?.name}</span><Badge>{SOURCE_LABEL[source]}</Badge><span className="num text-slate-500">{up.rows} rows · {up.headers.length} columns</span>
            {up.already_imported && <Badge tone="review"><AlertTriangle className="h-3 w-3" />This exact file was imported on {fmtDate(up.already_imported.created_at)}; rows will be flagged as duplicates</Badge>}</div>
          <p className="mb-3 text-[12.5px] text-slate-500">Match each SUTRA field to a column in your file. Suggestions come from common CRM/ERP/Tally headers and from your last import with the same columns. Leave a field blank to skip it.</p>
          <div className="grid gap-x-6 gap-y-2 md:grid-cols-2 xl:grid-cols-3">
            {up.fields.map((f) => (
              <label key={f} className="flex items-center gap-2 text-[12.5px]">
                <span className="w-36 shrink-0 text-slate-600 dark:text-slate-300">{FIELD_LABEL[f] ?? f}{required.includes(f) && <span className="text-alert"> *</span>}</span>
                <select className={cx('input py-1', required.includes(f) && !mapping[f] && 'border-red-300')} value={mapping[f] ?? ''} onChange={(e) => setMapping({ ...mapping, [f]: e.target.value })}>
                  <option value="">— skip —</option>
                  {up.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                </select>
              </label>
            ))}
          </div>
          {up.sample.length > 0 && (
            <details className="mt-4"><summary className="cursor-pointer text-[12.5px] text-slate-500">Preview first {up.sample.length} rows of the file</summary>
              <div className="mt-2 overflow-x-auto"><table className="w-full"><thead><tr>{up.headers.map((h) => <th key={h} className="table-head whitespace-nowrap">{h}</th>)}</tr></thead>
                <tbody>{up.sample.map((r, i) => <tr key={i}>{up.headers.map((h) => <td key={h} className="table-cell whitespace-nowrap text-[12px]">{r[h]}</td>)}</tr>)}</tbody></table></div>
            </details>
          )}
          <div className="mt-4 flex items-center gap-2">
            <button className="btn" onClick={() => { setUp(null); setFile(null) }}>Start over</button>
            <button className="btn-primary" disabled={busy || missingReq.length > 0} onClick={validate}>{busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}Validate {up.rows} rows</button>
            {missingReq.length > 0 && <span className="text-[12px] text-alert">Map required: {missingReq.map((r) => FIELD_LABEL[r] ?? r).join(', ')}</span>}
          </div>
        </div>
      )}
      {batch && (
        <div>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            {(['ok', 'warning', 'error', 'duplicate', 'merged'] as const).map((k) => (
              <button key={k} onClick={() => void loadRows(k)} className={cx('card px-3 py-2 text-left', filter === k && 'ring-2 ring-cobalt/30')}>
                <div className="eyebrow">{k === 'ok' ? 'Clean' : k === 'merged' ? 'Extra invoice lines' : k}</div>
                <div className="num text-[18px] font-semibold">{k === 'merged' ? batch.summary.invoice_lines_merged ?? 0 : counts[k] ?? 0}</div>
              </button>
            ))}
          </div>
          {batch.summary.repeated_gstins && Object.keys(batch.summary.repeated_gstins).length > 0 && (
            <p className="mt-2 text-[12px] text-slate-500">GSTINs repeated within the file (normal for multiple invoices): {Object.entries(batch.summary.repeated_gstins).slice(0, 5).map(([g, n]) => `${g} ×${n}`).join(', ')}</p>
          )}
          <div className="mt-3 flex items-center justify-between"><button className="text-[12px] text-cobalt" onClick={() => void loadRows('all')}>Show all rows</button>
            <button className="btn" onClick={() => void downloadFrom(`/api/imports/${batch.id}/errors.csv`, `import-${batch.id}-issues.csv`)}><Download className="h-3.5 w-3.5" />Issues CSV</button></div>
          <div className="mt-2 max-h-[420px] overflow-auto rounded-lg border border-hairline dark:border-slate-800">
            <table className="w-full"><thead className="sticky top-0 bg-white dark:bg-slate-900"><tr><th className="table-head">Row</th><th className="table-head">Status</th><th className="table-head">Company</th><th className="table-head">GSTIN</th><th className="table-head">Normalised</th><th className="table-head">Issues</th></tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.id}>
                  <td className="table-cell num">{r.row_no}</td>
                  <td className="table-cell"><Badge tone={STATUS_TONE[r.status] ?? 'slate'}>{r.status}</Badge></td>
                  <td className="table-cell">{String(r.normalized?.name ?? '—')}</td>
                  <td className="table-cell num text-[12px]">{String(r.normalized?.gstin ?? '')}</td>
                  <td className="table-cell text-[11.5px] text-slate-500">{[r.normalized?.phone, r.normalized?.state_code && `state ${r.normalized.state_code}`, r.normalized?.pin, r.normalized?.event_date].filter(Boolean).join(' · ')}</td>
                  <td className="table-cell text-[12px]">{r.errors.map((e) => <div key={e} className="text-alert">{e}</div>)}{r.warnings.map((w) => <div key={w} className="text-amber-700 dark:text-amber-400">{w}</div>)}</td>
                </tr>))}</tbody></table>
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <button className="btn" onClick={() => setBatch(null)}>Back to mapping</button>
            <label className="flex items-center gap-2 text-[12.5px]"><input type="checkbox" checked={includeWarn} onChange={(e) => setIncludeWarn(e.target.checked)} />Include rows with warnings (quarantined GSTINs stay excluded from identity matching)</label>
            <button className="btn-primary ml-auto" disabled={busy || (counts.ok ?? 0) + (includeWarn ? counts.warning ?? 0 : 0) === 0} onClick={commit}>
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <CheckCircle2 className="h-3.5 w-3.5" />}Commit {(counts.ok ?? 0) + (includeWarn ? counts.warning ?? 0 : 0)} rows and resolve
            </button>
          </div>
        </div>
      )}
    </Card>
  )
}

function History({ version }: { version: number }) {
  const [page, setPage] = useState(1)
  const { data, error, loading, reload } = useApi<{ items: Batch[]; total: number }>(`/api/imports?page=${page}&page_size=15&v=${version}`)
  const [target, setTarget] = useState<Batch | null>(null)
  const { toast } = useUi()
  useEffect(() => { reload() }, [version, reload])
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading />
  const items = data?.items ?? []
  return (
    <Card title="Import history" eyebrow="Every file, connector sync, sandbox batch and preset">
      {items.length === 0 ? <Empty>No imports yet.</Empty> : (
        <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">#</th><th className="table-head">When</th><th className="table-head">Source</th><th className="table-head">Channel</th><th className="table-head">File / name</th><th className="table-head">Rows</th><th className="table-head">Accepted</th><th className="table-head">Status</th><th className="table-head">By</th><th className="table-head" /></tr></thead>
          <tbody>{items.map((b) => (
            <tr key={b.id}>
              <td className="table-cell num">{b.id}</td><td className="table-cell text-[12px]">{fmtDate(b.created_at)}</td>
              <td className="table-cell"><Badge>{SOURCE_LABEL[b.source] ?? b.source}</Badge></td><td className="table-cell text-[12px]">{b.channel}</td>
              <td className="table-cell max-w-[220px] truncate text-[12px]">{b.filename}</td><td className="table-cell num">{b.row_count}</td><td className="table-cell num">{b.accepted}</td>
              <td className="table-cell"><Badge tone={b.status === 'committed' ? 'verified' : b.status === 'rolled_back' ? 'alert' : 'slate'}>{b.status.replace('_', ' ')}</Badge></td>
              <td className="table-cell text-[12px] text-slate-500">{b.user_email ?? 'system'}</td>
              <td className="table-cell text-right">{b.status === 'committed' && <button className="btn px-2 py-1 text-[12px]" onClick={() => setTarget(b)}><RotateCcw className="h-3 w-3" />Roll back</button>}</td>
            </tr>))}</tbody></table></div>
      )}
      <Pager page={page} total={data?.total ?? 0} pageSize={15} onPage={setPage} />
      <ConfirmDialog open={!!target} danger needReason title={`Roll back import #${target?.id}?`} confirmLabel="Roll back"
        body={<>All {target?.accepted} records from <b>{target?.filename}</b> are removed and the knowledge graph is rebuilt. Reviewer decisions about those records stop applying.</>}
        onConfirm={async (reason) => { try { await post(`/api/imports/${target!.id}/rollback`, { reason }); toast('Import rolled back'); bumpData(); reload() } catch (e) { toast((e as Error).message, 'err') } }}
        onClose={() => setTarget(null)} />
    </Card>
  )
}

export default function Imports() {
  const [tab, setTab] = useState<'new' | 'history'>('new')
  const [version, setVersion] = useState(0)
  const done = useMemo(() => () => { setVersion((v) => v + 1); setTab('history') }, [])
  return (
    <div>
      <PageHeader eyebrow="Data ingestion" title="Imports" subtitle={<>Bring real exports into SUTRA. Rows are validated (GSTIN checksum, e-mail, phone, PIN, dates, amounts), duplicates are caught by source ID, and every committed record keeps its original row for lineage. A committed batch can be rolled back. <XCircle className="inline h-3 w-3" /> Macro-enabled and legacy Excel files are refused.</>} />
      <Tabs tabs={[{ id: 'new', label: 'New import' }, { id: 'history', label: 'History' }]} value={tab} onChange={setTab} />
      {tab === 'new' ? <Wizard onDone={done} /> : <History version={version} />}
      <p className="mt-4 text-[12px] text-slate-500">Records created here are labelled “Imported file” in the evidence drawer, with the original row and every normalisation step.</p>
    </div>
  )
}
