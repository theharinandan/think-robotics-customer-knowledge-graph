import { useState } from 'react'
import { CheckCircle2, Copy, ExternalLink, Link2, Loader2, Play, Plus, RefreshCw, RotateCw, Trash2, XCircle } from 'lucide-react'
import { bumpData, del, post, useApi } from '../lib/api'
import { SOURCE_LABEL, fmtDate } from '../lib/format'
import { useUi } from '../lib/ui-store'
import { Badge, Card, ConfirmDialog, Empty, ErrorBox, Loading, Modal, PageHeader, Tabs, cx } from '../components/ui'

interface Connector { id: number; name: string; provider: string; source: string; config: Record<string, unknown>; secret_env: string | null; enabled: boolean; schedule_minutes: number | null; cursor: string | null; last_sync_at: string | null; last_status: string | null; credential_present: boolean }
interface ConnResp { items: Connector[]; providers: Record<string, string>; sources: string[]; note: string }
interface RunResult { status: string; fetched: number; ingested: number; skipped: number; pages: number; errors: string[]; sample: Record<string, unknown>[] }
interface WSource { id: number; slug: string; name: string; signature_scheme: string; secret_env: string | null; secret: string | null; enabled: boolean; url: string; stats: Record<string, number> }
interface WEvent { id: number; event_id: string; event_type: string; received_at: string; processed_at: string | null; signature_valid: boolean; status: string; attempts: number; error: string | null; record_ids: string[]; slug: string }
interface NewsSource { id: number; name: string; url: string; enabled: boolean; last_fetched_at: string | null; last_status: string | null }
interface NewsItem { id: number; title: string; url: string; published_at: string | null; kinds: string[]; status: string; matched_account_id: number | null; matched_account_name: string | null; match_score: number | null; match_detail: { reason?: string }; source_name: string | null; record_id: string | null }

const TEMPLATES: Record<string, Record<string, unknown>> = {
  generic_rest: {
    base_url: 'https://crm.example.com/api/v1', path: '/companies', auth: { type: 'bearer' },
    pagination: { type: 'page', page_param: 'page', size_param: 'per_page', page_size: 100 }, records_path: 'data',
    incremental: { param: 'updated_since', record_field: 'updated_at' }, rate_limit_per_sec: 2,
    field_map: { external_id: 'id', name: 'name', gstin: 'gstin', email: 'email', phone: 'phone', city: 'city', pin: 'pincode', event_date: 'updated_at' },
  },
  shopify: { shop: 'your-store', resource: 'orders', api_version: '2026-10', page_size: 50 },
  zoho_desk: { domain: 'desk.zoho.in', org_id: '0000000', page_size: 100 },
}

