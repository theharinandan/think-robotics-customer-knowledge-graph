import { useState } from 'react'
import { AlertTriangle, ChevronDown, ExternalLink } from 'lucide-react'
import type { Need } from '../lib/site'
import { inr } from '../lib/format'
import { Link } from '../lib/router'
import { Reasons, Tag } from './site'
import { Ring } from './visual'
import { cx } from './ui'

/** One thing a customer probably needs next. The reasons stay one tap away. */
export function NeedCard({ n, withCompany, start }: { n: Need; withCompany?: boolean; start?: boolean }) {
  const [open, setOpen] = useState(!!start)
  return (
    <li className="min-w-0 px-4 py-4 sm:px-5">
      <div className="flex items-start gap-3.5">
        <Ring value={n.sure} size={54} text={`${n.sure}%`} label={`${n.sure}% likely`} />
        <div className="min-w-0 flex-1">
          {withCompany && <Link to={`/companies/${n.account_id}`} className="text-[16px] font-semibold leading-snug hover:underline">{n.account}</Link>}
          <div className={withCompany ? 'text-[15px]' : 'text-[16px] font-semibold leading-snug'}>{n.qty > 1 && <span className="num">{n.qty} × </span>}{n.name}</div>
          <div className="mt-1.5 flex flex-wrap gap-1.5">{n.reasons.map((r) => <Tag key={r.kind} tone="accent">{r.label}</Tag>)}{withCompany && n.city && <Tag>{n.city}</Tag>}</div>
        </div>
        <div className="num shrink-0 text-right text-[16px] font-semibold">{inr(n.value)}</div>
      </div>
      {n.first_fix && <p className="mt-2 flex gap-1.5 text-[14px] text-review"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />Fix this first: {n.first_fix.text}</p>}
      {!open && <p className="mt-2 text-[14.5px] text-slate-600">{n.reasons[0].text}</p>}
      {open && <div className="mt-3 border-l border-slate-300 pl-3.5"><Reasons reasons={n.reasons} />
        {!!n.peers?.length && <p className="mt-3 text-[14px] text-slate-600">Bought by {n.peers.map((p, i) => <span key={p.account_id}>{i > 0 && ', '}<Link to={`/companies/${p.account_id}`} className="link">{p.name}</Link></span>)}</p>}
        {n.url && <a href={n.url} target="_blank" rel="noreferrer" className="link mt-2 inline-flex items-center gap-1 text-[14px]">Open the news <ExternalLink className="h-3.5 w-3.5" /></a>}</div>}
      <button aria-expanded={open} onClick={() => setOpen(!open)} className="mt-2 inline-flex min-h-8 items-center gap-1 text-[14px] font-medium text-cobalt">{open ? 'Hide the reasons' : 'Why, and the evidence'}<ChevronDown className={cx('h-4 w-4 transition-transform', open && 'rotate-180')} /></button>
    </li>
  )
}
