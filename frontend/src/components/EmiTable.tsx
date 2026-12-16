import { inr, months } from '@/lib/format'
import { cn } from '@/lib/utils'

export type LoanOption = { label: string; amount: string | number; tenure: number; emi: number; rate?: number }

/** The EMI of a loan in whole rupees, as the policy engine works it out. */
export function emiOf(amount: number, ratePercent: number, n: number): number {
  const r = ratePercent / 1200
  return Math.round(r === 0 ? amount / n : (amount * r * (1 + r) ** n) / ((1 + r) ** n - 1))
}

/** The loan asked for and, beside it, the one recommended: what each does to the customer's EMIs. Red is over the limit, green within it. */
export function EmiTable({ loans, income, paid, limit }: { loans: LoanOption[]; income: number | null; paid: number; limit?: number | null }) {
  const share = (l: LoanOption) => (income ? ((paid + l.emi) * 100) / income : null)
  const rows: [string, (l: LoanOption) => string][] = [
    ['Loan', (l) => inr(l.amount)],
    ...(loans.every((l) => l.rate != null) ? [['Interest rate', (l: LoanOption) => `${l.rate!.toFixed(2)}% a year`]] as [string, (l: LoanOption) => string][] : []),
    ['Tenure', (l) => months(l.tenure)], ['Monthly income', () => (income ? inr(income) : 'Not known yet')],
    ['EMIs already paid', () => inr(paid)], ['New EMI', (l) => inr(l.emi)], ['Total EMIs', (l) => inr(paid + l.emi)],
  ]
  return (
    <table className="w-full text-sm tabular-nums">
      <thead><tr className="text-xs text-muted-foreground"><td />{loans.map((l) => <th key={l.label} scope="col" className="py-1.5 pl-3 text-right whitespace-nowrap font-medium">{l.label}</th>)}</tr></thead>
      <tbody>
        {rows.map(([label, value]) => (
          <tr key={label} className="border-t border-line"><td className="py-1.5 text-muted-foreground">{label}</td>{loans.map((l) => <td key={l.label} className="py-1.5 pl-3 text-right whitespace-nowrap">{value(l)}</td>)}</tr>
        ))}
        <tr className="border-t border-line font-semibold">
          <td className="py-1.5">Share of income{limit != null && ` (limit ${limit}%)`}</td>
          {loans.map((l) => {
            const s = share(l)
            return <td key={l.label} className={cn('py-1.5 pl-3 text-right whitespace-nowrap', s !== null && limit != null && (s > limit ? 'text-problem' : 'text-good'))}>{s === null ? '—' : `${s.toFixed(1)}%`}</td>
          })}
        </tr>
      </tbody>
    </table>
  )
}