function ConnectorForm({ open, onClose, providers, sources, onSaved }: { open: boolean; onClose: () => void; providers: Record<string, string>; sources: string[]; onSaved: () => void }) {
  const [name, setName] = useState('')
  const [provider, setProvider] = useState('generic_rest')
  const [source, setSource] = useState('CRM_MASTER')
  const [secretEnv, setSecretEnv] = useState('')
  const [cfg, setCfg] = useState(JSON.stringify(TEMPLATES.generic_rest, null, 2))
  const [schedule, setSchedule] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const save = async () => {
    setErr(null)
    let parsed: Record<string, unknown>
    try { parsed = JSON.parse(cfg) } catch { setErr('Configuration is not valid JSON'); return }
    try {
      await post('/api/connectors', { name, provider, source, config: parsed, secret_env: secretEnv || null, enabled: !!schedule, schedule_minutes: schedule ? Number(schedule) : null })
      onSaved(); onClose()
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Modal open={open} onClose={onClose} title="Add connector" wide footer={<><button className="btn" onClick={onClose}>Cancel</button><button className="btn-primary" onClick={save} disabled={name.length < 2}>Save connector</button></>}>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="block"><span className="eyebrow mb-1 block">Name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Zoho CRM accounts" /></label>
        <label className="block"><span className="eyebrow mb-1 block">Provider</span>
          <select className="input" value={provider} onChange={(e) => { setProvider(e.target.value); setCfg(JSON.stringify(TEMPLATES[e.target.value] ?? {}, null, 2)); if (e.target.value === 'zoho_desk') setSource('SUPPORT_TICKET'); if (e.target.value === 'shopify') setSource('ERP_GST_INVOICE') }}>
            {Object.entries(providers).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label className="block"><span className="eyebrow mb-1 block">Lands as source</span>
          <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>{sources.map((s) => <option key={s} value={s}>{SOURCE_LABEL[s]}</option>)}</select></label>
        <label className="block"><span className="eyebrow mb-1 block">Credential env var (server)</span><input className="input font-mono" value={secretEnv} onChange={(e) => setSecretEnv(e.target.value.toUpperCase())} placeholder="CRM_API_TOKEN" /></label>
        <label className="block md:col-span-2"><span className="eyebrow mb-1 block">Sync every N minutes (blank = manual only)</span><input className="input" type="number" min={5} value={schedule} onChange={(e) => setSchedule(e.target.value)} /></label>
        <label className="block md:col-span-2"><span className="eyebrow mb-1 block">Configuration (JSON, no secrets)</span><textarea className="input min-h-[240px] font-mono text-[12px]" value={cfg} onChange={(e) => setCfg(e.target.value)} spellCheck={false} /></label>
      </div>
      <p className="mt-2 text-[12px] text-slate-500">The credential itself is never typed here. Put it in the server's environment under the variable name above. <b>field_map</b> maps SUTRA fields to JSON paths (dot notation) in each API record.</p>
      {err && <div className="mt-2"><ErrorBox error={err} /></div>}
    </Modal>
  )
}

function Connectors() {
  const { data, error, loading, reload } = useApi<ConnResp>('/api/connectors')
  const { toast } = useUi()
  const [form, setForm] = useState(false)
  const [busy, setBusy] = useState<number | null>(null)
  const [result, setResult] = useState<{ id: number; kind: string; r: RunResult } | null>(null)
  const [delTarget, setDelTarget] = useState<Connector | null>(null)
  const run = async (c: Connector, kind: 'test' | 'sync') => {
    setBusy(c.id)
    try { const r = await post<RunResult>(`/api/connectors/${c.id}/${kind}`, {}); setResult({ id: c.id, kind, r }); if (kind === 'sync') bumpData(); reload() }
    catch (e) { toast((e as Error).message, 'err') } finally { setBusy(null) }
  }
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading />
  return (
    <Card title="API connectors" eyebrow={data?.note} action={<button className="btn-primary" onClick={() => setForm(true)}><Plus className="h-3.5 w-3.5" />Add connector</button>}>
      {(data?.items ?? []).length === 0 ? (
        <Empty>No connectors yet. Nothing is connected to a live CRM, ERP, store or help desk. Add one with credentials issued by the system's owner, or use <b>Imports</b> for file exports.</Empty>
      ) : (
        <div className="space-y-2">
          {data!.items.map((c) => (
            <div key={c.id} className="rounded-lg border border-hairline p-3 dark:border-slate-800">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13.5px] font-semibold">{c.name}</span><Badge>{data!.providers[c.provider] ?? c.provider}</Badge><Badge tone="cobalt">→ {SOURCE_LABEL[c.source]}</Badge>
                {c.secret_env && <Badge tone={c.credential_present ? 'verified' : 'alert'} mono>{c.secret_env}: {c.credential_present ? 'set' : 'missing'}</Badge>}
                {c.schedule_minutes ? <Badge>every {c.schedule_minutes} min</Badge> : <Badge>manual</Badge>}
                <div className="ml-auto flex gap-1.5">
                  <button className="btn px-2 py-1 text-[12px]" disabled={busy === c.id} onClick={() => void run(c, 'test')}>{busy === c.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}Test</button>
                  <button className="btn px-2 py-1 text-[12px]" disabled={busy === c.id} onClick={() => void run(c, 'sync')}><RefreshCw className="h-3 w-3" />Sync now</button>
                  <button className="btn px-2 py-1 text-[12px] text-red-600" onClick={() => setDelTarget(c)} aria-label="Delete connector"><Trash2 className="h-3 w-3" /></button>
                </div>
              </div>
              <div className="mt-1 text-[12px] text-slate-500">Last sync {c.last_sync_at ? fmtDate(c.last_sync_at) : 'never'} · status {c.last_status ?? '—'} · watermark <span className="num">{c.cursor ?? '—'}</span></div>
              {result?.id === c.id && (
                <div className={cx('mt-2 rounded-lg px-3 py-2 text-[12px]', result.r.status === 'success' ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-red-50 text-red-800 dark:bg-red-950/40 dark:text-red-300')}>
                  {result.kind === 'test' ? 'Test' : 'Sync'} {result.r.status}: fetched {result.r.fetched}, ingested {result.r.ingested}, skipped {result.r.skipped}, pages {result.r.pages}
                  {result.r.errors.map((e) => <div key={e}>{e}</div>)}
                  {result.kind === 'test' && result.r.sample.length > 0 && <pre className="mt-1 max-h-40 overflow-auto text-[11px]">{JSON.stringify(result.r.sample, null, 2)}</pre>}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
      {data && <ConnectorForm open={form} onClose={() => setForm(false)} providers={data.providers} sources={data.sources} onSaved={() => { toast('Connector saved'); reload() }} />}
      <ConfirmDialog open={!!delTarget} danger title={`Delete ${delTarget?.name}?`} confirmLabel="Delete" body="Its sync history is removed. Records it already imported stay (roll them back from Imports if needed)."
        onConfirm={async () => { await del(`/api/connectors/${delTarget!.id}`); reload() }} onClose={() => setDelTarget(null)} />
    </Card>
  )
}

function Webhooks() {
  const { data, error, loading, reload } = useApi<{ items: WSource[]; event_types: string[] }>('/api/webhook-sources')
  const [filter, setFilter] = useState('')
  const events = useApi<{ items: WEvent[]; total: number }>(`/api/webhook-events?page_size=50${filter ? `&status=${filter}` : ''}`)
  const { toast } = useUi()
  const [form, setForm] = useState(false)
  const [slug, setSlug] = useState('')
  const [name, setName] = useState('')
  const [scheme, setScheme] = useState('hmac_sha256')
  const [secretEnv, setSecretEnv] = useState('')
  const [created, setCreated] = useState<{ secret: string; url: string } | null>(null)
  const create = async () => {
    try {
      const r = await post<WSource & { signing_secret: string | null }>('/api/webhook-sources', { slug, name, signature_scheme: scheme, secret_env: secretEnv || null })
      setForm(false); reload()
      if (r.signing_secret) setCreated({ secret: r.signing_secret, url: r.url })
    } catch (e) { toast((e as Error).message, 'err') }
  }
  const replay = async (e: WEvent) => {
    try { const r = await post<{ status: string }>(`/api/webhook-events/${e.id}/replay`, {}); toast(`Replay ${r.status}`, r.status === 'processed' ? 'ok' : 'warn'); events.reload(); bumpData() }
    catch (x) { toast((x as Error).message, 'err') }
  }
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading />
  return (
    <div className="space-y-4">
      <Card title="Webhook endpoints" eyebrow="Signed inbound events: customer, order, invoice, ticket and RFQ" action={<button className="btn-primary" onClick={() => setForm(true)}><Plus className="h-3.5 w-3.5" />Add endpoint</button>}>
        {(data?.items ?? []).length === 0 ? <Empty>No webhook endpoints. Create one per sending system, then configure that system to POST signed events to its URL.</Empty> : (
          <table className="w-full"><thead><tr><th className="table-head">Endpoint</th><th className="table-head">Signature</th><th className="table-head">Secret</th><th className="table-head">Processed</th><th className="table-head">Failed</th><th className="table-head">Rejected</th></tr></thead>
            <tbody>{data!.items.map((w) => (
              <tr key={w.id} className={cx(!w.enabled && 'opacity-50')}>
                <td className="table-cell"><div className="font-medium">{w.name}</div><div className="num text-[11px] text-slate-500">{w.url}</div></td>
                <td className="table-cell"><Badge>{w.signature_scheme}</Badge></td>
                <td className="table-cell num text-[11.5px]">{w.secret_env ? `env ${w.secret_env}` : w.secret ?? '—'}</td>
                <td className="table-cell num">{w.stats.processed}</td><td className="table-cell num text-alert">{w.stats.failed}</td><td className="table-cell num">{w.stats.rejected}</td>
              </tr>))}</tbody></table>
        )}
        <details className="mt-3 text-[12px] text-slate-500"><summary className="cursor-pointer">Signing format and event types</summary>
          <p className="mt-2">Header <code className="num">X-Sutra-Signature: t=&lt;unix&gt;,v1=&lt;hex HMAC-SHA256(secret, "t.body")&gt;</code>. Timestamps older than 5 minutes are rejected. Body: <code className="num">{'{"id": "evt_…", "type": "order.created", "data": {…}}'}</code>. Repeated ids are acknowledged once and ignored. Event types: {data?.event_types.join(', ')}.</p></details>
      </Card>
      <Card title="Event log" eyebrow="Failed events can be fixed upstream and replayed" action={
        <select className="input w-40 py-1" value={filter} onChange={(e) => setFilter(e.target.value)}><option value="">All</option><option value="processed">Processed</option><option value="failed">Failed</option><option value="rejected">Rejected</option></select>}>
        {(events.data?.items ?? []).length === 0 ? <Empty>No events received yet.</Empty> : (
          <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">Received</th><th className="table-head">Endpoint</th><th className="table-head">Event</th><th className="table-head">Type</th><th className="table-head">Status</th><th className="table-head">Attempts</th><th className="table-head">Detail</th><th className="table-head" /></tr></thead>
            <tbody>{events.data!.items.map((e) => (
              <tr key={e.id}>
                <td className="table-cell text-[12px]">{fmtDate(e.received_at)}</td><td className="table-cell text-[12px]">{e.slug}</td>
                <td className="table-cell num max-w-[160px] truncate text-[11.5px]">{e.event_id}</td><td className="table-cell text-[12px]">{e.event_type}</td>
                <td className="table-cell"><Badge tone={e.status === 'processed' ? 'verified' : e.status === 'failed' ? 'alert' : 'slate'}>{e.status === 'processed' ? <CheckCircle2 className="h-3 w-3" /> : <XCircle className="h-3 w-3" />}{e.status}</Badge></td>
                <td className="table-cell num">{e.attempts}</td>
                <td className="table-cell max-w-[260px] text-[11.5px] text-slate-500">{e.error ?? e.record_ids.join(', ')}</td>
                <td className="table-cell">{e.status === 'failed' && <button className="btn px-2 py-1 text-[12px]" onClick={() => void replay(e)}><RotateCw className="h-3 w-3" />Replay</button>}</td>
              </tr>))}</tbody></table></div>
        )}
      </Card>
      <Modal open={form} onClose={() => setForm(false)} title="Add webhook endpoint" footer={<><button className="btn" onClick={() => setForm(false)}>Cancel</button><button className="btn-primary" onClick={create}>Create</button></>}>
        <div className="space-y-3">
          <label className="block"><span className="eyebrow mb-1 block">Name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Website RFQ form" /></label>
          <label className="block"><span className="eyebrow mb-1 block">URL slug</span><input className="input font-mono" value={slug} onChange={(e) => setSlug(e.target.value.toLowerCase())} placeholder="website-rfq" /></label>
          <label className="block"><span className="eyebrow mb-1 block">Signature scheme</span><select className="input" value={scheme} onChange={(e) => setScheme(e.target.value)}><option value="hmac_sha256">SUTRA HMAC-SHA256 (recommended)</option><option value="shopify">Shopify (X-Shopify-Hmac-Sha256)</option><option value="none">None (development only)</option></select></label>
          <label className="block"><span className="eyebrow mb-1 block">Secret env var (optional; otherwise SUTRA generates one)</span><input className="input font-mono" value={secretEnv} onChange={(e) => setSecretEnv(e.target.value.toUpperCase())} /></label>
        </div>
      </Modal>
      <Modal open={!!created} onClose={() => setCreated(null)} title="Copy the signing secret now" footer={<button className="btn-primary" onClick={() => setCreated(null)}>Done</button>}>
        <p className="text-[13px] text-slate-600 dark:text-slate-300">It will not be shown again. Configure the sending system with this secret and URL.</p>
        <div className="mt-3 space-y-2">
          {created && [['Secret', created.secret], ['URL', created.url]].map(([k, v]) => (
            <div key={k} className="flex items-center gap-2"><span className="w-14 text-[12px] text-slate-500">{k}</span><code className="num flex-1 break-all rounded bg-slate-50 px-2 py-1 text-[12px] dark:bg-slate-800">{v}</code>
              <button className="btn px-2 py-1" onClick={() => { void navigator.clipboard.writeText(v); toast('Copied') }} aria-label={`Copy ${k}`}><Copy className="h-3 w-3" /></button></div>
          ))}
        </div>
      </Modal>
    </div>
  )
}

function News() {
  const sources = useApi<{ items: NewsSource[] }>('/api/news/sources')
  const [status, setStatus] = useState('unverified')
  const items = useApi<{ items: NewsItem[]; total: number; notice: string }>(`/api/news/items?page_size=100${status ? `&status=${status}` : ''}`)
  const { toast } = useUi()
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState<number | null>(null)
  const [linkFor, setLinkFor] = useState<NewsItem | null>(null)
  const [company, setCompany] = useState('')
  const add = async () => {
    try { await post('/api/news/sources', { name, url }); setName(''); setUrl(''); sources.reload() } catch (e) { toast((e as Error).message, 'err') }
  }
  const fetchNow = async (s: NewsSource) => {
    setBusy(s.id)
    try { const r = await post<{ status: string; added?: number; duplicates?: number; auto_linked?: number; error?: string }>(`/api/news/sources/${s.id}/fetch`, {})
      toast(r.status === 'ok' ? `${r.added} new · ${r.duplicates} duplicate · ${r.auto_linked} auto-linked` : `Fetch failed: ${r.error}`, r.status === 'ok' ? 'ok' : 'err')
      sources.reload(); items.reload(); bumpData() } finally { setBusy(null) }
  }
  const link = async (it: NewsItem, accountId: number | null, companyName?: string) => {
    try { await post(`/api/news/items/${it.id}/link`, accountId ? { account_id: accountId } : { company_name: companyName }); toast('Linked as unverified public evidence'); items.reload(); bumpData(); setLinkFor(null) }
    catch (e) { toast((e as Error).message, 'err') }
  }
  return (
    <div className="space-y-4">
      <Card title="News feeds" eyebrow="RSS / Atom feeds you are allowed to use. SUTRA ships with none.">
        <div className="mb-3 grid gap-2 md:grid-cols-[1fr_2fr_auto]">
          <input className="input" placeholder="Feed name" value={name} onChange={(e) => setName(e.target.value)} />
          <input className="input" placeholder="https://publisher.example.com/feed.xml" value={url} onChange={(e) => setUrl(e.target.value)} />
          <button className="btn-primary" disabled={!name || !url.startsWith('http')} onClick={add}><Plus className="h-3.5 w-3.5" />Add feed</button>
        </div>
        {(sources.data?.items ?? []).length === 0 ? <Empty>No feeds configured, so no news is being collected.</Empty> : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">{sources.data!.items.map((s) => (
            <li key={s.id} className={cx('flex flex-wrap items-center gap-2 py-2 text-[13px]', !s.enabled && 'opacity-50')}>
              <span className="font-medium">{s.name}</span><span className="num truncate text-[11.5px] text-slate-500">{s.url}</span>
              <span className="ml-auto text-[12px] text-slate-500">{s.last_fetched_at ? `${fmtDate(s.last_fetched_at)} · ${s.last_status}` : 'never fetched'}</span>
              <button className="btn px-2 py-1 text-[12px]" disabled={busy === s.id || !s.enabled} onClick={() => void fetchNow(s)}>{busy === s.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}Fetch</button>
            </li>))}</ul>
        )}
      </Card>
      <Card title="Collected items" eyebrow={items.data?.notice} action={
        <select className="input w-40 py-1" value={status} onChange={(e) => setStatus(e.target.value)}><option value="unverified">Awaiting review</option><option value="linked">Linked</option><option value="dismissed">Dismissed</option><option value="">All</option></select>}>
        {(items.data?.items ?? []).length === 0 ? <Empty>No news items in this view.</Empty> : (
          <ul className="space-y-2">{items.data!.items.map((it) => (
            <li key={it.id} className="rounded-lg border border-hairline p-3 dark:border-slate-800">
              <div className="flex flex-wrap items-start gap-2">
                <a href={it.url} target="_blank" rel="noopener noreferrer nofollow" className="text-[13.5px] font-medium hover:text-cobalt">{it.title} <ExternalLink className="inline h-3 w-3" /></a>
                <span className="ml-auto text-[11.5px] text-slate-500">{it.source_name} · {it.published_at ? fmtDate(it.published_at) : 'no date'}</span>
              </div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">{it.kinds.map((k) => <Badge key={k} tone="teal">{k}</Badge>)}<Badge tone="review">Unverified report</Badge>
                {it.matched_account_name && <span className="text-[12px] text-slate-500">Possible match: <b>{it.matched_account_name}</b> ({Math.round((it.match_score ?? 0) * 100)}%, {it.match_detail.reason})</span>}</div>
              {it.status === 'unverified' && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {it.matched_account_id && <button className="btn px-2 py-1 text-[12px]" onClick={() => void link(it, it.matched_account_id)}><Link2 className="h-3 w-3" />Link to {it.matched_account_name}</button>}
                  <button className="btn px-2 py-1 text-[12px]" onClick={() => { setLinkFor(it); setCompany('') }}><Plus className="h-3 w-3" />Create prospect</button>
                  <button className="btn px-2 py-1 text-[12px]" onClick={async () => { await post(`/api/news/items/${it.id}/dismiss`, {}); items.reload() }}>Dismiss</button>
                </div>
              )}
            </li>))}</ul>
        )}
      </Card>
      <Modal open={!!linkFor} onClose={() => setLinkFor(null)} title="Create a prospect from this report" footer={<><button className="btn" onClick={() => setLinkFor(null)}>Cancel</button><button className="btn-primary" disabled={company.trim().length < 2} onClick={() => void link(linkFor!, null, company)}>Create prospect</button></>}>
        <p className="text-[12.5px] text-slate-500">{linkFor?.title}</p>
        <label className="mt-3 block"><span className="eyebrow mb-1 block">Company named in the report</span><input className="input" value={company} onChange={(e) => setCompany(e.target.value)} autoFocus /></label>
      </Modal>
    </div>
  )
}

export default function Integrations() {
  const [tab, setTab] = useState<'connectors' | 'webhooks' | 'news'>('connectors')
  return (
    <div>
      <PageHeader eyebrow="Data ingestion" title="Integrations" subtitle="Pull from source-system APIs, receive signed webhooks, and collect public news. Nothing here is connected until an administrator adds it with real credentials. SUTRA never claims a live connection it does not have." />
      <Tabs tabs={[{ id: 'connectors', label: 'API connectors' }, { id: 'webhooks', label: 'Webhooks' }, { id: 'news', label: 'News intelligence' }]} value={tab} onChange={setTab} />
      {tab === 'connectors' && <Connectors />}
      {tab === 'webhooks' && <Webhooks />}
      {tab === 'news' && <News />}
    </div>
  )
}
