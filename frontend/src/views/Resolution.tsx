import { useState } from 'react'
import { AlertTriangle, Check, GitMerge, Info, Loader2, Merge, Scissors, ShieldCheck, ShieldX, Undo2, X } from 'lucide-react'
import { useAuth } from '../lib/auth'
import { bumpData, post, useApi, type LineageField, type Metrics, type Pair, type RecSummary, type GstinBranch } from '../lib/api'
import { pct } from '../lib/format'
import { useUi } from '../lib/ui-store'
import { Link } from '../lib/router'
import { Badge, Card, ConfirmDialog, Empty, ErrorBox, EvChip, GstinPill, Kpi, Loading, PageHeader, ScoreBar, SourceTag, cx } from '../components/ui'

type QPair = Pair & { a: RecSummary; b: RecSummary }
interface Decision { id: number; action: string; rec_a: string; rec_b: string | null; created_at: string; note: string | null; user_email: string | null; score_at_decision: number | null; revoked_at: string | null; revoked_by_email: string | null; revoke_reason: string | null }
interface Queue { pending: QPair[]; pending_total: number; conflicts: QPair[]; history: Decision[] }
interface Dups { items: { gstin: string; records: number; accounts: number[]; split_across_accounts: boolean; record_ids: string[] }[]; split: number }
interface Invalid { items: { record_id: string; source: string; name: string; gstin: string; errors: string[]; account_id: number | null; account_name: string | null }[] }
interface Cluster { account_id: number; name: string; members: RecSummary[]; edges: Pair[]; lineage: Record<string, LineageField>; gstin_branches: GstinBranch[] }
interface AccRow { account_id: number; name: string; kind: string }

const CASE_LABEL: Record<string, string> = {
  SAME_ENTITY: 'Same-entity record pairs', MULTI_STATE_BRANCH: 'Multi-state PAN branch linking', NAME_DRIFT: 'Name / abbreviation drift',
  TYPO_GSTIN_QUARANTINE: 'Typo GSTIN still linked by other evidence', SHARED_ESTATE_NEGATIVE: 'Shared industrial estate (must NOT merge)',
  SHARED_FREEMAIL_NEGATIVE: 'Shared freemail procurement@ (must NOT merge)', RESELLER_NEGATIVE: 'Shared reseller contact (must NOT merge)',
}

function RecCard({ r }: { r: RecSummary }) {
  return (
    <div className="min-w-0 flex-1 rounded-lg border border-hairline p-3 dark:border-slate-700">
      <div className="flex items-center gap-1.5"><SourceTag source={r.source} /><EvChip id={r.ev} /></div>
      <div className="mt-1.5 truncate text-[13px] font-semibold">{r.name}</div>
      <dl className="mt-1 space-y-0.5 text-[11.5px] text-slate-600 dark:text-slate-400">
        {r.email && <div className="num truncate">{r.email}</div>}{r.phone && <div className="num">{r.phone}</div>}
        {r.gstin && <div className="num">{r.gstin}</div>}<div>{r.city} <span className="num">{r.pin}</span></div>
      </dl>
      <div className="mt-1.5 text-[11px] text-slate-400">in: {r.account_name} <Badge className="ml-1">{r.account_kind}</Badge></div>
    </div>
  )
}

