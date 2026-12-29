import { useState, type FormEvent } from 'react'
import { KeyRound, Loader2, LogIn } from 'lucide-react'
import { post } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useRouter } from '../lib/router'
import { Mark } from '../components/Shell'

function Frame({ title, subtitle, children }: { title: string; subtitle: string; children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen place-items-center bg-canvas px-4 py-10">
      <div className="w-full max-w-[400px]">
        <div className="mb-6 flex items-center gap-2.5">
          <span className="text-cobalt"><Mark className="h-9 w-9" /></span>
          <div className="text-[22px] font-semibold tracking-[-0.01em]">SUTRA</div>
        </div>
        <div className="card p-6">
          <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
          <p className="mt-1 text-[14.5px] text-slate-500">{subtitle}</p>
          <div className="mt-5">{children}</div>
        </div>
      </div>
    </div>
  )
}

function Field({ label, ...props }: React.InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label className="block">
      <span className="mb-1 block text-[14px] font-medium text-slate-600">{label}</span>
      <input className="input" {...props} />
    </label>
  )
}

export default function Login() {
  const { login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [forgot, setForgot] = useState(false)
  const [sent, setSent] = useState<string | null>(null)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setErr(null)
    try {
      if (forgot) { const r = await post<{ message: string }>('/api/auth/forgot', { email }); setSent(r.message) } else await login(email, password)
    } catch (ex) { setErr((ex as Error).message) } finally { setBusy(false) }
  }
  return (
    <Frame title={forgot ? 'Reset your password' : 'Sign in'} subtitle={forgot ? 'Enter your work e-mail. An administrator or e-mail will deliver a one-time reset link.' : 'Use the account your administrator created for you.'}>
      <form onSubmit={submit} className="space-y-3.5">
        <Field label="Work e-mail" type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} autoFocus />
        {!forgot && <Field label="Password" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />}
        {err && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[14px] text-red-700">{err}</div>}
        {sent && <div role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-[14px] text-emerald-800">{sent}</div>}
        <button type="submit" disabled={busy} className="btn-primary w-full justify-center min-h-11">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : forgot ? <KeyRound className="h-4 w-4" /> : <LogIn className="h-4 w-4" />}
          {forgot ? 'Request reset link' : 'Sign in'}
        </button>
        <button type="button" onClick={() => { setForgot(!forgot); setErr(null); setSent(null) }} className="w-full text-center text-[14px] text-cobalt hover:underline">
          {forgot ? 'Back to sign in' : 'Forgot password?'}
        </button>
      </form>
    </Frame>
  )
}

export function ResetPassword() {
  const { search, navigate } = useRouter()
  const token = search.get('token') ?? ''
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (pw !== pw2) { setErr('Passwords do not match'); return }
    try { await post('/api/auth/reset', { token, new_password: pw }); setDone(true) } catch (ex) { setErr((ex as Error).message) }
  }
  return (
    <Frame title="Choose a new password" subtitle="At least 10 characters with letters and digits. All other sessions will be signed out.">
      {done ? (
        <div className="space-y-3"><p className="text-[14.5px] text-emerald-700">Password updated.</p><button className="btn-primary w-full justify-center" onClick={() => navigate('/')}>Continue to sign in</button></div>
      ) : (
        <form onSubmit={submit} className="space-y-3.5">
          <Field label="New password" type="password" autoComplete="new-password" required minLength={10} value={pw} onChange={(e) => setPw(e.target.value)} />
          <Field label="Confirm new password" type="password" autoComplete="new-password" required value={pw2} onChange={(e) => setPw2(e.target.value)} />
          {err && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[14px] text-red-700">{err}</div>}
          <button type="submit" className="btn-primary w-full justify-center min-h-11" disabled={!token}>Set password</button>
          {!token && <p className="text-[14px] text-red-600">This link is missing its reset token.</p>}
        </form>
      )}
    </Frame>
  )
}

export function ChangePassword({ forced }: { forced?: boolean }) {
  const { refresh, logout } = useAuth()
  const [cur, setCur] = useState('')
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (pw !== pw2) { setErr('Passwords do not match'); return }
    try { await post('/api/auth/change-password', { current_password: cur, new_password: pw }); await refresh() } catch (ex) { setErr((ex as Error).message) }
  }
  return (
    <Frame title={forced ? 'Set your own password' : 'Change password'} subtitle={forced ? 'Your account was created with a temporary password. Choose a new one to continue.' : 'Other sessions will be signed out.'}>
      <form onSubmit={submit} className="space-y-3.5">
        <Field label="Current password" type="password" autoComplete="current-password" required value={cur} onChange={(e) => setCur(e.target.value)} />
        <Field label="New password" type="password" autoComplete="new-password" required minLength={10} value={pw} onChange={(e) => setPw(e.target.value)} />
        <Field label="Confirm new password" type="password" autoComplete="new-password" required value={pw2} onChange={(e) => setPw2(e.target.value)} />
        {err && <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[14px] text-red-700">{err}</div>}
        <button type="submit" className="btn-primary w-full justify-center min-h-11">Update password</button>
        <button type="button" onClick={() => void logout()} className="w-full text-center text-[14px] text-slate-500 hover:underline">Sign out</button>
      </form>
    </Frame>
  )
}
