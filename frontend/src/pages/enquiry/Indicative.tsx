import { CheckCircle2, CircleDashed, MinusCircle } from 'lucide-react'
import { Figure, FiguresPanel } from '@/components/Figure'
import { inr, months } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Indicative as Est } from '@/lib/types'
import { CreditScore } from '@/pages/enquiry/CreditScore'

/** The indicative check: never a decision. The formal assessment decides. */
export function Indicative({ est, onRefreshCredit, refreshingCredit }: { est: Est; onRefreshCredit?: () => void; refreshingCredit?: boolean }) {
  const req = est.indicative_for_request
  const has = (code: string) => est.documents.available.some((a) => a.code === code)
  const [lo, hi] = est.rate_range_percent
  const oneRate = lo === hi
  const sized = est.indicative_max_amount != null  // an income is known: the bank's salary record, or a declaration on older enquiries
  return (
    <section className="space-y-4">
      {/* without income (it comes from the ITR, salary slips or bank statement) only the rate and the EMI for the request are shown;
          the amount is sized at assessment. With the bank's own salary record (salary credited here), the limits too. */}
      <FiguresPanel cols={sized ? 4 : 2}>
        {sized && <Figure label="Looks possible for this request" value={inr(req.amount)} note={req.tenure_months ? `over ${months(req.tenure_months)}` : 'no tenure fits'} />}
        <Figure label={oneRate ? 'Rate' : 'Rate range'} value={oneRate ? `${lo}%` : `${lo}% – ${hi}%`} />
        <Figure label="EMI" value={!req.emi_range ? '—' : req.emi_range[0] === req.emi_range[1] ? inr(req.emi_range[0])
          : `${inr(req.emi_range[0])} – ${inr(req.emi_range[1])}`}
          note={req.tenure_months ? `for ${inr(req.amount)} over ${months(req.tenure_months)}` : undefined} />
        {sized && <Figure label="Monthly income" value={est.income_used ? inr(est.income_used) : '—'}
          note={est.inputs.document_income_source ? `from the ${est.inputs.document_income_source.toLowerCase()}`
            : est.inputs.declared_net_income ? 'declared by the customer' : undefined} />}
      </FiguresPanel>
      {est.notes.length > 0 && (
        <ul className="list-disc space-y-1 pl-5 text-xs text-ink-2">
          {est.notes.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
      {/* enquiries saved before the credit check (no `credit` at all) show no score box; a new-to-bank one without a PAN says why */}
      <div className={cn('grid gap-4', est.credit !== undefined && 'grid-cols-2')}>
        {est.credit !== undefined && <CreditScore credit={est.credit} rateTable={est.rate_table} checkedOn={est.as_of} emis={est.existing_emis}
          onRefresh={onRefreshCredit} refreshing={refreshingCredit} />}
        <div className="card space-y-2">
          <p className="text-sm font-medium">Documents</p>
          <ul className="space-y-1.5 text-xs">
            {est.documents.required.map((d) => (
              <li key={d.code} className="flex items-start gap-2">
                {has(d.code) ? <CheckCircle2 className="mt-px size-3.5 shrink-0 text-good" /> : <CircleDashed className="mt-px size-3.5 shrink-0 text-watch" />}
                <span>{d.label}{!has(d.code) && <span className="text-watch"> · still needed</span>}</span>
              </li>
            ))}
            {(est.documents.any_of ?? []).map((g) => {
              const any = g.options.some((o) => has(o.code))
              return (
                <li key={g.group} className="flex items-start gap-2">
                  {any ? <CheckCircle2 className="mt-px size-3.5 shrink-0 text-good" /> : <CircleDashed className="mt-px size-3.5 shrink-0 text-watch" />}
                  <span>
                    {g.label}, one of:{!any && <span className="text-watch"> still needed</span>}
                    <span className="mt-0.5 block space-y-0.5 text-muted-foreground">
                      {g.options.map((o, n) => <span key={o.code} className="block">{n === 0 ? '' : 'or '}{o.label}{has(o.code) && <span className="text-good"> · with them</span>}</span>)}
                    </span>
                  </span>
                </li>
              )
            })}
            {(est.documents.optional ?? []).map((d) => (
              <li key={d.code} className="flex items-start gap-2 text-muted-foreground">
                {has(d.code) ? <CheckCircle2 className="mt-px size-3.5 shrink-0 text-good" /> : <CircleDashed className="mt-px size-3.5 shrink-0" />}
                <span>{d.label} · if available</span>
              </li>
            ))}
            {est.documents.waived.map((d) => (
              <li key={d.code} className="flex items-start gap-2 text-muted-foreground">
                <MinusCircle className="mt-px size-3.5 shrink-0" />
                <span>{d.label} · not needed ({d.code === 'BANK_STATEMENT_6M' ? 'the salary is credited to this Bank of Baroda account' : 'the bank already holds it'})</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  )
}
