import { CheckCircle2, XCircle } from 'lucide-react'
import { Figure, FiguresPanel } from '@/components/Figure'
import { inr, months } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Indicative as Est } from '@/lib/types'
import { CreditScore } from '@/pages/enquiry/CreditScore'

/** Can the customer pay it: income, the share of it that may go to EMIs (FOIR), what they already pay, and what is left. In red, why not. */
function Affordability({ est }: { est: Est }) {
  const req = est.indicative_for_request
  const income = est.income_used ? Number(est.income_used) : null
  const foir = est.foir_limit_percent
  const paid = Number(est.existing_emis)
  const limit = income !== null && foir ? (income * foir) / 100 : null
  const left = limit === null ? null : limit - paid
  // the table says these two; what else the estimate notes is kept (a low score, age, no score, an amount above the limit)
  const notes = est.notes.filter((n) => !/^(Income read by AI|Existing EMIs of)/.test(n))
  const stops = notes.filter((n) => /not eligible|^The minimum loan/.test(n))
  if (left !== null && left <= 0) stops.unshift(`EMIs are already ${left < 0 ? 'above' : 'at'} the ${foir}% limit (FOIR). No room for a new loan.`)
  else if (left !== null && !req.emi_range && !stops.length) {
    stops.push(est.likely_eligible
      ? `The EMI is too high over ${months(req.tenure_months ?? 0)}. Try a longer tenure.` : `Only ${inr(left)} a month is left. Too little for the smallest loan.`)
  }
  const rows: [string, string, string?][] = [
    ['Monthly income', income === null ? 'Not known yet' : inr(income)],
    [`Most that can go to EMIs${foir ? ` (${foir}%)` : ''}`, limit === null ? '—' : inr(limit)],
    ['EMIs already paid', inr(paid)],
    ['Left for a new EMI', left === null ? '—' : left > 0 ? inr(left) : left < 0 ? `None, ${inr(-left)} over` : 'None', left === null ? '' : left > 0 ? 'text-good' : 'text-problem'],
  ]
  if (req.emi_range) rows.push(['EMI for this loan', inr(req.emi_range[1])])
  return (
    <div className="card space-y-3">
      <p className="text-sm font-medium">Can they afford it?</p>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-muted-foreground"><th className="py-1 font-medium"><span className="sr-only">Item</span></th><th className="py-1 text-right font-medium">Per month</th></tr>
        </thead>
        <tbody>
          {rows.map(([label, value, tone]) => (
            <tr key={label} className={cn('border-t border-line', tone && 'font-semibold', tone)}>
              <td className="py-2 pr-2">{label}</td>
              <td className="py-2 text-right tabular-nums">{value}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {stops.length > 0 ? (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-problem/30 bg-problem-bg px-3.5 py-2.5 text-sm text-problem">
          <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <div><p className="font-semibold">Loan not possible</p>{stops.map((n) => <p key={n}>{n}</p>)}</div>
        </div>
      ) : left !== null && (
        <p className="flex items-center gap-2 text-sm font-medium text-good"><CheckCircle2 className="size-4" /> Within the {foir}% limit (FOIR)</p>
      )}
      {notes.filter((n) => !stops.includes(n)).map((n) => <p key={n} className="text-xs text-muted-foreground">{n}</p>)}
    </div>
  )
}

/** The indicative check: never a decision. The formal assessment decides. */
export function Indicative({ est, onRefreshCredit, refreshingCredit }: { est: Est; onRefreshCredit?: () => void; refreshingCredit?: boolean }) {
  const req = est.indicative_for_request
  const [lo, hi] = est.rate_range_percent
  const oneRate = lo === hi
  const sized = est.indicative_max_amount != null  // an income is known: the bank's salary record, or a declaration on older enquiries
  const none = sized && !req.emi_range  // what the income leaves room for is below the minimum loan
  return (
    <section className="space-y-4">
      {/* without income (it comes from the ITR, salary slips or bank statement) only the rate and the EMI for the request are shown;
          the amount is sized at assessment. With the bank's own salary record (salary credited here), the limits too. */}
      <FiguresPanel cols={sized ? 4 : 2}>
        {sized && <Figure tone={none ? 'problem' : undefined} label={none ? 'Possible for this request' : 'Looks possible for this request'} value={none ? 'No loan' : inr(req.amount)}
          note={!req.tenure_months ? 'no tenure fits' : none ? 'below the minimum loan' : `over ${months(req.tenure_months)}`} />}
        <Figure label={oneRate ? 'Rate' : 'Rate range'} value={oneRate ? `${lo}%` : `${lo}% – ${hi}%`} />
        <Figure label="EMI" value={!req.emi_range ? '—' : req.emi_range[0] === req.emi_range[1] ? inr(req.emi_range[0])
          : `${inr(req.emi_range[0])} – ${inr(req.emi_range[1])}`}
          note={none ? 'no loan to repay' : req.tenure_months ? `for ${inr(req.amount)} over ${months(req.tenure_months)}` : undefined} />
        {sized && <Figure label="Monthly income" value={est.income_used ? inr(est.income_used) : '—'}
          note={est.inputs.document_income_source ? `from the ${est.inputs.document_income_source.toLowerCase()}`
            : est.inputs.declared_net_income ? 'declared by the customer' : undefined} />}
      </FiguresPanel>
      {/* enquiries saved before the credit check (no `credit` at all) show no score box; a new-to-bank one without a PAN says why */}
      <div className={cn('grid gap-4', est.credit !== undefined && 'grid-cols-2')}>
        {est.credit !== undefined && <CreditScore credit={est.credit} rateTable={est.rate_table} checkedOn={est.as_of} emis={est.existing_emis}
          onRefresh={onRefreshCredit} refreshing={refreshingCredit} />}
        <Affordability est={est} />
      </div>
    </section>
  )
}
