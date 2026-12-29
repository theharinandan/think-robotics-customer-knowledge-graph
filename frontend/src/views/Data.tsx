import { useRef, useState } from 'react'
import { ArrowRight, CheckCircle2, Download, FileSpreadsheet, Loader2, Upload } from 'lucide-react'
import { bumpData, downloadFrom, upload, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate } from '../lib/format'
import { Link } from '../lib/router'
import { plural, type Info } from '../lib/site'
import { useUi } from '../lib/ui-store'
import { How, Page, Tag } from '../components/site'
import { ErrorBox, Modal, cx } from '../components/ui'

interface Group { what: string; count: number; example: string; row: number }
interface Sheet {
  sheet: string; kind: string | null; label: string | null; rows: number; headers: string[]; mapping: Record<string, string>; fields: string[]; skipped: string | null; unused: string[]; kept: number; lines_joined: number; repeated: number; notes: string[]
  refused: { row?: number; why?: string; reason?: string }[]; refused_total: number; tidied: Group[]; warnings: Group[]
}
interface Read { filename: string; sheets: Sheet[]; kinds: { key: string; label: string }[]; records: number; companies_named: number; products: number; from: string | null; to: string | null; ok: boolean; problem: string | null }
interface Done { records: number; possible_pairs: number; compared: number; customers: number; prospects: number; unresolved: number; products: number; as_of: string }
type Choices = Record<string, { kind?: string; mapping?: Record<string, string> }>

const FIELD: Record<string, string> = {
  external_id: 'Record number', name: 'Company name', gstin: 'GSTIN', email: 'E-mail', phone: 'Phone', city: 'City', area: 'Area', state: 'State', state_code: 'State code', pin: 'PIN code', contact_name: 'Contact person', contact_title: 'Job title', vertical: 'Industry', website: 'Website', event_date: 'Date',
  invoice_no: 'Invoice number', amount: 'Amount', payment_status: 'Payment status', sku: 'Product code', product_name: 'Product', item_name: 'Product', qty: 'Quantity', quantity: 'Quantity', unit_price: 'Price each', price: 'Price', category: 'Category', ticket_no: 'Ticket number', severity: 'Severity', status: 'Status', subject: 'Subject', rfq_no: 'Enquiry number', kind: 'Type', title: 'Headline', url: 'Link', excerpt: 'Summary', hsn: 'HSN code', account_owner: 'Account owner', account_status: 'Account status',
}
const label = (f: string) => FIELD[f] ?? f.charAt(0).toUpperCase() + f.slice(1).replace(/_/g, ' ')

function SheetCard({ s, kinds, busy, onKind, onMap }: { s: Sheet; kinds: Read['kinds']; busy: boolean; onKind: (k: string) => void; onMap: (m: Record<string, string>) => void }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0"><h3 className="text-[16px] font-semibold">{s.sheet}</h3><p className="text-[14.5px] text-slate-600">{s.skipped ?? <>{plural(s.rows, 'row')}{s.lines_joined > 0 && `, joined into ${plural(s.kept, 'invoice')}`}{s.repeated > 0 && `, ${plural(s.repeated, 'repeated row')} left out`}{s.refused_total > 0 && `, ${plural(s.refused_total, 'row')} cannot be used`}</>}</p></div>
        <label className="flex items-center gap-2 text-[14px]"><span className="text-slate-600">Holds</span><select className="input !w-auto" disabled={busy} value={s.kind ?? 'skip'} onChange={(e) => onKind(e.target.value)}>{kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}<option value="skip">Leave this sheet out</option></select></label>
      </div>
      {!s.skipped && <>
        {(s.tidied.length > 0 || s.warnings.length > 0) && <ul className="mt-2.5 flex flex-wrap gap-1.5">{s.tidied.map((g) => <li key={g.what} title={g.example}><Tag>{g.what}: {g.count}</Tag></li>)}{s.warnings.map((g) => <li key={g.what} title={g.example}><Tag tone="amber">{g.what}: {g.count}</Tag></li>)}</ul>}
        <button className="mt-2.5 min-h-8 text-[14px] font-medium text-cobalt" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide the columns' : 'Check the columns'}</button>
        {open && <div className="mt-2 grid gap-x-6 gap-y-2.5 sm:grid-cols-2 lg:grid-cols-3">{s.fields.filter((f) => !['state_code', 'account_owner', 'account_status', 'area', 'website'].includes(f) || s.mapping[f]).map((f) => (
          <label key={f} className="block text-[14px]"><span className="mb-0.5 block text-slate-600">{label(f)}</span><select className="input" disabled={busy} value={s.mapping[f] ?? ''} onChange={(e) => { const m = { ...s.mapping }; if (e.target.value) m[f] = e.target.value; else delete m[f]; onMap(m) }}><option value="">Not in this sheet</option>{s.headers.map((h) => <option key={h}>{h}</option>)}</select></label>))}</div>}
        {open && s.refused.length > 0 && <ul className="mt-3 space-y-1 text-[14px] text-review">{s.refused.slice(0, 8).map((r, i) => <li key={i}>Row {r.row}: {r.why ?? r.reason}</li>)}</ul>}
      </>}
    </li>
  )
}

