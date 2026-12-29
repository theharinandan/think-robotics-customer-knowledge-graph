import { useCallback, useEffect, useRef, useState } from 'react'
import { ExternalLink, Loader2, RefreshCw } from 'lucide-react'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { plural, type Part } from '../lib/site'
import { useUi } from '../lib/ui-store'
import { How, Page, Parts, Pills, Tag } from '../components/site'
import { Tender } from '../components/Tender'
import { Empty, ErrorBox, Loading } from '../components/ui'

interface Item { id: number; title: string; summary: string; url: string; source: string; date: string; saved: boolean; company: string | null; kind: string | null; city: string | null; products: string[]; parts: Part[]; score: number; days: number; account: { account_id: number; name: string } | null; also_in?: string[] }
interface Board { new: Item[]; ours: Item[]; read: number; not_related: number; read_at: string | null; stale: boolean; apis: string[]; sources: { name: string; status: string | null }[] }
type Tab = 'new' | 'ours' | 'tender'

function NewsItem({ x, busy, onSave, onHide, can }: { x: Item; busy: boolean; onSave: () => void; onHide: () => void; can: boolean }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="px-4 py-4 sm:px-5">
      <div className="flex items-start justify-between gap-4">
        <div className="min-w-0"><h3 className="text-[17px] font-semibold leading-snug">{x.account && x.kind === null ? x.account.name : x.company ?? x.account?.name}</h3><div className="mt-1 flex flex-wrap gap-1.5">{x.kind && <Tag tone="accent">{x.kind}</Tag>}{x.city && <Tag>{x.city}</Tag>}{x.products.map((p) => <Tag key={p}>{p}</Tag>)}</div></div>
        <button onClick={() => setOpen(!open)} aria-expanded={open} className="shrink-0 text-right" title="See the points"><span className="num block text-[22px] font-semibold leading-none">{x.score}</span><span className="text-[13px] text-cobalt underline-offset-2 hover:underline">of 100</span></button>
      </div>
      <p className="mt-2 text-[15px]">{x.title}</p>
      <p className="mt-1 text-[14px] text-slate-500">{x.source}, {fmtDate(x.date)}{!!x.also_in?.length && `. Also in ${x.also_in.join(', ')}`} <a href={x.url} target="_blank" rel="noreferrer" className="link ml-1.5 inline-flex items-center gap-1">Read it <ExternalLink className="h-3.5 w-3.5" /></a></p>
      {open && <div className="mt-3 rounded-md bg-slate-50 p-3.5"><Parts parts={x.parts} /></div>}
      <div className="mt-3 flex flex-wrap gap-2">
        {x.account ? <Link to={`/companies/${x.account.account_id}`} className="btn">Open {x.account.name}</Link> : can && <><button className="btn-primary" disabled={busy} onClick={onSave}>Add to leads</button><button className="btn" disabled={busy} onClick={onHide}>Not for us</button></>}
      </div>
    </li>
  )
}

