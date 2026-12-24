import { useState } from 'react'
import { Copy, KeyRound, Pencil, Plus, UserCheck, UserX } from 'lucide-react'
import { patch, post, put, useApi } from '../lib/api'
import { useUi } from '../lib/ui-store'
import { fmtDate } from '../lib/format'
import { Badge, Card, ErrorBox, Loading, Modal, PageHeader } from '../components/ui'

interface U { id: number; email: string; name: string; role: string; role_label: string; territories: string[]; is_active: boolean; must_change_password: boolean; created_at: string; last_login_at: string | null; locked: boolean; assigned_accounts: number[] }
interface Resp { users: U[]; roles: Record<string, { label: string; scope: string; permissions: string[] }>; permissions: Record<string, string> }

const REGIONS = ['Bengaluru', 'Pune', 'Hyderabad', 'Chennai', 'NCR', 'Other']

export default function Users() {
  const { data, error, loading, reload } = useApi<Resp>('/api/users')
  const { toast } = useUi()
  const [edit, setEdit] = useState<U | 'new' | null>(null)
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState('sales_rep')
  const [terr, setTerr] = useState<string[]>([])
  const [assigned, setAssigned] = useState('')
  const [secret, setSecret] = useState<{ label: string; value: string } | null>(null)

  const openEdit = (u: U | 'new') => {
    setEdit(u)
    if (u === 'new') { setEmail(''); setName(''); setRole('sales_rep'); setTerr([]); setAssigned('') }
    else { setEmail(u.email); setName(u.name); setRole(u.role); setTerr(u.territories); setAssigned(u.assigned_accounts.join(', ')) }
  }
  const save = async () => {
    try {
      if (edit === 'new') {
        const r = await post<{ temporary_password: string | null }>('/api/users', { email, name, role, territories: terr })
        if (r.temporary_password) setSecret({ label: `Temporary password for ${email}`, value: r.temporary_password })
      } else if (edit) {
        await patch(`/api/users/${edit.id}`, { name, role, territories: terr })
        const ids = assigned.split(/[,\s]+/).filter(Boolean).map(Number).filter((n) => Number.isFinite(n))
        await put(`/api/users/${edit.id}/assignments`, { account_ids: ids })
      }
      toast('User saved'); setEdit(null); reload()
    } catch (e) { toast((e as Error).message, 'err') }
  }
  const toggle = async (u: U) => {
    try { await patch(`/api/users/${u.id}`, { is_active: !u.is_active }); reload() } catch (e) { toast((e as Error).message, 'err') }
  }
  const resetLink = async (u: U) => {
    try { const r = await post<{ reset_url: string }>(`/api/users/${u.id}/reset-link`, {}); setSecret({ label: `One-time reset link for ${u.email} (24 h)`, value: r.reset_url }) }
    catch (e) { toast((e as Error).message, 'err') }
  }
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading />
  const roles = data?.roles ?? {}
  return (
    <div>
      <PageHeader eyebrow="Administration" title="Users & Territories" subtitle="Roles decide what a person can do; territories and account assignments decide which accounts a Sales Representative can see." action={<button className="btn-primary" onClick={() => openEdit('new')}><Plus className="h-3.5 w-3.5" />Add user</button>} />
      <Card>
        <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">User</th><th className="table-head">Role</th><th className="table-head">Territories</th><th className="table-head">Assigned</th><th className="table-head">Last sign-in</th><th className="table-head">Status</th><th className="table-head" /></tr></thead>
          <tbody>{data!.users.map((u) => (
            <tr key={u.id} className={u.is_active ? '' : 'opacity-50'}>
              <td className="table-cell"><div className="font-medium">{u.name}</div><div className="text-[12px] text-slate-500">{u.email}</div></td>
              <td className="table-cell"><Badge tone={u.role === 'super_admin' ? 'alert' : u.role === 'sales_rep' ? 'cobalt' : 'slate'}>{u.role_label}</Badge></td>
              <td className="table-cell text-[12px]">{roles[u.role]?.scope === 'territory' ? (u.territories.join(', ') || <span className="text-alert">none: sees only assigned</span>) : <span className="text-slate-400">all accounts</span>}</td>
              <td className="table-cell num text-[12px]">{u.assigned_accounts.length || '—'}</td>
              <td className="table-cell text-[12px]">{u.last_login_at ? fmtDate(u.last_login_at) : 'never'}</td>
              <td className="table-cell">{u.locked ? <Badge tone="alert">locked</Badge> : u.must_change_password ? <Badge tone="review">must set password</Badge> : u.is_active ? <Badge tone="verified">active</Badge> : <Badge>disabled</Badge>}</td>
              <td className="table-cell whitespace-nowrap text-right">
                <button className="btn mr-1 px-2 py-1" onClick={() => openEdit(u)} aria-label={`Edit ${u.email}`}><Pencil className="h-3 w-3" /></button>
                <button className="btn mr-1 px-2 py-1" onClick={() => void resetLink(u)} aria-label="Issue reset link"><KeyRound className="h-3 w-3" /></button>
                <button className="btn px-2 py-1" onClick={() => void toggle(u)} aria-label={u.is_active ? 'Disable' : 'Enable'}>{u.is_active ? <UserX className="h-3 w-3" /> : <UserCheck className="h-3 w-3" />}</button>
              </td>
            </tr>))}</tbody></table></div>
      </Card>
      <Card title="Role permissions" className="mt-4">
        <div className="overflow-x-auto"><table className="w-full"><thead><tr><th className="table-head">Permission</th>{Object.entries(roles).map(([k, r]) => <th key={k} className="table-head text-center">{r.label}</th>)}</tr></thead>
          <tbody>{Object.entries(data!.permissions).map(([p, label]) => (
            <tr key={p}><td className="table-cell text-[12.5px]">{label}</td>{Object.entries(roles).map(([k, r]) => <td key={k} className="table-cell text-center">{r.permissions.includes(p) ? '✓' : ''}</td>)}</tr>))}</tbody></table></div>
      </Card>
      <Modal open={edit !== null} onClose={() => setEdit(null)} title={edit === 'new' ? 'Add user' : 'Edit user'} footer={<><button className="btn" onClick={() => setEdit(null)}>Cancel</button><button className="btn-primary" onClick={save}>Save</button></>}>
        <div className="space-y-3">
          {edit === 'new' && <label className="block"><span className="eyebrow mb-1 block">Work e-mail</span><input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>}
          <label className="block"><span className="eyebrow mb-1 block">Name</span><input className="input" value={name} onChange={(e) => setName(e.target.value)} /></label>
          <label className="block"><span className="eyebrow mb-1 block">Role</span><select className="input" value={role} onChange={(e) => setRole(e.target.value)}>{Object.entries(roles).map(([k, r]) => <option key={k} value={k}>{r.label}</option>)}</select></label>
          {roles[role]?.scope === 'territory' && (
            <fieldset><legend className="eyebrow mb-1">Territories (region, city or 2-digit GST state code)</legend>
              <div className="flex flex-wrap gap-1.5">{REGIONS.map((r) => <label key={r} className="flex items-center gap-1 rounded border border-hairline px-2 py-1 text-[12px] dark:border-slate-700"><input type="checkbox" checked={terr.includes(r)} onChange={(e) => setTerr(e.target.checked ? [...terr, r] : terr.filter((t) => t !== r))} />{r}</label>)}</div>
              <input className="input mt-2" placeholder="Extra, comma-separated (e.g. 29, 27)" value={terr.filter((t) => !REGIONS.includes(t)).join(', ')} onChange={(e) => setTerr([...terr.filter((t) => REGIONS.includes(t)), ...e.target.value.split(',').map((s) => s.trim()).filter(Boolean)])} />
            </fieldset>
          )}
          {edit !== 'new' && <label className="block"><span className="eyebrow mb-1 block">Assigned account ids (comma-separated)</span><input className="input font-mono" value={assigned} onChange={(e) => setAssigned(e.target.value)} /></label>}
          {edit === 'new' && <p className="text-[12px] text-slate-500">A temporary password is generated and shown once. The user must change it at first sign-in.</p>}
        </div>
      </Modal>
      <Modal open={!!secret} onClose={() => setSecret(null)} title={secret?.label ?? ''} footer={<button className="btn-primary" onClick={() => setSecret(null)}>Done</button>}>
        <p className="text-[12.5px] text-slate-500">Shown once. Deliver it to the person over a secure channel.</p>
        <div className="mt-2 flex items-center gap-2"><code className="num flex-1 break-all rounded bg-slate-50 px-2 py-1 text-[12px] dark:bg-slate-800">{secret?.value}</code>
          <button className="btn px-2 py-1" onClick={() => { void navigator.clipboard.writeText(secret?.value ?? ''); toast('Copied') }} aria-label="Copy"><Copy className="h-3 w-3" /></button></div>
      </Modal>
    </div>
  )
}
