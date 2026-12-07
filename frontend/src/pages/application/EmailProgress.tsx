import { useEffect } from 'react'
import { Check, FileText, MailCheck, Send, X, type LucideIcon } from 'lucide-react'
import { useApi } from '@/lib/useApi'
import { cn } from '@/lib/utils'
import type { SanctionPack } from '@/lib/types'
import type { TabProps } from '@/pages/ApplicationDetail'
import { EmailCard, emailMoving } from '@/pages/application/SanctionTab'

const moving = (p: SanctionPack) => p.state === 'PENDING' || (emailMoving(p.decision_email) && !p.decision_email?.last_error)

/** After a manager approves or declines: the email on its way to the customer, step by step. */
export function EmailProgress({ app, reload }: TabProps) {
  const { data: p, reload: again } = useApi<SanctionPack>(`/applications/${app.id}/sanction-pack?v=${app.version}`, { pollMs: 2000, until: (x) => !moving(x) })
  const newer = !!p && p.version > app.version // the sanction letter was issued meanwhile: the rest of the page catches up
  useEffect(() => { if (newer) reload() }, [newer, reload])
  const e = p?.decision_email
  if (!p || (!e && p.state !== 'PENDING' && p.state !== 'FAILED')) return null

  const declined = app.status === 'DECLINED'
  const failed = e ? ['FAILED', 'BOUNCED', 'COMPLAINED'].includes(e.status) : p.state === 'FAILED'
  const sent = !!e && ['SENT', 'DELAYED', 'DELIVERED', 'BOUNCED', 'COMPLAINED'].includes(e.status)
  const steps: { label: string; Icon: LucideIcon; done: boolean }[] = [
    { label: declined ? 'Declined' : 'Approved', Icon: Check, done: true },
    ...(declined ? [] : [{ label: 'Documents prepared', Icon: FileText, done: !!e }]),
    { label: 'Email sent', Icon: Send, done: sent },
    { label: 'Delivered', Icon: MailCheck, done: e?.status === 'DELIVERED' },
  ]
  const at = steps.findIndex((s) => !s.done)
  const live = moving(p)
  const line = failed ? (e ? 'The email could not be delivered.' : 'The documents could not be prepared. Open Sanction pack to retry.')
    : at < 0 ? 'The customer has been told by email.'
    : !e ? 'Preparing the loan documents…'
    : sent ? (live ? 'Email sent, waiting for delivery…' : 'Email sent.')
    : live ? 'Sending the email…' : 'The email is waiting and will be sent automatically.'

  return (
    <>
      <section className="card arrive space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="section-head">{declined ? 'Decline email' : 'Approval email'}</h2>
          <p key={line} role="status" className={cn('arrive text-sm', failed ? 'text-problem' : at < 0 ? 'text-good' : 'text-ink-2')}>{line}</p>
        </div>
        <ol className="flex">
          {steps.map(({ label, Icon, done }, i) => {
            const state = done ? 'done' : i !== at ? 'todo' : failed ? 'failed' : live ? 'active' : 'todo'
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
