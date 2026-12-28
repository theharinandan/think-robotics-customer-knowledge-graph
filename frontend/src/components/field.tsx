import { useState, type FormEvent, type ReactNode } from 'react'
import { ArrowRight, Check, Copy, Mail, MessageCircle, Search } from 'lucide-react'
import { useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { LEVEL_TONE, PLAY_TONE, pc, type Level, type Message } from '../lib/sales'
import { Badge, Modal, cx } from './ui'

/** How sure we are, always as a word plus a number, never colour alone. */
export function LevelBadge({ level, value }: { level: Level; value?: number }) {
  return <Badge tone={LEVEL_TONE[level]}>{level}{value !== undefined && level !== 'Unknown' && <span className="num">{pc(value)}</span>}</Badge>
}

export function PlayBadge({ play, children }: { play: string; children: ReactNode }) {
  return <Badge tone={PLAY_TONE[play] ?? 'slate'}>{children}</Badge>
}

export function AskBox({ initial = '', autoFocus, examples }: { initial?: string; autoFocus?: boolean; examples?: string[] }) {
  const [q, setQ] = useState(initial)
  const { navigate } = useRouter()
  const go = (text: string) => { if (text.trim()) navigate(`/ask?q=${encodeURIComponent(text.trim())}`) }
  const submit = (e: FormEvent) => { e.preventDefault(); go(q) }
  return (
    <div>
      <form onSubmit={submit} role="search" className="flex items-center gap-2 rounded-xl border border-hairline bg-white p-1.5 pl-3.5 shadow-card focus-within:border-cobalt focus-within:ring-2 focus-within:ring-cobalt/15 dark:border-slate-700 dark:bg-slate-900">
        <Search className="h-5 w-5 shrink-0 text-slate-400" aria-hidden />
        <input value={q} onChange={(e) => setQ(e.target.value)} autoFocus={autoFocus} enterKeyHint="search" autoComplete="off" aria-label="Ask about a customer"
          placeholder="Name, GSTIN, phone, e-mail, PIN or a question" className="h-10 min-w-0 flex-1 bg-transparent text-[16px] outline-none placeholder:text-slate-400" />
        <button type="submit" className="btn-primary h-10 px-3.5" aria-label="Ask"><ArrowRight className="h-4 w-4" /></button>
      </form>
      {examples && (
        <div className="mt-2.5 flex flex-wrap gap-1.5">
          {examples.map((x) => <button key={x} type="button" onClick={() => { setQ(x); go(x) }} className="rounded-full border border-hairline bg-white px-3 py-1.5 text-[13px] text-slate-600 hover:border-slate-300 hover:text-ink dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300">{x}</button>)}
        </div>
      )}
    </div>
  )
}

export function MessageSheet({ open, onClose, name, message }: { open: boolean; onClose: () => void; name: string; message: Message }) {
  const [lang, setLang] = useState<'en' | 'hi'>('en')
  const [copied, setCopied] = useState(false)
  const { toast } = useUi()
  const text = message[lang]
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setCopied(true); setTimeout(() => setCopied(false), 1500) } catch { toast('Copy is blocked here. Select the text instead.', 'warn') }
  }
  return (
    <Modal open={open} onClose={onClose} title={`Message to ${name}`} footer={<>
      <button className="btn" onClick={copy}>{copied ? <Check className="h-4 w-4 text-verified" /> : <Copy className="h-4 w-4" />}{copied ? 'Copied' : 'Copy'}</button>
      <a className="btn" href={message.mail}><Mail className="h-4 w-4" />E-mail</a>
      <a className="btn-primary" href={lang === 'en' ? message.whatsapp_en : message.whatsapp_hi} target="_blank" rel="noreferrer"><MessageCircle className="h-4 w-4" />WhatsApp</a></>}>
      <div className="mb-3 inline-flex rounded-lg border border-hairline p-0.5 dark:border-slate-700" role="group" aria-label="Language">
        {(['en', 'hi'] as const).map((l) => <button key={l} onClick={() => setLang(l)} aria-pressed={lang === l} className={cx('rounded-md px-3 py-1 text-[13px] font-medium', lang === l ? 'bg-ink text-white dark:bg-blue-600' : 'text-slate-600 dark:text-slate-300')}>{l === 'en' ? 'English' : 'हिन्दी'}</button>)}
      </div>
      <p className="whitespace-pre-line rounded-lg bg-slate-50 p-3 text-[14px] leading-relaxed dark:bg-slate-800" lang={lang}>{text}</p>
      <p className="mt-2 text-[12px] text-slate-500">You choose the recipient in WhatsApp or mail. Nothing is sent from here.</p>
    </Modal>
  )
}

/** A labelled line in the meeting brief. */
export function Section({ title, children, aside, className }: { title: string; children: ReactNode; aside?: ReactNode; className?: string }) {
  return (
    <section className={cx('card p-3.5', className)}>
      <div className="mb-1.5 flex items-center justify-between gap-2"><h2 className="text-[13px] font-semibold text-slate-500 dark:text-slate-400">{title}</h2>{aside}</div>
      {children}
    </section>
  )
}
