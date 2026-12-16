import { AlertTriangle, CheckCircle2, Loader2, RotateCcw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { AiPill, Banner } from '@/components/Labels'
import { Pill, StatusPill } from '@/components/StatusPill'
import { EmiTable, emiOf } from '@/components/EmiTable'
import { api } from '@/lib/api'
import { useAction, useApi } from '@/lib/useApi'
import { can, useSession } from '@/lib/session'
import { inr, months } from '@/lib/format'
import { statusLabel } from '@/lib/status'
import type { Assessment } from '@/lib/types'
import type { TabProps } from '@/pages/ApplicationDetail'
import { BlockSkeleton } from '@/components/AppShell'
import { CreditScore } from '@/pages/enquiry/CreditScore'
import { cn } from '@/lib/utils'

const KEY_RULES = ['R06', 'R08', 'R11', 'R12'] // job, repayment record, identity, documents: the facts shown when they pass

export function AssessmentTab({ app, reload }: TabProps) {
  const { me } = useSession()
  const run = useAction()
  const { data: a, error, reload: again } = useApi<Assessment>(`/applications/${app.id}/assessment?v=${app.version}`, { pollMs: 4000, until: (x) => x.state !== 'PENDING' })
  if (error) return <Banner tone="problem">{error.message}</Banner>
  if (!a) return <BlockSkeleton />

  if (a.state === 'PENDING') {
    return (
      <section className="card flex items-center gap-3">
        <Loader2 className="size-5 animate-spin text-brand" />
        <div>
          <p className="text-sm font-medium">Assessment running</p>
        </div>
      </section>
    )
  }
  if (a.state !== 'RECORDED' || !a.run?.output) {
    return (
      <section className="card space-y-3">
        {a.state === 'FAILED'
          ? <Banner tone="problem">The assessment stopped after {a.job?.attempts} attempts: {a.job?.last_error ?? 'no detail recorded'}</Banner>
          : <p className="text-sm text-muted-foreground">The assessment starts when the Loan Officer attests that the documents are complete and verified.</p>}
        {a.state === 'FAILED' && app.status === 'DOCS_VERIFIED' && can(me, 'application.forward') && (
          <Button onClick={() => run(() => api(`/applications/${app.id}/assessment`, { body: { expected_version: app.version } }), { ok: 'Assessment queued again', onDone: () => { again(); reload() } })}>
            <RotateCcw /> Run again
          </Button>
        )}
      </section>
    )
  }

  const o = a.run.output
  const income = o.evidence.income as { monthly?: string; months?: number; source?: string } | undefined
  const obligations = o.evidence.obligations as { monthly?: string } | undefined
  const rules = o.assessment.rules
  const problems = rules.filter((r) => r.status !== 'PASS' && r.status !== 'SKIPPED')
  const facts = [...problems, ...rules.filter((r) => r.status === 'PASS' && KEY_RULES.includes(r.id))]
  const limit = rules.find((r) => r.id === 'R10')?.details.foir_limit_percent
  const asked = app.terms.find((t) => t.kind === 'REQUESTED')
  const offer = a.eligible_terms
  const offerEmi = o.assessment.figures.recommended_emi as string | null | undefined
  const rate = offer ? offer.rate_bp / 100 : undefined
  const changed = app.loan?.changed ? app.loan : null
  // the loan asked for, beside it the one recommended when that differs, and the new terms when a manager changed them
  const loans = [
    ...(asked ? [{ label: 'Requested', amount: asked.amount, tenure: asked.tenure_months, rate, emi: offer ? emiOf(Number(asked.amount), offer.rate_bp / 100, asked.tenure_months) : Number(asked.emi) }] : []),
    ...(offer && offerEmi && !(asked && Number(asked.amount) === Number(offer.amount) && asked.tenure_months === offer.tenure_months)
      ? [{ label: 'Recommended', amount: offer.amount, tenure: offer.tenure_months, rate, emi: Number(offerEmi) }] : []),
    ...(changed ? [{ label: 'New terms', amount: changed.amount, tenure: changed.tenure_months, rate: Number(changed.rate_percent), emi: Number(changed.emi) }] : []),
  ]
  const count = (status: string) => rules.filter((r) => r.status === status).length
  const docs = a.run.steps.find((x) => x.step === 'load_application')?.verified_documents
  // what the AI did, one plain line a step
  const did: [string, string][] = [
    ['Checked the documents', Array.isArray(docs) ? `${docs.filter((d) => d !== 'PHOTOGRAPH').length} verified` : 'Verified'],
    ['Read the credit report', o.credit_profile?.score != null && o.credit_profile.score >= 0 ? `CIBIL score ${o.credit_profile.score}` : o.credit_lookup.found ? 'No CIBIL score' : 'No record found'],
    ['Worked out the income', income?.monthly ? `${inr(income.monthly)} a month` : 'Not known'],
    ['Added up the EMIs already paid', `${inr(obligations?.monthly ?? 0)} a month`],
    ["Checked the bank's rules", [`${count('PASS')} passed`, count('FAIL') && `${count('FAIL')} failed`, count('NEEDS_REVIEW') && `${count('NEEDS_REVIEW')} for a person to check`].filter(Boolean).join(', ')],
    ['Gave its recommendation', `${statusLabel(o.recommendation)}${offer && o.recommendation !== 'POTENTIALLY_INELIGIBLE' ? `: ${inr(offer.amount)} for ${months(offer.tenure_months)}` : ''}`],
  ]

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-[18.5rem_1fr] gap-4">
        {o.credit_profile && (
          <CreditScore rateTable={undefined} credit={{ score: o.credit_profile.score ?? -1, source: o.credit_profile.source, history_status: o.credit_profile.history_status,
            checked_for: o.credit_profile.period_start, checked_on: o.credit_profile.generated_at }} />
        )}
        <section className={cn('card space-y-2', !o.credit_profile && 'col-span-2')}>
          <h2 className="section-head">EMI</h2>
          <EmiTable loans={loans} income={income?.monthly ? Number(income.monthly) : null} paid={Number(obligations?.monthly ?? 0)} limit={limit == null ? null : Number(limit)} />
        </section>
      </div>

      <section className="card space-y-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="section-head">Key facts</h2>
          <AiPill recommendation={o.recommendation} />
        </div>
        <ul className="space-y-1.5 text-sm">
          {facts.map((r) => (
            <li key={r.id} className="flex items-start gap-2">
              {r.status === 'PASS' ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-good" aria-label="Passed" />
                : <AlertTriangle className={cn('mt-0.5 size-4 shrink-0', r.status === 'FAIL' ? 'text-problem' : 'text-watch')} aria-label={statusLabel(r.status)} />}
              {r.message}
            </li>
          ))}
        </ul>
      </section>

      <section className="card space-y-3">
        <h2 className="section-head">What the AI did</h2>
        <ol className="divide-y divide-line text-sm">
          {did.map(([step, result], i) => (
            <li key={step} className="flex items-center gap-3 py-2">
              <span className="grid size-6 shrink-0 place-items-center rounded-full bg-brand/10 text-xs font-semibold text-brand">{i + 1}</span>
              <span>{step}</span>
              <span className="ml-auto text-right font-medium tabular-nums">{result}</span>
            </li>
          ))}
        </ol>
      </section>

      <details className="space-y-3">
        <summary className="cursor-pointer text-sm text-muted-foreground">All rules checked</summary>
      <section className="data-table-wrap">
        <table className="data-table">
          <thead><tr><th>Rule</th><th>Result</th><th>What was found</th><th>Figure basis</th></tr></thead>
          <tbody>
            {o.assessment.rules.map((r) => (
              <tr key={r.id}>
                <td className="whitespace-normal!"><span className="font-mono text-[0.65rem] text-muted-foreground">{r.id}</span> {r.title}</td>
                <td><StatusPill status={r.status} /></td>
                <td className="whitespace-normal! text-ink-2">{r.message}</td>
                <td><Pill tone={r.confidence === 'VERIFIED' ? 'good' : 'neutral'}>{statusLabel(r.confidence)}</Pill></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      </details>
    </div>
  )
}
