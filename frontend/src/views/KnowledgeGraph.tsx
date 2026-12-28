import { memo, useEffect, useMemo, useState } from 'react'
import {
  Background, BackgroundVariant, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, useReactFlow,
  type Edge, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { BadgeCheck, Building2, Crosshair, Cpu, LifeBuoy, MapPin, Globe, Radio, Sparkles, User } from 'lucide-react'
import { useApi, type GraphNodeData, type GraphPayload } from '../lib/api'
import { inr } from '../lib/format'
import { useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { Badge, Card, ErrorBox, Loading, PageHeader, cx } from '../components/ui'

const TYPE_STYLE: Record<string, { border: string; chip: string; label: string; icon: typeof Building2; mini: string }> = {
  ACCOUNT: { border: 'border-l-[#1D4ED8]', chip: 'bg-blue-50 text-blue-700', label: 'Account', icon: Building2, mini: '#1D4ED8' },
  GSTIN_BRANCH: { border: 'border-l-[#059669]', chip: 'bg-emerald-50 text-emerald-700', label: 'GSTIN Branch', icon: BadgeCheck, mini: '#059669' },
  CONTACT: { border: 'border-l-[#7C3AED]', chip: 'bg-violet-50 text-violet-700', label: 'Contact', icon: User, mini: '#7C3AED' },
  HARDWARE_CATEGORY: { border: 'border-l-[#0F172A]', chip: 'bg-slate-100 text-slate-700', label: 'Hardware Category', icon: Cpu, mini: '#334155' },
  SUPPORT_TICKET: { border: 'border-l-[#DC2626]', chip: 'bg-red-50 text-red-700', label: 'Support Ticket', icon: LifeBuoy, mini: '#DC2626' },
  PUBLIC_SIGNAL: { border: 'border-l-[#0D9488]', chip: 'bg-teal-50 text-teal-700', label: 'Public Signal', icon: Radio, mini: '#0D9488' },
  WEB_VISIT: { border: 'border-l-[#7C3AED]', chip: 'bg-violet-50 text-violet-700', label: 'Website Visit', icon: Globe, mini: '#7C3AED' },
  NEXT_NEED: { border: 'border-l-[#D97706]', chip: 'bg-amber-50 text-amber-800', label: 'Next Need', icon: Sparkles, mini: '#D97706' },
  HUB: { border: 'border-l-[#475569]', chip: 'bg-slate-100 text-slate-700', label: 'Regional Hub', icon: MapPin, mini: '#94A3B8' },
}

const KgNode = memo(function KgNode({ data, selected }: NodeProps<Node<GraphNodeData>>) {
  const s = TYPE_STYLE[data.nodeType] ?? TYPE_STYLE.HUB
  const Icon = s.icon
  const isAcc = data.nodeType === 'ACCOUNT'
  const isHub = data.nodeType === 'HUB'
  return (
    <div className={cx('rounded-lg border border-l-4 border-slate-200 bg-white px-3 py-2 shadow-sm transition dark:border-slate-700 dark:bg-slate-900',
      s.border, isAcc ? 'w-[230px]' : isHub ? 'w-[240px] bg-slate-50' : 'w-[210px]', selected && 'ring-2 ring-cobalt/40',
      data.peer && 'opacity-80', data.kind === 'prospect' && 'border-dashed')}>
      <Handle type="target" position={Position.Top} className="!h-1.5 !w-1.5 !border-0 !bg-slate-300" />
      <div className="flex items-center gap-1.5">
        <span className={cx('inline-flex items-center gap-1 rounded px-1.5 py-px text-[9.5px] font-semibold uppercase tracking-wide', s.chip)}><Icon className="h-2.5 w-2.5" />{data.peer ? 'Lookalike' : data.kind === 'prospect' ? 'Prospect' : s.label}</span>
        {data.gated && <span className="rounded bg-red-50 px-1 text-[9.5px] font-semibold text-red-700">GATED</span>}
        {data.severity === 'Critical' && data.status !== 'Resolved' && <span className="rounded bg-red-600 px-1 text-[9.5px] font-semibold text-white">CRIT</span>}
      </div>
      <div className={cx('mt-1 truncate text-[12.5px] font-semibold text-ink dark:text-slate-100', data.nodeType === 'GSTIN_BRANCH' && 'font-mono text-[11.5px] tabular-nums')} title={data.label}>{data.label}</div>
      {data.sub && <div className="truncate text-[11px] text-slate-500" title={data.sub}>{data.sub}</div>}
      {isAcc && typeof data.revenue === 'number' && (
        <div className="mt-1 flex items-center justify-between text-[10.5px] text-slate-500"><span className="font-mono tabular-nums">{inr(data.revenue)}</span>{typeof data.health === 'number' && data.kind === 'account' && <span className="font-mono tabular-nums">health {data.health}</span>}</div>
      )}
      <Handle type="source" position={Position.Bottom} className="!h-1.5 !w-1.5 !border-0 !bg-slate-300" />
    </div>
  )
})

const nodeTypes = { kg: KgNode }

interface Overview { node_counts: Record<string, number>; edge_counts: Record<string, number>; total_nodes: number; total_edges: number; accounts: { account_id: number; name: string; kind: string; region: string }[] }

function Canvas({ graph, hidden, focus }: { graph: GraphPayload; hidden: Set<string>; focus: string | null }) {
  const { openDrawer } = useUi()
  const { navigate } = useRouter()
  const rf = useReactFlow()
  const nodes = useMemo<Node<GraphNodeData>[]>(() => graph.nodes.filter((n) => !hidden.has(n.data.nodeType)).map((n) => ({ ...n, type: 'kg' })), [graph, hidden])
  const ids = useMemo(() => new Set(nodes.map((n) => n.id)), [nodes])
  const edges = useMemo<Edge[]>(() => graph.edges.filter((e) => ids.has(e.source) && ids.has(e.target)).map((e) => ({
    ...e, type: graph.view === 'ego' ? 'straight' : 'smoothstep', animated: e.animated ?? e.data.rel === 'NEXT_NEED',
    style: { stroke: e.data.rel === 'NEXT_NEED' ? '#D97706' : e.data.rel === 'RAISED_TICKET' ? '#F87171' : e.data.rel === 'LOOKALIKE' ? '#93C5FD' : '#CBD5E1', strokeWidth: e.data.rel === 'PURCHASED' ? 1.6 : 1.2 },
    labelStyle: { fontSize: 10, fill: '#64748B' }, labelBgStyle: { fill: 'transparent' },
    label: graph.view === 'ego' ? e.label : undefined,
  })), [graph, ids])

  useEffect(() => { const t = setTimeout(() => rf.fitView({ padding: 0.15, duration: 300 }), 60); return () => clearTimeout(t) }, [graph, hidden, rf])
  useEffect(() => {
    if (!focus) return
    const n = nodes.find((x) => x.id === focus)
    if (n) rf.setCenter(n.position.x + 110, n.position.y + 30, { zoom: 1.2, duration: 500 })
  }, [focus, nodes, rf])

  return (
    <ReactFlow
      nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView minZoom={0.1} maxZoom={2} nodesDraggable proOptions={{ hideAttribution: true }}
      onNodeClick={(_, n) => openDrawer({ kind: 'node', nodeId: n.id, data: n.data as Record<string, unknown> })}
      onNodeDoubleClick={(_, n) => { const d = n.data as GraphNodeData; if (d.nodeType === 'ACCOUNT' && d.account_id) navigate(`/graph?account=${d.account_id}`) }}
      onEdgeClick={(_, e) => { const ev = (e.data as { evidence?: string[] } | undefined)?.evidence; if (ev?.length) openDrawer({ kind: 'evidence', id: ev[0] }) }}
    >
      <Background variant={BackgroundVariant.Dots} gap={18} size={1} color="#CBD5E1" />
      <MiniMap pannable zoomable nodeColor={(n) => TYPE_STYLE[(n.data as GraphNodeData).nodeType]?.mini ?? '#94A3B8'} maskColor="rgba(248,250,252,0.7)" />
      <Controls showInteractive={false} />
    </ReactFlow>
  )
}

export default function KnowledgeGraph() {
  const { search, navigate } = useRouter()
  const accountParam = Number(search.get('account'))
  const region = search.get('region') ?? ''
  const view: 'ego' | 'territory' = accountParam > 0 ? 'ego' : 'territory'
  const [hidden, setHidden] = useState<Set<string>>(new Set())
  const [query, setQuery] = useState('')
  const [focus, setFocus] = useState<string | null>(null)
  const ov = useApi<Overview>('/api/graph/overview')
  const path = view === 'ego' ? `/api/graph/ego/${accountParam}` : `/api/graph/territory${region ? `?region=${encodeURIComponent(region)}` : ''}`
  const g = useApi<GraphPayload>(path)

  const accounts = ov.data?.accounts ?? []
  const types = Object.keys(TYPE_STYLE).filter((t) => (g.data?.counts[t] ?? 0) > 0)
  const matches = query.trim() ? (g.data?.nodes ?? []).filter((n) => n.data.label.toLowerCase().includes(query.toLowerCase())).slice(0, 6) : []
  const toggle = (t: string) => setHidden((h) => { const n = new Set(h); if (n.has(t)) n.delete(t); else n.add(t); return n })
  const centerName = view === 'ego' ? accounts.find((a) => a.account_id === accountParam)?.name : null

  return (
    <div>
      <PageHeader title="Knowledge graph"
        subtitle={ov.data ? <>Live graph of <span className="num">{ov.data.total_nodes}</span> nodes and <span className="num">{ov.data.total_edges}</span> links. Click anything to see where it came from. Double-click a customer to see only its own graph.</> : 'Loading graph…'}
        action={
          <div className="flex rounded-lg border border-hairline bg-white p-0.5 dark:border-slate-700 dark:bg-slate-900">
            <button onClick={() => navigate('/graph')} className={cx('rounded-md px-3 py-1 text-[12.5px] font-medium', view === 'territory' ? 'bg-ink text-white dark:bg-blue-600' : 'text-slate-600')}>Territory Hub Clusters</button>
            <button onClick={() => navigate(`/graph?account=${accountParam > 0 ? accountParam : accounts[0]?.account_id ?? 1}`)} className={cx('rounded-md px-3 py-1 text-[12.5px] font-medium', view === 'ego' ? 'bg-ink text-white dark:bg-blue-600' : 'text-slate-600')}>Account Ego-Graph</button>
          </div>
        } />

      <Card bodyClass="p-3">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {view === 'ego' ? (
            <select value={accountParam} onChange={(e) => navigate(`/graph?account=${e.target.value}`)} className="input w-auto max-w-xs py-1.5">
              {accounts.filter((a) => a.kind === 'account').map((a) => <option key={a.account_id} value={a.account_id}>{a.name}</option>)}
            </select>
          ) : (
            <select value={region} onChange={(e) => navigate(e.target.value ? `/graph?region=${encodeURIComponent(e.target.value)}` : '/graph')} className="input w-auto py-1.5">
              <option value="">All regional hubs</option>
              {['Bengaluru', 'Pune', 'Hyderabad', 'Chennai', 'NCR'].map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          )}
          <div className="relative">
            <div className="flex items-center gap-1.5 rounded-lg border border-hairline bg-white px-2.5 dark:border-slate-700 dark:bg-slate-900">
              <Crosshair className="h-3.5 w-3.5 text-slate-400" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search to focus a node…" className="h-8 w-52 bg-transparent text-[12.5px] outline-none" />
            </div>
            {matches.length > 0 && (
              <ul className="absolute z-20 mt-1 w-72 overflow-hidden rounded-lg border border-hairline bg-white shadow-lg dark:border-slate-700 dark:bg-slate-900">
                {matches.map((m) => <li key={m.id}><button onClick={() => { setFocus(m.id); setQuery('') }} className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-[12.5px] hover:bg-slate-50 dark:hover:bg-slate-800"><span className="truncate">{m.data.label}</span><span className="text-[10.5px] text-slate-400">{TYPE_STYLE[m.data.nodeType]?.label}</span></button></li>)}
              </ul>
            )}
          </div>
          <div className="ml-auto flex flex-wrap gap-1.5">
            {types.map((t) => {
              const s = TYPE_STYLE[t]
              const off = hidden.has(t)
              return (
                <button key={t} onClick={() => toggle(t)} className={cx('inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11.5px] font-medium transition', off ? 'border-hairline bg-white text-slate-400 line-through dark:border-slate-700 dark:bg-slate-900' : 'border-slate-300 bg-white text-ink dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100')}>
                  <span className="h-2 w-2 rounded-full" style={{ background: s.mini }} />{s.label}<span className="num text-slate-400">{g.data?.counts[t]}</span>
                </button>
              )
            })}
          </div>
        </div>
        {centerName && <div className="mb-2 flex items-center gap-2 text-[12px] text-slate-500"><Badge tone="cobalt">Ego-graph</Badge>{centerName} — radial concentric layout · corridor lookalikes on the right</div>}
        <div className="w-full h-[640px] rounded-xl border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950">
          {g.error ? <div className="p-4"><ErrorBox error={g.error} /></div> : !g.data ? <div className="p-4"><Loading label="Laying out graph" /></div> : (
            <ReactFlowProvider><Canvas graph={g.data} hidden={hidden} focus={focus} /></ReactFlowProvider>
          )}
        </div>
      </Card>
    </div>
  )
}
