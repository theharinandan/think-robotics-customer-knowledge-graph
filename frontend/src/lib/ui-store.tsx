import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'

interface Toast { id: number; text: string; tone: 'ok' | 'warn' | 'err' }
interface UiCtx {
  drawer: { kind: 'evidence'; id: string } | null
  openEvidence: (id: string) => void
  closeDrawer: () => void
  toasts: Toast[]
  toast: (text: string, tone?: Toast['tone']) => void
}

const Ctx = createContext<UiCtx | null>(null)

export function UiProvider({ children }: { children: ReactNode }) {
  const [drawer, setDrawer] = useState<UiCtx['drawer']>(null)
  const [toasts, setToasts] = useState<Toast[]>([])
  const openEvidence = useCallback((id: string) => setDrawer({ kind: 'evidence', id }), [])
  const closeDrawer = useCallback(() => setDrawer(null), [])
  const toast = useCallback((text: string, tone: Toast['tone'] = 'ok') => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, text, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4500)
  }, [])
  const value = useMemo(() => ({ drawer, openEvidence, closeDrawer, toasts, toast }), [drawer, openEvidence, closeDrawer, toasts, toast])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useUi(): UiCtx {
  const c = useContext(Ctx)
  if (!c) throw new Error('useUi must be used inside UiProvider')
  return c
}
