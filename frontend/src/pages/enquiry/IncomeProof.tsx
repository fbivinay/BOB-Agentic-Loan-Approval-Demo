import { useEffect, useRef, useState, type ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, FileDown, FileText, Loader2, Upload } from 'lucide-react'
import { toast } from 'sonner'
import { API_URL } from '@/lib/api'
import { supabase } from '@/lib/supabase'
import { Button } from '@/components/ui/button'
import { selectClass } from '@/components/Field'
import { inr } from '@/lib/format'
import type { Enquiry, IncomeCheck, IncomeReading } from '@/lib/types'
import { Pill } from '@/components/StatusPill'

export const INCOME_TYPES = [
  { code: 'ITR', label: 'Income tax return' },
  { code: 'SALARY_SLIP', label: 'Salary slip' },
  { code: 'BANK_STATEMENT', label: 'Bank statement' },
  { code: 'PENSION_ORDER', label: 'Pension proof' },
  { code: 'PAN_CARD', label: 'PAN card' },
  { code: 'AADHAAR_MASKED', label: 'Aadhaar (masked)' },
  { code: 'DRIVING_LICENCE', label: 'Driving licence' },
  { code: 'PASSPORT', label: 'Passport' },
] as const
export type IncomeType = (typeof INCOME_TYPES)[number]['code']
/** Three upload sections, each required: income proof, the PAN card, and ID proof (one of masked Aadhaar, driving licence or passport). */
export type DocGroup = 'income' | 'pan' | 'id'
export const SECOND_ID = ['AADHAAR_MASKED', 'DRIVING_LICENCE', 'PASSPORT']
export const groupOf = (code: string): DocGroup => (code === 'PAN_CARD' ? 'pan' : SECOND_ID.includes(code) ? 'id' : 'income')
export const GROUP_TITLE: Record<DocGroup, string> = { income: 'Income proof', pan: 'PAN card', id: 'ID proof: Aadhaar, driving licence or passport' }
/** The income proof that is mandatory for this kind of employment: the ITR for the self-employed, the pension proof for a pensioner. */
export const mandatoryIncome = (employment: string): 'ITR' | 'PENSION_ORDER' | null =>
  employment.startsWith('SELF_EMPLOYED') ? 'ITR' : employment === 'PENSIONER' ? 'PENSION_ORDER' : null
/** The income proof still missing (the same rule the server applies before conversion): the 6-month bank statement is mandatory for everyone. */
export const missingIncome = (employment: string, kinds: string[]) => ['BANK_STATEMENT', mandatoryIncome(employment)]
  .filter((code) => code && !kinds.includes(code)).map((code) => INCOME_TYPES.find((t) => t.code === code)!.label)
export const incomeHelp = (employment: string) => `6-month bank statement${{ ITR: ' and income tax return are', PENSION_ORDER: ' and pension proof are', none: ' is' }[mandatoryIncome(employment) ?? 'none']} required. The rest is optional.`
/** What is still missing of the PAN card and ID proof, from the kinds uploaded or chosen (the same rule the server applies before conversion). */
export const missingId = (kinds: string[]) => [...(kinds.includes('PAN_CARD') ? [] : ['PAN card']),
  ...(kinds.some((k) => SECOND_ID.includes(k)) ? [] : ['Aadhaar, driving licence or passport'])]