export default function Radar() {
  const { data: d, error, reload } = useApi<Board>('/api/newsradar')
  const { can } = useAuth()
  const { toast } = useUi()
  const { search } = useRouter()
  const [tab, setTab] = useState<Tab>(search.get('tab') === 'tender' ? 'tender' : 'new')
  const [reading, setReading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<string | null>(null)
  const act = can('signals:act')
  const auto = useRef(false)
  const read = useCallback(async (quiet: boolean) => {
    setReading(true); setFailed(null)
    try {
      const r = await post<{ added: number; sources: number; failed: { name: string }[] }>('/api/newsradar/refresh', {})
      reload()
      if (r.failed.length === r.sources) setFailed('No news site could be reached. Check the internet connection and try again.')
      else if (!quiet) toast(r.added ? `${plural(r.added, 'new article')} read` : 'Nothing new since the last look')
    } catch (e) { if (!quiet) toast((e as Error).message, 'warn') } finally { setReading(false) }
  }, [reload, toast])
  useEffect(() => { if (d?.stale && act && !auto.current) { auto.current = true; void read(true) } }, [d, act, read])
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Opening Project Radar" />
  const save = async (x: Item) => { setBusy(true); try { const r = await post<{ name: string }>(`/api/newsradar/${x.id}/save`, {}); bumpData(); toast(`${r.name} is in Lead discovery`) } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) } }
  const hide = async (x: Item) => { setBusy(true); try { await post(`/api/newsradar/${x.id}/hide`, {}); reload() } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) } }
  const rows = tab === 'ours' ? d.ours : d.new
  return (
    <Page title="Project Radar" lead="Reads business news and finds companies that may need robotics hardware: new funding, a new plant, a tender, a grant or a launch."
      action={tab !== 'tender' && act && <button className="btn-primary" disabled={reading} onClick={() => void read(false)}>{reading ? <Loader2 className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}{reading ? 'Reading the news' : 'Read the latest news'}</button>}>
      <Pills label="Part" value={tab} onChange={setTab} items={[{ id: 'new', label: 'Possible new customers', count: d.new.length }, { id: 'ours', label: 'News on our customers', count: d.ours.length }, { id: 'tender', label: 'Read a tender' }]} />
      <div className="mt-3">
        {tab === 'tender' ? <Tender /> : (
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] lg:items-start">
            <section className="card overflow-hidden">
              {failed && <p className="border-b border-hairline bg-amber-100 px-4 py-3 text-[14.5px] text-amber-900 sm:px-5">{failed}</p>}
              {rows.length ? <ul className="divide-y divide-slate-100">{rows.map((x) => <NewsItem key={x.id} x={x} can={act} busy={busy} onSave={() => void save(x)} onHide={() => void hide(x)} />)}</ul>
                : <div className="p-4"><Empty>{reading ? 'Reading the news now.' : tab === 'ours' ? 'None of your customers is named in the news we read.' : 'No possible customer in the news right now.'}</Empty></div>}
            </section>
            <div className="space-y-6">
              <section className="card p-4 text-[14.5px] sm:p-5"><h2 className="text-[17px] font-semibold">What was read</h2><p className="mt-1 text-slate-600">{plural(d.read, 'article')} kept from {plural(d.sources.length + d.apis.length, 'source')}{d.read_at && `, last read ${new Date(d.read_at).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}`}. {plural(d.not_related, 'was', 'were')} not about a company that needs our products.</p>
                <ul className="mt-3 space-y-1.5">{[...d.sources, ...d.apis.map((a) => ({ name: a, status: 'ok' }))].map((s) => <li key={s.name} className="flex justify-between gap-3"><span>{s.name}</span><span className={s.status?.startsWith('error') ? 'text-review' : 'text-slate-500'}>{!s.status ? 'Not read yet' : s.status.startsWith('error') ? 'No answer' : 'Read'}</span></li>)}</ul></section>
              <How><ol className="list-decimal space-y-2 pl-5"><li><span className="font-medium">Read.</span> Public feeds of Indian business and technology sites. A news API (NewsAPI or GNews) is added when its key is set on the server.</li><li><span className="font-medium">Sort.</span> Fixed word rules find what happened and whether it is close to what we sell. Food, finance and the like are dropped.</li><li><span className="font-medium">Name.</span> The company is taken from the headline. With no clear name, the item is dropped, never guessed.</li><li><span className="font-medium">Check.</span> The name is compared with your customers, so a customer shows up as news on them and not as new.</li><li><span className="font-medium">Score.</span> 50 for the event and its age, 35 for being close to our products, 15 for naming a product or a city. We set these limits.</li></ol><p className="mt-3 text-slate-600">Headlines are reported by others and not checked. Read the article before you call. Nothing about your customers is sent to the news sites.</p></How>
            </div>
          </div>)}
      </div>
    </Page>
  )
}
