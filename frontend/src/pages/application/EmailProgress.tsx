import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, FileText, MailCheck, Send, X, type LucideIcon } from 'lucide-react'
import { useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import type { SanctionPack } from '@/lib/types'
import type { TabProps } from '@/pages/ApplicationDetail'
import { EmailCard, emailMoving } from '@/pages/application/SanctionTab'

const SENT = ['SENT', 'DELAYED', 'DELIVERED', 'BOUNCED', 'COMPLAINED']
const STAGE_MS = 1400  // each step shows at least this long just after the action
const FRESH_MS = 90_000

/** Emails often go out and are delivered within a second or two, faster than the page re-reads. Just after the action
 *  (`since` under 90 s ago), walk the steps on screen from `from` to `end`, one per STAGE_MS, so the journey is visible,
 *  and bring the card into view once (it sits below the buttons). `shown`: the step being shown, `end` once caught up. */
export function useStaged(end: number, since: string | undefined, from = 1) {
  const [justNow] = useState(() => !!since && Date.now() - Date.parse(since) < FRESH_MS)
  const [shown, setShown] = useState(() => (justNow ? Math.min(from, end) : end))
  useEffect(() => {
    if (shown >= end) return
    const id = window.setTimeout(() => setShown((n) => n + 1), STAGE_MS)
    return () => window.clearTimeout(id)
  }, [shown, end])
  const scrolled = useRef(false)
  const cardRef = useCallback((el: HTMLElement | null) => {
    if (!el || !justNow || scrolled.current) return
    scrolled.current = true
    el.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'nearest' })
  }, [justNow])
  return { shown: Math.min(shown, end), cardRef }
}

const moving = (p: SanctionPack) => p.state === 'PENDING' || (emailMoving(p.decision_email) && !p.decision_email?.last_error)

/** After a manager approves or declines: the email on its way to the customer, step by step. */
export function EmailProgress({ app, reload }: TabProps) {
  const { data: p, reload: again } = useApi<SanctionPack>(`/applications/${app.id}/sanction-pack?v=${app.version}`, { pollMs: 2000, until: (x) => !moving(x) })
  const newer = !!p && p.version > app.version // the sanction letter was issued meanwhile: the rest of the page catches up
  useEffect(() => { if (newer) reload() }, [newer, reload])
  const e = p?.decision_email
  const declined = app.status === 'DECLINED'
  // where the email really is: 0 decided, then (approvals only) documents prepared, sent, delivered
  const real = !e ? 1 : declined ? (e.status === 'DELIVERED' ? 3 : SENT.includes(e.status) ? 2 : 1)
    : (e.status === 'DELIVERED' ? 4 : SENT.includes(e.status) ? 3 : 2)
  // only right after the decision itself: once sanctioned or disbursed, the email is old news
  const { shown, cardRef } = useStaged(real, ['APPROVED', 'DECLINED'].includes(app.status) ? app.updated_at : undefined)
  if (!p || (!e && p.state !== 'PENDING' && p.state !== 'FAILED')) return null

  const failed = e ? ['FAILED', 'BOUNCED', 'COMPLAINED'].includes(e.status) : p.state === 'FAILED'
  const sent = !!e && SENT.includes(e.status)
  const steps: { label: string; Icon: LucideIcon; done: boolean }[] = [
    { label: declined ? 'Declined' : 'Approved', Icon: Check, done: true },
    ...(declined ? [] : [{ label: 'Documents prepared', Icon: FileText, done: !!e }]),
    { label: 'Email sent', Icon: Send, done: sent },
    { label: 'Delivered', Icon: MailCheck, done: e?.status === 'DELIVERED' },
  ]
  const staging = shown < real
  const at = staging ? shown : steps.findIndex((s) => !s.done)
  const live = staging || moving(p)
  const label = staging ? steps[shown].label : ''
  const line = staging ? (label === 'Documents prepared' ? 'Preparing the loan documents…' : label === 'Email sent' ? 'Sending the email…' : 'Email sent, waiting for delivery…')
    : failed ? (e ? 'The email could not be delivered.' : 'The documents could not be prepared. Open Sanction pack to retry.')
    : at < 0 ? 'The customer has been told by email.'
    : !e ? 'Preparing the loan documents…'
    : sent ? (live ? 'Email sent, waiting for delivery…' : 'Email sent.')
    : live ? 'Sending the email…' : 'The email is waiting and will be sent automatically.'

  return (
    <>
      <section ref={cardRef} className="card arrive space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="section-head">{declined ? 'Decline email' : 'Approval email'}</h2>
          <p key={line} role="status" className={cn('arrive text-sm', failed ? 'text-problem' : at < 0 ? 'text-good' : 'text-ink-2')}>{line}</p>
        </div>
        <ol className="flex">
          {steps.map(({ label, Icon, done }, i) => {
            const state = staging ? (i < shown ? 'done' : i === shown ? 'active' : 'todo')
              : done ? 'done' : i !== at ? 'todo' : failed ? 'failed' : live ? 'active' : 'todo'
            const Shown = state === 'failed' ? X : Icon
            return (
              <li key={label} data-state={state} className="mail-step">
                {i > 0 && <span className="mail-step__line" aria-hidden="true" />}
                <span className="mail-step__dot"><Shown className="size-4" aria-hidden="true" /></span>
                <span className="text-xs">{label}</span>
              </li>
            )
          })}
        </ol>
      </section>
      {e?.can_resend && <EmailCard appId={app.id} e={e} onDone={again} />}
    </>
  )
}