/** What the AI read from one income document: just the main information. */
export function ReadingRow({ name, reading, action }: { name: string; reading: IncomeReading | null; action?: ReactNode }) {
  if (!reading || reading.not_read) {
    return (
      <li className="flex items-start gap-2 py-2.5 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-watch" />
        <span className="min-w-0 flex-1">{name}<span className="block text-xs text-muted-foreground">Could not be read now{reading?.not_read ? `: ${reading.not_read}` : ''}. It is read again in the application.</span></span>
        {action}
      </li>
    )
  }
  return (
    <li className="flex items-start gap-2 py-2.5 text-sm">
      <FileText className="mt-0.5 size-4 shrink-0 text-brand" />
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span className="font-medium">{reading.kind}{reading.period && <span className="font-normal text-muted-foreground"> · {reading.period}</span>}</span>
          {reading.monthly_income && <span className="tabular-nums font-semibold">{inr(reading.monthly_income)} a month</span>}
        </span>
        <span className="block text-xs text-muted-foreground">
          {reading.name ?? 'No name found'}
          {reading.name_matches === true && <CheckCircle2 className="ml-1 inline size-3 text-good" />}
          {reading.name_matches === false && <span className={reading.accepted ? 'text-muted-foreground' : 'text-problem'}> · name differs from the customer's</span>}
          {reading.issuer && ` · ${reading.issuer}`}
          {reading.monthly_income && ` · ${reading.basis}`}
          {reading.emi_per_month && ` · EMIs paid ${inr(reading.emi_per_month)} a month`}
        </span>
        {reading.problems?.map((p) => reading.accepted
          ? <span key={p} className="block text-xs text-muted-foreground"><CheckCircle2 className="mr-1 inline size-3 text-good" />{p}: passed by {reading.accepted.by_name}</span>
          : <span key={p} className="block text-xs font-medium text-problem"><AlertTriangle className="mr-1 inline size-3" />{p}</span>)}
        <span className="block text-xs text-muted-foreground">{reading.read_how} · {name}</span>
      </span>
      {action}
    </li>
  )
}

// a problem in a few words; the section below gives the full detail
const short = (text: string) => (text.startsWith('Name') ? 'Name does not match' : text.startsWith('Date of birth') ? 'Date of birth does not match'
  : text.startsWith('PAN') ? 'PAN does not match' : text.startsWith('Salary slips show') ? 'Salary slips and bank statement do not match'
  : text.startsWith('Bank statement covers') ? 'Bank statement is less than 6 months'
  : text.startsWith('Pension proof shows') ? 'Pension proof and bank statement do not match' : text.startsWith('Income tax return shows') ? 'Tax return and bank statement do not match' : text)

/** The documents at a glance: a green tick when the AI found everything correct, the mistake in a few red words when not. */
export function DocumentsSummary({ e }: { e: Enquiry }) {
  const incomeHere = Boolean(e.indicative.inputs.income_credited_here)
  // once converted, anything missing is asked for in the application
  const needed = e.status === 'DRAFT' ? missingIncome(e.applicant.employment_type, e.income_documents.map((d) => d.doc_type)) : []
  const rows = (['pan', 'id', 'income'] as const).map((group) => {
    const docs = e.income_documents.filter((d) => groupOf(d.doc_type) === group)
    const mistakes = [...new Set([...(group === 'income' && docs.length ? needed.map((n) => `${n} missing`) : []), ...(e.problem_items ?? []).filter((p) => p.section === group).map((p) => short(p.text)),
      ...(docs.some((d) => !d.reading || d.reading.not_read) ? ['Could not be read'] : []),
      // the AI found no name, or an income document with no income on it: nothing to call correct
      ...(docs.some((d) => d.reading && !d.reading.not_read && !d.reading.name) ? ['No name found'] : []),
      ...(group === 'income' && docs.some((d) => d.reading && !d.reading.not_read && !d.reading.monthly_income) ? ['No income found'] : [])])]
    const passed = (e.passed_items ?? []).some((p) => p.section === group)
    const notNeeded = group === 'income' && !docs.length && incomeHere && !needed.length
    // an inflated slip looks perfect on its own: with no statement to compare, the income is not called verified
    const unchecked = group === 'income' && docs.length > 0 && !docs.some((d) => d.doc_type === 'BANK_STATEMENT')
    return { group, mistakes, passed, notNeeded, unchecked, missing: !docs.length && !notNeeded, kinds: [...new Set(docs.map((d) => INCOME_TYPES.find((t) => t.code === d.doc_type)?.label ?? d.doc_type))] }
  })
  // papers with no upload here (business proof) are taken in the application
  const later = e.indicative.documents.required.filter((d) => !['PAN_CARD', 'ADDRESS_PROOF', 'BANK_STATEMENT_6M', 'ITR_2Y', 'PENSION_PROOF'].includes(d.code))
  return (
    <section className="card space-y-3">
      <h2 className="section-head">Documents</h2>
      <ul className="divide-y divide-line text-sm">
        {rows.map((r) => (
          <li key={r.group} className="flex items-center justify-between gap-4 py-2.5">
            <span>{{ pan: 'PAN card', id: 'ID proof', income: 'Income proof' }[r.group]}{r.group !== 'pan' && r.kinds.length > 0 && <span className="text-muted-foreground"> · {r.kinds.join(', ')}</span>}</span>
            {r.mistakes.length > 0 ? (
              <span className="flex items-center gap-1.5 rounded-lg bg-problem-bg px-2.5 py-1 font-medium text-problem"><AlertTriangle className="size-4 shrink-0" />{r.mistakes.join(' · ')}</span>
            ) : r.missing ? <span className="font-medium text-watch">{r.group === 'income' && needed.length ? `${needed.join(' and ')} not uploaded` : 'Not uploaded'}</span>
              : r.notNeeded ? <span className="text-muted-foreground">Not needed: salary is paid into this bank</span>
              : r.unchecked ? <span className="flex items-center gap-1.5 font-medium text-watch"><AlertTriangle className="size-4 shrink-0" />Income not checked: add bank statement</span> : <Verified byStaff={r.passed} />}
          </li>
        ))}
        {later.map((d) => <li key={d.code} className="flex justify-between gap-4 py-2.5"><span>{d.label}</span><span className="text-muted-foreground">Upload in the application</span></li>)}
      </ul>
    </section>
  )
}

const Verified = ({ byStaff }: { byStaff: boolean }) => (
  <span className="flex items-center gap-1.5 font-medium text-good"><CheckCircle2 className="size-4 shrink-0" />{byStaff ? 'Verified by staff' : 'AI Agents Verified'}</span>
)

/** Choose the kind of document within one section (income proof, PAN card or ID proof) and the file. Starts on `initial`: the kind last
 * chosen. The PAN card section has one kind, so it has no choice to make. Income proof takes several files at once (3 slips, 2 ITRs). */
export function IncomePicker({ onPick, busy, group = 'income', initial, employment = '' }: { onPick: (type: IncomeType, files: File[]) => void; busy?: boolean; group?: DocGroup; initial?: string; employment?: string }) {
  const kinds = INCOME_TYPES.filter((t) => groupOf(t.code) === group)
  const must = mandatoryIncome(employment)
  const note = (code: string) => (group !== 'income' ? '' : code === 'BANK_STATEMENT' ? ', 6 months (required)' : code === must ? ' (required)' : ' (optional)')
  const [type, setType] = useState<IncomeType>(kinds.find((k) => k.code === initial)?.code ?? (group === 'income' ? 'BANK_STATEMENT' : kinds[0].code))
  const input = useRef<HTMLInputElement>(null)
  return (
    <div className="flex flex-wrap items-center gap-2">
      {kinds.length > 1 && (
        <select className={`${selectClass} w-64`} value={type} onChange={(e) => setType(e.target.value as IncomeType)} disabled={busy} aria-label="Kind of document">
          {kinds.map((t) => <option key={t.code} value={t.code}>{t.label}{note(t.code)}</option>)}
        </select>
      )}
      <input ref={input} type="file" accept=".pdf,.png,.jpg,.jpeg" className="hidden" multiple={group === 'income'}
        onChange={(e) => { const files = [...(e.target.files ?? [])]; e.target.value = ''; if (files.length) onPick(type, files) }} />
      <Button variant="outline" onClick={() => input.current?.click()} disabled={busy}>
        {busy ? <Loader2 className="animate-spin" /> : <Upload />} {group === 'pan' ? 'Upload PAN card' : 'Upload'}
      </Button>
      {group === 'income' && <span className="text-xs text-muted-foreground">You can select several files at once.</span>}
    </div>
  )
}

const monthIN = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { month: 'short', year: '2-digit' })