function PairRow({ p, canAct, busy, onAct, conflict }: { p: QPair; canAct: boolean; busy: string | null; onAct: (a: 'approve' | 'reject', p: Pair) => void; conflict?: boolean }) {
  const other = conflict ? (p.reasons[0] as { other_evidence?: number } | undefined)?.other_evidence : undefined
  return (
    <li className={cx('rounded-xl border p-3', conflict ? 'border-red-200 bg-red-50/40 dark:border-red-900 dark:bg-red-950/20' : 'border-amber-200 bg-amber-50/40 dark:border-amber-900 dark:bg-amber-950/20')}>
      <div className="flex flex-col gap-2 md:flex-row"><RecCard r={p.a} /><div className="grid place-items-center"><Badge tone={conflict ? 'alert' : 'review'} mono>{conflict ? `other ${(other ?? 0).toFixed(2)}` : p.score.toFixed(2)}</Badge></div><RecCard r={p.b} /></div>
      <ul className="mt-2 flex flex-wrap gap-1.5">{p.reasons.filter((r) => r.weight > 0 || conflict).map((r) => <li key={r.signal}><Badge tone={r.signal === 'CONFLICTING_VALID_PAN' ? 'alert' : 'slate'}>{r.signal.replace(/_/g, ' ').toLowerCase()}{r.weight > 0 && <span className="num"> +{r.weight.toFixed(2)}</span>}</Badge></li>)}</ul>
      {conflict && <p className="mt-2 text-[12px] text-red-800 dark:text-red-300">Strong evidence links these records, but their GSTINs carry different PANs, so they are different legal entities on paper. They will not be merged. Check whether one GSTIN is mistyped, or reject to confirm they are separate.</p>}
      {canAct && (
        <div className="mt-2.5 flex gap-2">
          {!conflict && <button className="btn-primary bg-verified hover:bg-emerald-700" disabled={!!busy} onClick={() => onAct('approve', p)}>{busy === `${p.rec_a}-${p.rec_b}-approve` ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}Approve merge</button>}
          <button className="btn" disabled={!!busy} onClick={() => onAct('reject', p)}><X className="h-3.5 w-3.5" />{conflict ? 'Confirm separate' : 'Reject'}</button>
        </div>
      )}
    </li>
  )
}

function ReviewQueue() {
  const { data, error } = useApi<Queue>('/api/resolution/queue')
  const { toast } = useUi()
  const { can } = useAuth()
  const canAct = can('merges:approve')
  const [busy, setBusy] = useState<string | null>(null)
  const [revoking, setRevoking] = useState<Decision | null>(null)
  const act = async (action: 'approve' | 'reject', p: Pair) => {
    setBusy(`${p.rec_a}-${p.rec_b}-${action}`)
    try { await post(`/api/resolution/${action}`, { rec_a: p.rec_a, rec_b: p.rec_b }); bumpData(); toast(action === 'approve' ? 'Merged. Metrics recomputed' : 'Rejected. Kept separate') }
    catch (e) { toast((e as Error).message, 'err') } finally { setBusy(null) }
  }
  const revoke = async (reason: string) => {
    if (!revoking) return
    try { await post(`/api/resolution/decisions/${revoking.id}/revoke`, { reason }); bumpData(); toast('Decision reversed. The machine score applies again') }
    catch (e) { toast((e as Error).message, 'err'); throw e }
  }
  if (error) return <ErrorBox error={error} />
  if (!data) return <Loading />
  return (
    <Card title="Human-in-the-Loop Review Queue" eyebrow={`${data.pending_total ?? data.pending.length} borderline pairs${data.conflicts?.length ? ` · ${data.conflicts.length} PAN conflicts` : ''}`}>
      {!canAct && <p className="mb-3 text-[12px] text-slate-500">You can view the queue. Approving or rejecting merges needs the Data Reviewer or Super Admin role.</p>}
      {data.conflicts?.length > 0 && (
        <div className="mb-4">
          <div className="eyebrow mb-2 flex items-center gap-1 text-alert"><AlertTriangle className="h-3 w-3" />Conflicting GSTIN evidence</div>
          <ul className="space-y-3">{data.conflicts.map((p) => <PairRow key={`${p.rec_a}-${p.rec_b}`} p={p} canAct={canAct} busy={busy} onAct={act} conflict />)}</ul>
        </div>
      )}
      {data.pending.length === 0 ? <Empty>Queue clear. Every borderline pair has a human decision.</Empty> : (
        <ul className="space-y-3">{data.pending.map((p) => <PairRow key={`${p.rec_a}-${p.rec_b}`} p={p} canAct={canAct} busy={busy} onAct={act} />)}</ul>
      )}
      {data.history.length > 0 && (
        <div className="mt-4 border-t border-hairline pt-3 dark:border-slate-800">
          <div className="eyebrow mb-1.5">Merge history</div>
          <ul className="space-y-1.5">{data.history.map((h) => (
            <li key={h.id} className={cx('flex flex-wrap items-center gap-2 text-[12px]', h.revoked_at && 'opacity-55')}>
              <Badge tone={h.revoked_at ? 'slate' : h.action === 'approve' ? 'verified' : h.action === 'reject' ? 'alert' : 'review'}>{h.action}{h.revoked_at ? ' · reversed' : ''}</Badge>
              <EvChip id={h.rec_a} />{h.rec_b && <EvChip id={h.rec_b} />}
              {h.score_at_decision !== null && <span className="num text-slate-400">score {h.score_at_decision.toFixed(2)}</span>}
              <span className="text-slate-500">{h.user_email ?? 'system'}</span>
              {h.note && <span className="max-w-[220px] truncate text-slate-500" title={h.note}>“{h.note}”</span>}
              <span className="num ml-auto text-slate-400">{h.created_at.replace('T', ' ').replace('Z', '')}</span>
              {!h.revoked_at && canAct && <button className="inline-flex items-center gap-1 text-cobalt" onClick={() => setRevoking(h)}><Undo2 className="h-3 w-3" />Reverse</button>}
              {h.revoked_at && <span className="w-full pl-1 text-[11px] text-slate-400">Reversed by {h.revoked_by_email ?? 'unknown'}: {h.revoke_reason}</span>}
            </li>
          ))}</ul>
        </div>
      )}
      <ConfirmDialog open={!!revoking} title={`Reverse this ${revoking?.action ?? ''} decision?`} needReason confirmLabel="Reverse"
        body="The decision stays in the history marked as reversed, and the graph is rebuilt from the machine scores." onConfirm={revoke} onClose={() => setRevoking(null)} />
    </Card>
  )
}

