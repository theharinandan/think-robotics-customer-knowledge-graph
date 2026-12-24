import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, onAuthExpired, post, type Me } from './api'

interface AuthCtx {
  me: Me | null
  loading: boolean
  can: (perm: string) => boolean
  login: (email: string, password: string) => Promise<void>
  logout: () => Promise<void>
  refresh: () => Promise<void>
}

const Ctx = createContext<AuthCtx | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null)
  const [loading, setLoading] = useState(true)
  const refresh = useCallback(async () => {
    try { setMe(await api<Me>('/api/auth/me')) } catch { setMe(null) } finally { setLoading(false) }
  }, [])
  useEffect(() => { void refresh() }, [refresh])
  useEffect(() => onAuthExpired(() => setMe(null)), [])
  const login = useCallback(async (email: string, password: string) => {
    await post('/api/auth/login', { email, password })
    await refresh()
  }, [refresh])
  const logout = useCallback(async () => {
    try { await post('/api/auth/logout', {}) } finally { setMe(null) }
  }, [])
  const value = useMemo<AuthCtx>(() => ({
    me, loading, login, logout, refresh,
    can: (perm: string) => !!me?.user.permissions.includes(perm),
  }), [me, loading, login, logout, refresh])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthCtx {
  const c = useContext(Ctx)
  if (!c) throw new Error('useAuth must be used inside AuthProvider')
  return c
}