const VERDICT = { MATCHES: ['good', 'Matches the statement'], DIFFERS: ['problem', 'Differs from the statement'], NO_INCOME: ['watch', 'No salary paid here'],
  NO_STATEMENT: ['watch', 'No statement'], NOT_DECLARED: ['neutral', 'Statement'] } as const

/** Opens the last 6 months of the customer's statement as a PDF (a window opened at once, so it is not blocked as a pop-up). */
export async function openStatement(customerId: string) {
  const w = window.open('', '_blank')
  try {
    const token = (await supabase.auth.getSession()).data.session?.access_token
    const r = await fetch(`${API_URL}/enquiries/statement.pdf?customer_id=${encodeURIComponent(customerId)}`, { headers: { Authorization: `Bearer ${token}` } })
    if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? `The server answered ${r.status}`)
    const url = URL.createObjectURL(await r.blob())
    if (w) w.location.href = url
    else window.location.href = url
  } catch (e) {
    w?.close()
    toast.error(e instanceof Error ? e.message : 'The statement could not be opened')
  }
}

/** The declared income against the last 6 months of this bank's statement: each month's income credits or, with none, its largest credit. */
export function IncomeCheckResult({ check, customerId }: { check: IncomeCheck; customerId?: string | null }) {
  const [tone, label] = VERDICT[check.verdict]
  return (
    <div className="arrive space-y-2 rounded-lg border border-border px-3 py-2.5">
      <div className="flex items-start justify-between gap-3">
        <p className="flex flex-wrap items-center gap-2 text-sm"><Pill tone={tone}>{label}</Pill><span className="text-ink-2">{check.text}</span></p>
        {customerId && check.months > 0 && (
          <Button size="sm" variant="outline" onClick={() => void openStatement(customerId)}><FileDown /> Statement (PDF)</Button>
        )}
      </div>
      {check.by_month.length > 0 && (
        <div className="grid grid-cols-6 gap-1 text-center text-xs">
          {check.by_month.map((m) => (
            <span key={m.month} className="rounded bg-muted px-1 py-1">
              <span className="block text-muted-foreground">{monthIN(m.month)}</span>
              {Number(m.income)
                ? <span className="tabular-nums">{inr(m.income)}</span>
                : <span className="block tabular-nums text-muted-foreground" title="No salary that month: the largest single credit">
                    {m.largest_credit ? <>largest {inr(m.largest_credit)}</> : '—'}
                  </span>}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

const REVIEW_STEPS = ['Reading the document', 'Finding the income figures', 'Checking the name and the period', 'Working out the monthly income']

/** While the AI reads an income document: its steps light up one after another (only opacity and transform animate: no lag). */
export function AiReviewing({ label }: { label: string }) {
  const [step, setStep] = useState(0)
  useEffect(() => {
    const id = window.setInterval(() => setStep((s) => Math.min(s + 1, REVIEW_STEPS.length - 1)), 1600)
    return () => window.clearInterval(id)
  }, [])
  return (
    <div className="ai-review space-y-2 rounded-lg border border-brand/30 bg-brand/5 px-4 py-3" role="status" aria-live="polite">
      <p className="flex items-center gap-2 text-sm font-medium">
        <span className="ai-review__orb" aria-hidden="true" /> AI agents are reviewing {label}
      </p>
      <ol className="space-y-1 pl-1 text-xs">
        {REVIEW_STEPS.map((s, i) => (
          <li key={s} className={`ai-review__step flex items-center gap-2 ${i < step ? 'is-done' : i === step ? 'is-active' : ''}`}>
            {i < step ? <CheckCircle2 className="size-3.5 text-good" /> : i === step ? <Loader2 className="size-3.5 animate-spin text-brand" />
              : <span className="inline-block size-3.5 rounded-full border border-line" />}
            {s}
          </li>
        ))}
      </ol>
    </div>
  )
}
