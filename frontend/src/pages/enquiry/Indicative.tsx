import { CheckCircle2, XCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { EmiTable, emiOf } from '@/components/EmiTable'
import { Figure, FiguresPanel } from '@/components/Figure'
import { inr, months } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { Indicative as Est } from '@/lib/types'
import { CreditScore } from '@/pages/enquiry/CreditScore'

export type Offer = { amount: number; tenure: number }

/** The loan to go ahead with when the one asked for does not fit: the amount that fits its tenure or, when none does, the tenure that fits
 *  the amount best. Null when the request fits, no loan is possible, or the income is not known. */
function recommended(est: Est): Offer | null {
  const req = est.indicative_for_request
  const asked = { amount: Number(est.requested.amount), tenure: est.requested.tenure_months }
  if (!est.likely_eligible || est.indicative_max_amount == null) return null
  if (req.emi_range && req.tenure_months) {
    return Number(req.amount) === asked.amount && req.tenure_months === asked.tenure ? null : { amount: Number(req.amount), tenure: req.tenure_months }
  }
  const fits = Object.entries(est.indicative_by_tenure).map(([t, a]) => ({ tenure: Number(t), amount: Number(a) })).sort((x, y) => x.tenure - y.tenure)
  const best = fits.find((f) => f.amount >= asked.amount) ?? fits.reduce<Offer | null>((b, f) => (!b || f.amount > b.amount ? f : b), null)
  return best && best.amount > 0 ? { tenure: best.tenure, amount: Math.min(best.amount, asked.amount) } : null
}

/** Can the customer pay it: the loan asked for beside the one recommended, as the assessment will show it. In red, why not. */
function Affordability({ est, onUse }: { est: Est; onUse?: (o: Offer) => void }) {
  const income = est.income_used ? Number(est.income_used) : null
  const foir = est.foir_limit_percent
  const paid = Number(est.existing_emis)
  const rate = Number(est.rate_range_percent[1])
  const left = income !== null && foir ? (income * foir) / 100 - paid : null
  const offer = recommended(est)
  // the table says these; what else the estimate notes is kept (a low score, age, no score)
  const notes = est.notes.filter((n) => !/^(Income read by AI|Existing EMIs of|The requested )/.test(n))
  const stops = notes.filter((n) => /not eligible|^The minimum loan/.test(n))
  if (left !== null && left <= 0) stops.unshift(`EMIs are already ${left < 0 ? 'above' : 'at'} the ${foir}% limit (FOIR). No room for a new loan.`)
  else if (left !== null && !est.indicative_for_request.emi_range && !offer && !stops.length) stops.push(`Only ${inr(left)} a month is left. Too little for the smallest loan.`)
  const option = (label: string, o: Offer) => ({ label, ...o, emi: emiOf(o.amount, rate, o.tenure) })
  return (
    <div className="card space-y-3">
      <p className="text-sm font-medium">Can they afford it?</p>
      <EmiTable income={income} paid={paid} limit={foir}
        loans={[option('Requested', { amount: Number(est.requested.amount), tenure: est.requested.tenure_months }), ...(offer ? [option('Recommended', offer)] : [])]} />
      {stops.length > 0 ? (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-problem/30 bg-problem-bg px-3.5 py-2.5 text-sm text-problem">
          <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <div><p className="font-semibold">Loan not possible</p>{stops.map((n) => <p key={n}>{n}</p>)}</div>
        </div>
      ) : offer ? (
        onUse && <Button className="w-full" onClick={() => onUse(offer)}><CheckCircle2 /> Go ahead with {inr(offer.amount)} for {months(offer.tenure)}</Button>
      ) : left !== null && (
        <p className="flex items-center gap-2 text-sm font-medium text-good"><CheckCircle2 className="size-4" /> Within the {foir}% limit (FOIR)</p>
      )}
      {notes.filter((n) => !stops.includes(n)).map((n) => <p key={n} className="text-xs text-muted-foreground">{n}</p>)}
    </div>
  )
}

/** The indicative check: never a decision. The formal assessment decides. */
export function Indicative({ est, onRefreshCredit, refreshingCredit, onUse }: {
  est: Est; onRefreshCredit?: () => void; refreshingCredit?: boolean; onUse?: (o: Offer) => void
}) {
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
        <Affordability est={est} onUse={onUse} />
      </div>
    </section>
  )
}
