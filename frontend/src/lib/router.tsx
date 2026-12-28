import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode, type MouseEvent } from 'react'

interface RouterCtx { path: string; search: URLSearchParams; navigate: (to: string) => void }
const Ctx = createContext<RouterCtx>({ path: '/', search: new URLSearchParams(), navigate: () => undefined })

export function RouterProvider({ children }: { children: ReactNode }) {
  const [loc, setLoc] = useState(() => ({ path: window.location.pathname, search: window.location.search }))
  useEffect(() => {
    const onPop = () => setLoc({ path: window.location.pathname, search: window.location.search })
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  const navigate = useCallback((to: string) => {
    window.history.pushState({}, '', to)
    const u = new URL(to, window.location.origin)
    setLoc({ path: u.pathname, search: u.search })
    window.scrollTo({ top: 0 })
  }, [])
  const value = useMemo(() => ({ path: loc.path, search: new URLSearchParams(loc.search), navigate }), [loc, navigate])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export const useRouter = () => useContext(Ctx)

export function Link({ to, className, children, title }: { to: string; className?: string; children: ReactNode; title?: string }) {
  const { navigate } = useRouter()
  const onClick = (e: MouseEvent<HTMLAnchorElement>) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return
    e.preventDefault()
    navigate(to)
  }
  return <a href={to} onClick={onClick} className={className} title={title}>{children}</a>
}