export default function DataView() {
  const { data: info } = useApi<Info>('/api/data/info')
  const { can } = useAuth()
  const { toast } = useUi()
  const input = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [read, setRead] = useState<Read | null>(null)
  const [choices, setChoices] = useState<Choices>({})
  const [mode, setMode] = useState<'replace' | 'add'>('replace')
  const [busy, setBusy] = useState<'read' | 'load' | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [ask, setAsk] = useState(false)
  const [over, setOver] = useState(false)
  const [done, setDone] = useState<Done | null>(null)
  const may = can('records:import')
  const how = info?.can_replace ? mode : 'add'
  const form = (f: File, c: Choices, m: string) => { const d = new FormData(); d.append('file', f); d.append('mode', m); if (Object.keys(c).length) d.append('choices', JSON.stringify(c)); return d }
  const look = async (f: File, c: Choices, m: string) => {
    setBusy('read'); setErr(null); setDone(null)
    if (info && f.size > info.max_mb * 1024 * 1024) { setErr(`The file is larger than ${info.max_mb} MB. Split it and add the parts one after another.`); setBusy(null); return }
    try { setRead(await upload<Read>('/api/data/read', form(f, c, m))); setFile(f); setChoices(c) } catch (e) { setErr((e as Error).message) } finally { setBusy(null) }
  }
  const pick = (f?: File | null) => { if (f) { setRead(null); void look(f, {}, how) } }
  const load = async () => {
    if (!file) return
    setAsk(false); setBusy('load'); setErr(null)
    try { setDone(await upload<Done>('/api/data/load', form(file, choices, how))); setRead(null); setFile(null); bumpData(); window.scrollTo({ top: 0 }) } catch (e) { setErr((e as Error).message) } finally { setBusy(null) }
  }
  const change = (sheet: string, c: Choices[string]) => { if (file) void look(file, { ...choices, [sheet]: { ...choices[sheet], ...c } }, how) }
  const get = (which: string, name: string) => downloadFrom(`/api/data/file/${which}`, name).catch((e: Error) => toast(e.message, 'err'))
  return (
    <Page title="Upload data" lead="Load your company's Excel or CSV file. The records are tidied and merged, then next needs, leads and territories are worked out again from it.">
      {done && <section role="status" className="card join-in mb-6 border-cobalt p-4 sm:p-5">
        <h2 className="flex items-center gap-2 text-[20px] font-semibold"><CheckCircle2 className="h-5.5 w-5.5 text-cobalt" />Your data is ready</h2>
        <p className="mt-1.5 text-[15px] text-slate-700">{plural(done.records, 'record')} became {plural(done.customers + done.prospects + done.unresolved, 'company', 'companies')}. Of {done.possible_pairs.toLocaleString('en-IN')} possible pairs, {done.compared.toLocaleString('en-IN')} were worth comparing. The site now counts days from {fmtDate(done.as_of)}, the last day in the file.</p>
        <div className="mt-4 flex flex-wrap gap-2"><Link to="/" className="btn-primary">Open the overview<ArrowRight className="h-4 w-4" /></Link><Link to="/merge" className="btn">See how it merged</Link><Link to="/needs" className="btn">Next needs</Link><Link to="/leads" className="btn">Leads</Link></div>
      </section>}

      {may ? <section className="card p-4 sm:p-5">
        {info?.can_replace && <fieldset className="mb-4 flex flex-wrap gap-x-6 gap-y-2 text-[15px]"><legend className="sr-only">What to do with the data that is there</legend>{([['replace', 'Replace the data that is there'], ['add', 'Add to it, such as a new month']] as const).map(([m, t]) => <label key={m} className="flex min-h-8 items-center gap-2"><input type="radio" name="mode" className="h-4.5 w-4.5 accent-[var(--color-cobalt)]" checked={mode === m} disabled={!!busy} onChange={() => { setMode(m); if (file) void look(file, choices, m) }} />{t}</label>)}</fieldset>}
        <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]) }} className={cx('rounded-lg border-2 border-dashed px-4 py-8 text-center transition-colors', over ? 'border-cobalt bg-tint' : 'border-slate-300')}>
          <FileSpreadsheet className="mx-auto h-8 w-8 text-cobalt" aria-hidden />
          <p className="mt-2 text-[16px] font-medium">{file ? file.name : <><span className="max-lg:hidden">Drop your file here, or choose it</span><span className="lg:hidden">Choose your file</span></>}</p>
          <p className="text-[14px] text-slate-500">Excel (.xlsx) or CSV, up to {info?.max_mb ?? 10} MB</p>
          <button className="btn-primary mt-4" disabled={!!busy} onClick={() => input.current?.click()}>{busy === 'read' ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}{busy === 'read' ? 'Reading the file' : file ? 'Choose another file' : 'Choose a file'}</button>
          <input ref={input} type="file" accept=".xlsx,.xlsm,.csv" className="sr-only" aria-label="Data file" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} />
        </div>
        <div className="mt-3 flex flex-wrap gap-2"><button className="btn" onClick={() => get('template', 'SUTRA_template.xlsx')}><Download className="h-4 w-4" />Empty template</button><button className="btn" onClick={() => get('sample', 'SUTRA_sample_month.xlsx')}><Download className="h-4 w-4" />Sample month (synthetic)</button><button className="btn" onClick={() => get('year', 'SUTRA_sample_year.xlsx')}><Download className="h-4 w-4" />Sample 12 months (synthetic)</button></div>
      </section> : <p className="text-[15px]">Your role can look at the data but not load a file. Ask a sales manager.</p>}
      {err && <div className="mt-4"><ErrorBox error={err} /></div>}

      {read && <section className="card mt-6 overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-4 py-4 sm:px-5">
          <div><h2 className="text-[17px] font-semibold">{read.ok ? 'What we understood' : read.problem}</h2>{read.ok && <p className="text-[14.5px] text-slate-600">{plural(read.records, 'record')}, {plural(read.companies_named, 'company name')} before merging, {plural(read.products, 'product')}{read.from && `, orders from ${fmtDate(read.from)} to ${fmtDate(read.to)}`}</p>}</div>
          <button className="btn-primary !min-h-11 px-5" disabled={!read.ok || !!busy} onClick={() => (how === 'replace' ? setAsk(true) : void load())}>{busy === 'load' && <Loader2 className="h-4 w-4 animate-spin" />}{busy === 'load' ? 'Merging and working it out' : 'Load and analyse'}</button>
        </div>
        <ul className="divide-y divide-slate-100">{read.sheets.map((s) => <SheetCard key={s.sheet} s={s} kinds={read.kinds} busy={!!busy} onKind={(k) => change(s.sheet, { kind: k, mapping: undefined })} onMap={(m) => change(s.sheet, { kind: s.kind ?? undefined, mapping: m })} />)}</ul>
      </section>}

      {info && <section className="card mt-6 p-4 sm:p-5"><h2 className="text-[17px] font-semibold">Loaded now</h2><p className="mt-1 text-[14.5px] text-slate-600">{info.sample ? 'Synthetic sample data' : info.file ?? 'Your data'}{info.loaded_at && !info.sample && `, loaded ${fmtDate(info.loaded_at)}`}. {plural(info.records, 'record')}, {plural(info.products, 'product')}{info.from && `, orders from ${fmtDate(info.from)} to ${fmtDate(info.to)}`}.</p><ul className="mt-3 flex flex-wrap gap-1.5">{info.sources.map((s) => <li key={s.key}><Tag>{s.label}: {s.records}</Tag></li>)}</ul></section>}
      <div className="mt-6"><How title="What the file should hold"><p>One workbook with a sheet for each kind of record. Only a company name is needed in each row; everything else makes the answers better. Your own column names are fine.</p><ul className="mt-3 list-disc space-y-1.5 pl-5"><li><span className="font-medium">Orders and invoices:</span> date, company, product, quantity, price. Needed for next needs.</li><li><span className="font-medium">Customers:</span> GSTIN, phone, e-mail, city, PIN code, industry.</li><li><span className="font-medium">Enquiries:</span> date, company, product. Needed for leads.</li><li><span className="font-medium">Support tickets, public information and a price list</span> are optional.</li></ul></How></div>
      <Modal open={ask} title="Replace the loaded data?" onClose={() => setAsk(false)} footer={<><button className="btn" onClick={() => setAsk(false)}>Cancel</button><button className="btn-primary" onClick={() => void load()}>Replace and analyse</button></>}><p className="text-[15px]">The {info?.records.toLocaleString('en-IN')} records loaded now, and decisions made on them, are removed and replaced by {read?.records.toLocaleString('en-IN')} records from {file?.name}. If the new file fails, nothing changes.</p></Modal>
    </Page>
  )
}