function MergeAccounts() {
  const { can } = useAuth()
  const accs = useApi<{ accounts: AccRow[] }>('/api/accounts?kind=account')
  const { toast } = useUi()
  const [a, setA] = useState<number | ''>('')
  const [b, setB] = useState<number | ''>('')
  const [open, setOpen] = useState(false)
  if (!can('merges:approve')) return null
  const list = (accs.data?.accounts ?? []).slice().sort((x, y) => x.name.localeCompare(y.name))
  const go = async (reason: string) => {
    try { await post('/api/resolution/merge-accounts', { account_a: a, account_b: b, reason }); bumpData(); toast('Accounts merged. Reverse it from the merge history if needed'); setA(''); setB('') }
    catch (e) { toast((e as Error).message, 'err'); throw e }
  }
  const name = (id: number | '') => list.find((x) => x.account_id === id)?.name ?? ''
  return (
    <Card title="Merge two accounts" eyebrow="Manual, reversible">
      <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto]">
        <select className="input" value={a} onChange={(e) => setA(e.target.value ? Number(e.target.value) : '')} aria-label="First account"><option value="">First account…</option>{list.map((x) => <option key={x.account_id} value={x.account_id}>{x.name}</option>)}</select>
        <select className="input" value={b} onChange={(e) => setB(e.target.value ? Number(e.target.value) : '')} aria-label="Second account"><option value="">Second account…</option>{list.filter((x) => x.account_id !== a).map((x) => <option key={x.account_id} value={x.account_id}>{x.name}</option>)}</select>
        <button className="btn-primary" disabled={!a || !b} onClick={() => setOpen(true)}><Merge className="h-3.5 w-3.5" />Merge</button>
      </div>
      <p className="mt-2 text-[12px] text-slate-500">Refused when the two accounts carry different valid PANs. The merge is recorded as a reviewer decision and can be reversed.</p>
      <ConfirmDialog open={open} title="Merge these accounts?" needReason confirmLabel="Merge" body={`${name(a)} and ${name(b)} will become one golden record.`} onConfirm={go} onClose={() => setOpen(false)} />
    </Card>
  )
}

