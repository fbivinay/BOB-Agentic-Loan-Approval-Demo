import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, CheckCircle2, FileDown, FileText, Loader2, Upload } from 'lucide-react'
import { toast } from 'sonner'
import { API_URL } from '@/lib/api'
import { supabase } from '@/lib/supabase'
import { Button } from '@/components/ui/button'
import { selectClass } from '@/components/Field'
import { inr } from '@/lib/format'
import type { IncomeCheck, IncomeReading } from '@/lib/types'
import { Pill } from '@/components/StatusPill'

export const INCOME_TYPES = [
  { code: 'ITR', label: 'Income tax return' },
  { code: 'SALARY_SLIP', label: 'Salary slip' },
  { code: 'BANK_STATEMENT', label: 'Bank statement' },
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
/** What is still missing of the PAN card and ID proof, from the kinds uploaded or chosen (the same rule the server applies before conversion). */
export const missingId = (kinds: string[]) => [...(kinds.includes('PAN_CARD') ? [] : ['PAN card']),
  ...(kinds.some((k) => SECOND_ID.includes(k)) ? [] : ['Aadhaar, driving licence or passport'])]

/** What the AI read from one income document: just the main information. */
export function ReadingRow({ name, reading }: { name: string; reading: IncomeReading | null }) {
  if (!reading || reading.not_read) {
    return (
      <li className="flex items-start gap-2 py-2.5 text-sm">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-watch" />
        <span>{name}<span className="block text-xs text-muted-foreground">Could not be read now{reading?.not_read ? `: ${reading.not_read}` : ''}. It is read again in the application.</span></span>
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
    </li>
  )
}

/** Choose the kind of document within one section (income proof, PAN card or ID proof) and the file. Starts on `initial`: the kind last
 * chosen. The PAN card section has one kind, so it has no choice to make. */
export function IncomePicker({ onPick, busy, group = 'income', initial }: { onPick: (type: IncomeType, file: File) => void; busy?: boolean; group?: DocGroup; initial?: string }) {
  const kinds = INCOME_TYPES.filter((t) => groupOf(t.code) === group)
  const [type, setType] = useState<IncomeType>(kinds.find((k) => k.code === initial)?.code ?? (group === 'income' ? 'SALARY_SLIP' : kinds[0].code))
  const input = useRef<HTMLInputElement>(null)
  return (
    <div className="flex flex-wrap items-center gap-2">
      {kinds.length > 1 && (
        <select className={`${selectClass} w-56`} value={type} onChange={(e) => setType(e.target.value as IncomeType)} disabled={busy} aria-label="Kind of document">
          {kinds.map((t) => <option key={t.code} value={t.code}>{t.label}</option>)}
        </select>
      )}
      <input ref={input} type="file" accept=".pdf,.png,.jpg,.jpeg" className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; if (f) onPick(type, f); e.target.value = '' }} />
      <Button variant="outline" onClick={() => input.current?.click()} disabled={busy}>
        {busy ? <Loader2 className="animate-spin" /> : <Upload />} {group === 'pan' ? 'Upload PAN card' : 'Upload'}
      </Button>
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
