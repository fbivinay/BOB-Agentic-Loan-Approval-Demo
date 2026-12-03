import { useState } from 'react'
import { Loader2, ScanSearch } from 'lucide-react'
import { Field } from '@/components/Field'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, ApiError } from '@/lib/api'
import type { IncomeCheck } from '@/lib/types'
import { IncomeCheckResult } from '@/pages/enquiry/IncomeProof'

// Only what the customer asks for, and which documents they have. Income, EMIs and credit history are not asked: the CIBIL check
// gives the EMIs and the history, and the income comes from the ITR, salary slips or bank statement.
export type Loan = { amount: string; tenure: string; docs: string[]; incomeHere: boolean; declared: string }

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

/** Section 4: whether an existing customer's salary comes into this bank (then no bank statement is needed). */
export function DocumentFields({ value, onChange, existingCustomer, customerId, initialCheck, disabled }: {
  value: Loan
  onChange: (v: Loan) => void
  existingCustomer?: boolean // asks whether the salary is credited to their Bank of Baroda account
  customerId?: string | null // whose statement the declared income is checked against
  initialCheck?: IncomeCheck | null
  disabled?: boolean
}) {
  const [check, setCheck] = useState<IncomeCheck | null>(initialCheck ?? null)
  const [checking, setChecking] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  async function runCheck() {
    setChecking(true)
    setProblem(null)
    try {
      setCheck(await api<IncomeCheck>('/enquiries/income-check', { body: { customer_id: customerId, declared_net_income: value.declared || null } }))
    } catch (e) {
      setProblem(e instanceof ApiError ? e.message : 'The check could not be made.')
    } finally {
      setChecking(false)
    }
  }
  return (
    <fieldset disabled={disabled} className="space-y-4">
      {existingCustomer && (
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-0.5 accent-brand" checked={value.incomeHere} onChange={(e) => onChange({ ...value, incomeHere: e.target.checked })} />
          <span>
            Salary is credited to this Bank of Baroda account
            <span className="block text-xs text-muted-foreground">Then no bank statement is needed, and the bank's own record of the salary is used.</span>
          </span>
        </label>
      )}
      {existingCustomer && value.incomeHere && (
        <div className="space-y-3 pl-6">
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Customer's declared monthly income (₹)" htmlFor="declared">
              <Input id="declared" inputMode="numeric" value={value.declared} onChange={(e) => { onChange({ ...value, declared: e.target.value }); setCheck(null) }} placeholder="45000" />
            </Field>
            <Button variant="outline" onClick={runCheck} disabled={!customerId || checking}>
              {checking ? <Loader2 className="animate-spin" /> : <ScanSearch />} Check with bank statement
            </Button>
          </div>
          {problem && <p className="text-sm text-problem">{problem}</p>}
          {check && <IncomeCheckResult check={check} customerId={customerId} />}
        </div>
      )}
    </fieldset>
  )
}

export const emptyLoan: Loan = { amount: '', tenure: '36', docs: [], incomeHere: false, declared: '' }
