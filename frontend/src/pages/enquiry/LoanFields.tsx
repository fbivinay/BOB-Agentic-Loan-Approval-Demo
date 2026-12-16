import { Field } from '@/components/Field'
import { Input } from '@/components/ui/input'

// Only what the customer asks for, and which documents they have. Income, EMIs and credit history are not asked: the CIBIL check
// gives the EMIs and the history, and the income comes from the bank statement, salary slips or ITR.
export type Loan = { amount: string; tenure: string; docs: string[] }

/** Section 2: the loan amount and tenure. */
export function LoanFields({ value, onChange, disabled }: { value: Loan; onChange: (v: Loan) => void; disabled?: boolean }) {
  const set = (k: 'amount' | 'tenure') => (e: { target: { value: string } }) => onChange({ ...value, [k]: e.target.value })
  return (
    <fieldset disabled={disabled} className="grid grid-cols-3 gap-4">
      <Field label="Loan amount (₹)" htmlFor="amount">
        <Input id="amount" inputMode="numeric" value={value.amount} onChange={set('amount')} placeholder="300000" />
      </Field>
      <Field label="Tenure (months)" htmlFor="tenure">
        <Input id="tenure" inputMode="numeric" value={value.tenure} onChange={set('tenure')} placeholder="36" />
      </Field>
    </fieldset>
  )
}

export const emptyLoan: Loan = { amount: '', tenure: '36', docs: [] }