function DuplicateGstins() {
  const { data } = useApi<Dups>('/api/resolution/duplicate-gstins')
  if (!data) return null
  return (
    <Card title="Duplicate GSTINs" eyebrow={`${data.items.length} GSTINs seen in several records · ${data.split} split across accounts`} bodyClass="p-0">
      {data.items.length === 0 ? <div className="p-4"><Empty>No GSTIN appears in more than one record.</Empty></div> : (
        <div className="max-h-[320px] overflow-y-auto"><table className="w-full"><thead><tr><th className="table-head">GSTIN</th><th className="table-head text-right">Records</th><th className="table-head">Accounts</th></tr></thead>
          <tbody>{data.items.slice(0, 50).map((i) => (
            <tr key={i.gstin}><td className="table-cell num text-[12px]">{i.gstin}</td><td className="table-cell num text-right">{i.records}</td>
              <td className="table-cell">{i.split_across_accounts ? <Badge tone="alert">Split: {i.accounts.join(', ')}</Badge> : <Badge tone="verified">One account</Badge>}</td></tr>
          ))}</tbody></table></div>
      )}
    </Card>
  )
}

function LineageInspector() {
  const accs = useApi<{ accounts: AccRow[] }>('/api/accounts?kind=account')
  const [id, setId] = useState<number>(1)
  const c = useApi<Cluster>(`/api/resolution/cluster/${id}`)
  const { openDrawer, toast } = useUi()
  const { can } = useAuth()
  const [busy, setBusy] = useState<string | null>(null)
  const split = async (rid: string) => {
    setBusy(rid)
    try { await post('/api/resolution/split', { record_id: rid }); bumpData(); toast(`${rid} split into its own cluster`) } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(null) }
  }
  return (
    <Card title="Survivorship Lineage Inspector" eyebrow="Golden record ← competing source values"
      action={<select value={id} onChange={(e) => setId(Number(e.target.value))} className="input w-56 py-1">{(accs.data?.accounts ?? []).map((a) => <option key={a.account_id} value={a.account_id}>{a.name}</option>)}</select>}>
      {!c.data ? <Loading /> : (
        <div className="grid gap-4 lg:grid-cols-2">
          <div>
            <div className="mb-2 flex flex-wrap gap-1.5">{c.data.gstin_branches.map((b) => <GstinPill key={b.gstin} gstin={b.gstin} state={b.state_code} />)}</div>
            <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">Field</th><th className="table-head">Golden value</th><th className="table-head">Winner</th></tr></thead>
              <tbody>{Object.values(c.data.lineage).map((l) => (
                <tr key={l.field} className="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-800/40" onClick={() => openDrawer({ kind: 'lineage', accountId: id, field: l.field })}>
                  <td className="table-cell text-slate-500">{l.label}</td><td className="table-cell max-w-[180px] truncate font-medium">{l.golden_value}</td>
                  <td className="table-cell"><div className="flex items-center gap-1"><SourceTag source={l.winning_source} />{l.competing_values.length > 0 && <Badge tone="review">{l.competing_values.length} alt</Badge>}</div></td>
                </tr>
              ))}</tbody></table></div>
          </div>
          <div>
            <div className="eyebrow mb-2">Cluster members ({c.data.members.length}) · {c.data.edges.length} scored edges</div>
            <ul className="max-h-[360px] space-y-1.5 overflow-y-auto pr-1">{c.data.members.map((m) => (
              <li key={m.record_id} className="flex items-center gap-2 rounded-lg border border-hairline px-2.5 py-1.5 dark:border-slate-700">
                <SourceTag source={m.source} /><EvChip id={m.ev} /><span className="min-w-0 flex-1 truncate text-[12px]">{m.name}</span>
                {can('merges:approve') && <button className="btn px-2 py-1 text-[11.5px]" disabled={!!busy} onClick={() => split(m.record_id)} title="Split this record out of the cluster">{busy === m.record_id ? <Loader2 className="h-3 w-3 animate-spin" /> : <Scissors className="h-3 w-3" />}Split</button>}
              </li>
            ))}</ul>
          </div>
        </div>
      )}
    </Card>
  )
}

