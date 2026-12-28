import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

export type DrawerTarget =
  | { kind: 'evidence'; id: string }
  | { kind: 'lineage'; accountId: number; field: string }
  | { kind: 'node'; nodeId: string; data: Record<string, unknown> }

interface Toast { id: number; text: string; tone: 'ok' | 'warn' | 'err' }
interface UiCtx {
  drawer: DrawerTarget | null
  openEvidence: (id: string) => void
  openDrawer: (t: DrawerTarget) => void
  closeDrawer: () => void
  dark: boolean
  toggleDark: () => void
  paletteOpen: boolean
  setPaletteOpen: (v: boolean) => void
  walkthrough: boolean
  setWalkthrough: (v: boolean) => void
  toasts: Toast[]
  toast: (text: string, tone?: Toast['tone']) => void
}

const Ctx = createContext<UiCtx | null>(null)

function readPref(key: string, fallback: boolean): boolean {
  try { const v = localStorage.getItem(key); return v === null ? fallback : v === '1' } catch { return fallback }
}
function writePref(key: string, v: boolean) {
  try { localStorage.setItem(key, v ? '1' : '0') } catch { /* storage unavailable: preference stays in memory */ }
}

export function UiProvider({ children }: { children: ReactNode }) {
  const [drawer, setDrawer] = useState<DrawerTarget | null>(null)
  const [dark, setDark] = useState(() => readPref('kg-dark', false))
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [walkthrough, setWalkthroughState] = useState(() => readPref('kg-walkthrough', false))
  const [toasts, setToasts] = useState<Toast[]>([])

  useEffect(() => { document.documentElement.classList.toggle('dark', dark); writePref('kg-dark', dark) }, [dark])
  const setWalkthrough = useCallback((v: boolean) => { setWalkthroughState(v); writePref('kg-walkthrough', v) }, [])
  const toast = useCallback((text: string, tone: Toast['tone'] = 'ok') => {
    const id = Date.now() + Math.random()
    setToasts((t) => [...t, { id, text, tone }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 3800)
  }, [])

  const value = useMemo<UiCtx>(() => ({
    drawer,
    openEvidence: (id: string) => setDrawer({ kind: 'evidence', id }),
    openDrawer: setDrawer,
    closeDrawer: () => setDrawer(null),
    dark, toggleDark: () => setDark((d) => !d),
    paletteOpen, setPaletteOpen, walkthrough, setWalkthrough, toasts, toast,
  }), [drawer, dark, paletteOpen, walkthrough, setWalkthrough, toasts, toast])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useUi(): UiCtx {
  const c = useContext(Ctx)
  if (!c) throw new Error('useUi must be used inside UiProvider')
  return c
}