export default function Resolution() {
  const m = useApi<Metrics>('/api/resolution/metrics')
  const inv = useApi<Invalid>('/api/resolution/invalid-gstins')
  if (m.error) return <ErrorBox error={m.error} />
  if (!m.data) return <Loading label="Evaluating against ground truth" />
  const d = m.data
  return (
    <div>
      <PageHeader title="Matching review" subtitle="How records were joined into customers, and the pairs a person should decide. Every join, refusal and split is recorded and can be undone." />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        <Kpi label="Precision" value={pct(d.pairwise_precision)} tone="verified" />
        <Kpi label="Recall" value={pct(d.pairwise_recall)} tone="verified" />
        <Kpi label="F1" value={pct(d.pairwise_f1)} tone="verified" />
        <Kpi label="Cluster Purity" value={pct(d.cluster_purity)} tone="verified" />
        <Kpi label="Over-Merged" value={d.over_merged_clusters} tone={d.over_merged_clusters ? 'alert' : 'verified'} hint="must be 0" />
        <Kpi label="Auto-Merged" value={d.auto_merged_pairs} hint={`pairs ≥ ${d.thresholds.auto_merge.toFixed(2)}`} />
        <Kpi label="Pending Review" value={d.pending_review_pairs} tone="review" />
        <Kpi label="GSTINs Flagged" value={d.flagged_invalid_gstins} tone="alert" />
      </div>
      {d.evaluation_note && <div className="mt-3 flex items-start gap-2 rounded-lg border border-hairline bg-slate-50 px-3 py-2 text-[12px] text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />{d.evaluation_note}</div>}
      <div className="mt-4 grid gap-4 xl:grid-cols-[1.25fr_1fr]">
        <Card title="Ground-Truth Stress Cases" eyebrow={`${d.labeled_records} labelled records · ${d.true_pairs} true pairs`}>
          <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">Case</th><th className="table-head text-right">Pairs</th><th className="table-head">Satisfied</th></tr></thead>
            <tbody>{Object.entries(d.negative_trap_checks.by_case).map(([k, v]) => {
              const ratio = v.pairs ? v.satisfied / v.pairs : 1
              const neg = k.endsWith('NEGATIVE')
              return (
                <tr key={k}><td className="table-cell"><div className="flex items-center gap-1.5">{neg ? <ShieldX className="h-3.5 w-3.5 text-alert" /> : <GitMerge className="h-3.5 w-3.5 text-verified" />}{CASE_LABEL[k] ?? k}</div></td>
                  <td className="table-cell num text-right">{v.pairs}</td>
                  <td className="table-cell"><div className="flex items-center gap-2"><ScoreBar value={ratio * 100} tone={ratio === 1 ? 'verified' : 'review'} className="w-24" /><span className="num text-[12px]">{v.satisfied}/{v.pairs}</span></div></td></tr>
              )
            })}</tbody></table></div>
          <div className={cx('mt-3 flex items-center gap-2 rounded-lg px-3 py-2 text-[12.5px]', d.negative_trap_checks.violations === 0 ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-red-50 text-red-700')}>
            <ShieldCheck className="h-4 w-4" />{d.negative_trap_checks.violations} of {d.negative_trap_checks.checked} must-not-merge pairs violated.
          </div>
        </Card>
        <Card title="Engine Internals" eyebrow="Blocking & guardrails">
          <dl className="grid grid-cols-2 gap-3 text-[12.5px]">
            <div><dt className="text-slate-500">Raw records</dt><dd className="num text-[18px] font-semibold">{d.raw_records}</dd></div>
            <div><dt className="text-slate-500">Clusters</dt><dd className="num text-[18px] font-semibold">{d.clusters}</dd></div>
            <div><dt className="text-slate-500">Blocking keys</dt><dd className="num text-[18px] font-semibold">{d.blocking.blocks}</dd></div>
            <div><dt className="text-slate-500">Candidate pairs</dt><dd className="num text-[18px] font-semibold">{d.blocking.candidate_pairs}<span className="text-[12px] font-normal text-slate-400"> / {d.blocking.naive_pairs.toLocaleString('en-IN')} naive</span></dd></div>
            <div><dt className="text-slate-500">Bridge edges pruned</dt><dd className="num text-[18px] font-semibold">{d.bridge_edges_pruned}</dd></div>
            <div><dt className="text-slate-500">PAN-conflict splits</dt><dd className="num text-[18px] font-semibold">{d.pan_conflict_splits}</dd></div>
            <div><dt className="text-slate-500">Valid GSTIN records</dt><dd className="num text-[18px] font-semibold">{d.valid_gstins}</dd></div>
            <div><dt className="text-slate-500">Manual decisions</dt><dd className="num text-[18px] font-semibold">{d.manual_approved_pairs + d.manual_rejected_pairs}</dd></div>
          </dl>
          <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2 text-[11.5px] leading-relaxed text-slate-600 dark:bg-slate-800/60 dark:text-slate-400">
            {(() => { const c = d.er_config ?? { w_gstin: 0.98, w_pan: 0.92, w_domain: 0.48, w_name: 0.38, w_phone: 0.36, w_geo: 0.08 }; return <>Weights: exact valid GSTIN +{c.w_gstin.toFixed(2)} · same PAN across states +{c.w_pan.toFixed(2)} · corporate domain +{c.w_domain.toFixed(2)} · name similarity ≤ +{c.w_name.toFixed(2)} · direct phone +{c.w_phone.toFixed(2)} · city+PIN +{c.w_geo.toFixed(2)} (corroborating only). Auto-merge ≥ {d.thresholds.auto_merge.toFixed(2)}, review ≥ {d.thresholds.review_min.toFixed(2)}.</> })()} Two valid GSTINs with different PANs → score 0 (<span className="font-mono">CONFLICTING_VALID_PAN</span>). A personal e-mail counts only while one company uses it. Phones, e-mails and domains used by several companies are ignored or count very little.
          </div>
        </Card>
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <ReviewQueue />
        <Card title="Invalid GSTIN Quarantine" eyebrow="Offline mod-36 validator" bodyClass="p-0">
          {!inv.data ? <div className="p-4"><Loading /></div> : (
            <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">Record</th><th className="table-head">GSTIN (raw)</th><th className="table-head">Diagnostics</th></tr></thead>
              <tbody>{inv.data.items.map((i) => (
                <tr key={i.record_id}>
                  <td className="table-cell"><div className="flex items-center gap-1.5"><EvChip id={i.record_id} /><SourceTag source={i.source} /></div><div className="mt-1 text-[11.5px] text-slate-500">{i.name}{i.account_id && <> → <Link to={`/briefs/${i.account_id}`} className="text-cobalt hover:underline">{i.account_name}</Link></>}</div></td>
                  <td className="table-cell num text-[12px] text-alert line-through decoration-red-300">{i.gstin}</td>
                  <td className="table-cell">{i.errors.map((e) => <div key={e} className="num text-[11.5px] text-red-700 dark:text-red-300">{e}</div>)}</td>
                </tr>
              ))}</tbody></table></div>
          )}
          <div className="border-t border-hairline px-4 py-2.5 text-[11.5px] text-slate-500 dark:border-slate-800">Quarantined GSTINs never feed GSTIN/PAN matching; the records still resolve through domain, name and phone evidence.</div>
        </Card>
      </div>
      <div className="mt-4 grid gap-4 xl:grid-cols-2"><MergeAccounts /><DuplicateGstins /></div>
      <div className="mt-4"><LineageInspector /></div>
      {d.pruned_edges && d.pruned_edges.length > 0 && (
        <Card className="mt-4" title="Pruned Edges" eyebrow="Bridge pruning & PAN-conflict splits">
          <ul className="space-y-1">{d.pruned_edges.map((p) => <li key={`${p.rec_a}-${p.rec_b}`} className="flex items-center gap-2 text-[12px]"><Badge tone="review">{p.reason}</Badge><EvChip id={p.rec_a} /><EvChip id={p.rec_b} /><span className="text-slate-500">{p.detail}</span></li>)}</ul>
        </Card>
      )}
    </div>
  )
}
