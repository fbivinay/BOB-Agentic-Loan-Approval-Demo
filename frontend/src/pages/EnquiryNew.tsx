import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileText, Gauge, Loader2, Search, Sparkles, UserPlus, X } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Field, selectClass } from '@/components/Field'
import { PageHead } from '@/components/PageHead'
import { Banner } from '@/components/Labels'
import { Pill, StatusPill } from '@/components/StatusPill'
import { Need } from '@/components/ProtectedRoute'
import { api, ApiError } from '@/lib/api'
import { checkApplicant, checkLoan, type ApplicantInput } from '@/lib/enquiryForm'
import { EMPLOYMENT } from '@/lib/documents'
import type { CustomerHit, Enquiry, Indicative } from '@/lib/types'
import { CreditScore, CreditScoreSkeleton } from '@/pages/enquiry/CreditScore'
import { AiReviewing, GROUP_TITLE, INCOME_TYPES, IncomePicker, groupOf, incomeHelp, missingId, missingIncome, type DocGroup, type IncomeType } from '@/pages/enquiry/IncomeProof'
import { checkUpload } from '@/lib/upload'
import { keptForm } from '@/lib/cache'
import { emptyLoan, LoanFields, type Loan } from '@/pages/enquiry/LoanFields'

const todayIST = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date())
const blankPerson: ApplicantInput & { gender: string; residency_status: string } = {
  full_name: '', date_of_birth: '', mobile: '', email: '', pan: '', employment_type: 'SALARIED_PRIVATE', gender: '', residency_status: 'RESIDENT',
}

type CreditCheck = { credit: NonNullable<Indicative['credit']>; rate_table: NonNullable<Indicative['rate_table']>; foir_limit_percent: number }
const PAN = /^(SYNP\d{7}[A-Z]|[A-Z]{5}\d{4}[A-Z])$/
// what the PAN records can fill, in the form's reading order (the order they fill in)
const FILLS = ['full_name', 'date_of_birth', 'gender', 'mobile', 'email', 'residency_status', 'employment_type'] as const

// The form as it was left: kept while moving around the app, so going to another page and coming back loses nothing.
// Cleared once the draft is saved or the form is cancelled. ponytail: in memory only, a browser reload starts afresh (files cannot be stored).
const kept = keptForm  // cleared on sign-out or a change of user, with the API cache
function useKept<T>(key: string, initial: T) {
  const [v, setV] = useState<T>(() => (kept.has(key) ? (kept.get(key) as T) : initial))
  useEffect(() => { kept.set(key, v) }, [key, v])
  return [v, setV] as const
}

export function EnquiryNew() {
  return (
    <Need any={['enquiry.manage']}>
      <NewEnquiry />
    </Need>
  )
}

function NewEnquiry() {
  const navigate = useNavigate()
  const [mode, setMode] = useKept<'existing' | 'new'>('mode', 'existing')
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<CustomerHit[] | null>(null)
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState<string | null>(null)
  const [customer, setCustomer] = useKept<CustomerHit | null>('customer', null)
  const [person, setPerson] = useKept('person', blankPerson)
  const [loan, setLoan] = useKept<Loan>('loan', emptyLoan)
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [check, setCheck] = useKept<CreditCheck | null>('check', null)
  // a new applicant's PAN fills the rest of the form from the PAN records: the fields shimmer while it is looked up, then fill in
  // turn, each marked as filled until it is changed by hand
  const [panNote, setPanNote] = useKept<{ tone: 'good' | 'watch'; text: string; customerId?: string } | null>('panNote', null)
  const [lookingUp, setLookingUp] = useState(false)
  const [filled, setFilled] = useKept<string[]>('filled', [])
  useEffect(() => {
    const looked = `${mode}|${person.pan}`
    if (kept.get('looked') === looked) return  // already looked up before leaving the page: keep what was filled
    setPanNote(null)
    setFilled([])
    if (mode !== 'new' || !PAN.test(person.pan)) return
    const ctl = new AbortController()
    setLookingUp(true)
    api<Record<string, string | null> & { existing_customer_id?: string }>(`/customers/pan?pan=${person.pan}`, { signal: ctl.signal, quiet: true })
      .then((r) => {
        kept.set('looked', looked)
        if (r.existing_customer_id) return setPanNote({ tone: 'watch', text: `This PAN belongs to an existing customer, ${r.existing_customer_id}.`, customerId: r.existing_customer_id })
        setPerson((p) => ({ ...p, full_name: r.full_name ?? p.full_name, date_of_birth: r.date_of_birth ?? p.date_of_birth, gender: r.gender ?? p.gender,
          mobile: r.mobile ?? p.mobile, email: r.email ?? p.email, residency_status: r.residency_status ?? p.residency_status,
          employment_type: r.employment_type ?? p.employment_type }))
        setFilled(FILLS.filter((k) => r[k]))
        setPanNote({ tone: 'good', text: 'Details filled from the PAN records. Confirm them with the customer.' })
      })
      .catch((e) => { if (!ctl.signal.aborted) setPanNote({ tone: 'watch', text: e instanceof ApiError ? e.message : 'The PAN could not be looked up.' }) })
      .finally(() => { if (!ctl.signal.aborted) setLookingUp(false) })
    return () => { ctl.abort(); setLookingUp(false) }
  }, [mode, person.pan])
  const fx = (k: (typeof FILLS)[number]) => ({ fill: lookingUp ? 'loading' as const : filled.includes(k) ? 'filled' as const : undefined, order: FILLS.indexOf(k) })
  async function pickExisting(id: string) {
    const hit = (await api<{ results: CustomerHit[] }>(`/customers/suggest?q=${encodeURIComponent(id)}`)).results.find((h) => h.customer_id === id)
    setMode('existing')
    if (hit) setCustomer(hit)
  }
  // income proof chosen in section 4: uploaded and read by the AI right after the draft is saved
  const [proofs, setProofs] = useKept<{ type: IncomeType; file: File }[]>('proofs', [])
  const [progress, setProgress] = useState<{ text: string; token: string; file: string } | null>(null)
  const employment = mode === 'existing' ? customer?.employment_type ?? '' : person.employment_type
  // the files chosen in one section (ID proof, or income proof), each removable before saving
  const staged = (group: DocGroup) => proofs.some((p) => groupOf(p.type) === group) && (
    <ul className="divide-y divide-line rounded-lg border border-border">
      {proofs.map((p, i) => groupOf(p.type) === group && (
        <li key={`${p.file.name}-${i}`} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
          <span className="flex items-center gap-2"><FileText className="size-4 text-brand" />
            {INCOME_TYPES.find((t) => t.code === p.type)!.label} <span className="text-muted-foreground">· {p.file.name}</span></span>
          <Button variant="ghost" size="icon-sm" aria-label="Remove" disabled={busy} onClick={() => setProofs(proofs.filter((_, j) => j !== i))}><X /></Button>
        </li>
      ))}
    </ul>
  )
  const counts = proofs.reduce<Record<string, number>>((c, p) => ({ ...c, [p.type]: (c[p.type] ?? 0) + 1 }), {})
  const pick = (type: IncomeType, files: File[]) => {
    const bad = files.filter((f) => checkUpload(f))
    setProblem(bad.length ? bad.map((f) => `${f.name}: ${checkUpload(f)}`).join('. ') : null)
    setProofs((p) => [...p, ...files.filter((f) => !bad.includes(f)).map((file) => ({ type, file }))])
  }
  const [checking, setChecking] = useState(false)
  const [checkError, setCheckError] = useState<string | null>(null)
  // another person (or another PAN or date of birth) needs its own check
  const who = `${mode}|${customer?.customer_id}|${person.pan}|${person.date_of_birth}`
  useEffect(() => {
    if (kept.has('who') && kept.get('who') !== who) { setCheck(null); setCheckError(null) }
    kept.set('who', who)
  }, [who, setCheck])

  async function checkCibil() {
    let body: Record<string, string>
    if (mode === 'existing') {
      if (!customer) return setCheckError('Find and pick the customer first (section 1).')
      body = { customer_id: customer.customer_id }
    } else {
      if (!PAN.test(person.pan)) return setCheckError('Enter the PAN first (section 1).')
      if (!person.date_of_birth || person.date_of_birth >= todayIST()) return setCheckError('Enter the date of birth first (section 1).')
      body = { pan: person.pan, date_of_birth: person.date_of_birth }
    }
    setChecking(true)
    setCheckError(null)
    try {
      setCheck(await api<CreditCheck>('/enquiries/credit-check', { body }))
    } catch (err) {
      setCheckError(err instanceof ApiError ? err.message : 'The CIBIL score could not be checked.')
    } finally {
      setChecking(false)
    }
  }

  // the server's customer list, loaded now if it is not already, so the first suggestion does not wait for it
  useEffect(() => { void api('/customers/suggest?q=00', { quiet: true }).catch(() => {}) }, [])

  // Suggestions while typing, by customer ID only: from two characters on, every ID that begins with them (28 gives 0028, 0280 to 0289)
  useEffect(() => {
    const term = q.trim()
    if (term.length < 2) { setHits(null); setSearchError(null); return }
    const ctl = new AbortController()
    const id = window.setTimeout(async () => {
      setSearching(true)
      try {
        setHits((await api<{ results: CustomerHit[] }>(`/customers/suggest?q=${encodeURIComponent(term)}`, { signal: ctl.signal, quiet: true })).results)
        setSearchError(null)
      } catch (err) {
        if (ctl.signal.aborted) return
        setHits(null)
        setSearchError(err instanceof ApiError ? err.message : 'Search failed.')
      } finally {
        if (!ctl.signal.aborted) setSearching(false)
      }
    }, 150)
    return () => { window.clearTimeout(id); ctl.abort() }
  }, [q])

  async function submit() {
    const needIncome = missingIncome(employment, proofs.map((x) => x.type))
    const p = (mode === 'new' && checkApplicant(person, todayIST())) || (mode === 'existing' && !customer && 'Find and pick the customer first.') || checkLoan(loan)
      || (!check && 'Check the CIBIL score first (section 3).')
      || (needIncome.length > 0 && `Add the ${needIncome.join(' and ').toLowerCase()} (section 4).`)
      || (missingId(proofs.map((x) => x.type)).includes('PAN card') && 'Add the PAN card (section 5).')
      || (missingId(proofs.map((x) => x.type)).length > 0 && 'Add the ID proof: Aadhaar, driving licence or passport (section 6).') || null
    setProblem(p)
    if (p) return
    const body: Record<string, unknown> = { requested_amount: loan.amount, requested_tenure_months: Number(loan.tenure), documents_available: loan.docs }
    if (mode === 'existing') {
      body.customer_id = customer!.customer_id
    } else {
      body.applicant = {
        full_name: person.full_name.trim(), date_of_birth: person.date_of_birth, mobile: person.mobile, email: person.email || null, pan: person.pan,
        gender: person.gender || null, residency_status: person.residency_status, employment_type: person.employment_type,
      }
    }
    setBusy(true)
    try {
      const e = await api<Enquiry>('/enquiries', { body })
      toast.success(`Enquiry ${e.reference} saved as a draft`)
      for (const [n, p] of proofs.entries()) {  // one at a time: each is read by the AI before the next
        const token = crypto.randomUUID()
        setProgress({ text: `Reading document ${n + 1} of ${proofs.length} with AI…`, token, file: p.file.name })
        try {
          await api(`/enquiries/${e.id}/documents?doc_type=${p.type}&file_name=${encodeURIComponent(p.file.name)}&progress=${token}`, { method: 'PUT', file: p.file })
        } catch (err) {
          toast.error(`${p.file.name}: ${err instanceof ApiError ? err.message : 'upload failed'}`)
        }
      }
      setProgress(null)
      kept.clear()
      navigate(`/enquiries/${e.id}`)
    } catch (err) {
      setProblem(err instanceof ApiError ? err.message : 'Saving failed.')
      setBusy(false)
    }
  }

  const setP = (k: keyof typeof person) => (e: { target: { value: string } }) => {
    setPerson({ ...person, [k]: e.target.value })
    setFilled((f) => f.filter((x) => x !== k))
  }

  return (
    <div className="space-y-6">
      <PageHead eyebrow="Enquiries" title="New enquiry" />

      <section className="card space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="section-head">1. Who is asking</h2>
          {mode === 'existing'
            ? <Button variant="outline" size="sm" onClick={() => { setMode('new'); setCustomer(null) }}><UserPlus /> Not a customer? Register a new applicant</Button>
            : <Button variant="outline" size="sm" onClick={() => setMode('existing')}><Search /> Search existing customers instead</Button>}
        </div>

        {mode === 'existing' ? (
          customer ? (
            <div className="flex items-center justify-between rounded-lg border border-border bg-surface px-4 py-3">
              <div>
                <p className="font-medium">{customer.full_name} <span className="font-mono text-xs text-muted-foreground">{customer.customer_id}</span></p>
              </div>
              <div className="flex items-center gap-2">
                <StatusPill status={customer.kyc_status} />
                <Button variant="ghost" size="icon-sm" onClick={() => setCustomer(null)} aria-label="Choose another customer"><X /></Button>
              </div>
            </div>
          ) : (
            <>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
                <Input value={q} onChange={(e) => setQ(e.target.value)} className="pl-9" placeholder="Customer ID, e.g. 284 or BOB-C0284" autoFocus
                  onKeyDown={(e) => { if (e.key === 'Enter' && hits?.length) { e.preventDefault(); setCustomer(hits[0]) } }} />
                {searching && <Loader2 className="absolute right-3 top-1/2 size-4 -translate-y-1/2 animate-spin text-muted-foreground" />}
              </div>
              {searchError && <Banner tone="problem">{searchError}</Banner>}
              {hits && hits.length === 0 && !searching && <p className="text-sm text-muted-foreground">No customer ID starts with that. Not a customer? Register them as a new applicant.</p>}
              {hits && hits.length > 0 && (
                <ul className="max-h-80 divide-y divide-line overflow-auto rounded-lg border border-border bg-surface">
                  {hits.map((h) => (
                    <li key={h.customer_id}>
                      <button type="button" onClick={() => setCustomer(h)} className="flex w-full items-center gap-2 px-4 py-2 text-left text-sm hover:bg-brand-tint">
                        <span className="font-mono">{h.customer_id}</span>
                        <span className="text-muted-foreground">-</span>
                        <span className="font-medium">{h.full_name}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )
        ) : (
          <div className="grid grid-cols-3 gap-4">
            <Field label="PAN" htmlFor="pan">
              <Input id="pan" value={person.pan} onChange={(e) => setPerson({ ...person, pan: e.target.value.toUpperCase() })} placeholder="SYNP1234567A" />
              {lookingUp && <Loader2 className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 animate-spin text-muted-foreground" aria-hidden="true" />}
            </Field>
            <Field label="Full name" htmlFor="full_name" {...fx('full_name')}><Input id="full_name" value={person.full_name} onChange={setP('full_name')} /></Field>
            <Field label="Date of birth" htmlFor="dob" {...fx('date_of_birth')}><Input id="dob" type="date" max={todayIST()} value={person.date_of_birth} onChange={setP('date_of_birth')} /></Field>
            <Field label="Gender (optional)" htmlFor="gender" {...fx('gender')}>
              <select id="gender" className={selectClass} value={person.gender} onChange={setP('gender')}>
                <option value="">Not stated</option><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option>
              </select>
            </Field>
            <Field label="Mobile" htmlFor="mobile" {...fx('mobile')}><Input id="mobile" inputMode="numeric" maxLength={10} value={person.mobile} onChange={setP('mobile')} placeholder="98765 01234" /></Field>
            <Field label="Email (optional)" htmlFor="email" {...fx('email')}><Input id="email" type="email" value={person.email} onChange={setP('email')} /></Field>
            <Field label="Residency" htmlFor="residency" {...fx('residency_status')}>
              <select id="residency" className={selectClass} value={person.residency_status} onChange={setP('residency_status')}>
                <option value="RESIDENT">Resident</option><option value="NRI">Non-resident (NRI)</option>
              </select>
            </Field>
            <Field label="Employment" htmlFor="employment" {...fx('employment_type')}>
              <select id="employment" className={selectClass} value={person.employment_type} onChange={setP('employment_type')}>
                {Object.entries(EMPLOYMENT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </Field>
            <div className="col-span-3 flex flex-wrap items-center gap-2">
              <Pill>New to bank</Pill>
              {panNote && (
                <span className={panNote.tone === 'good' ? 'fill-note inline-flex items-center gap-1.5 text-sm text-good' : 'text-sm text-watch'}>
                  {panNote.tone === 'good' && <Sparkles className="size-3.5 text-brand" aria-hidden="true" />}{panNote.text}
                </span>
              )}
              {panNote?.customerId && <Button size="sm" variant="outline" onClick={() => void pickExisting(panNote.customerId!)}>Use {panNote.customerId}</Button>}
            </div>
          </div>
        )}
      </section>

      <section className="card space-y-4">
        <h2 className="section-head">2. What they are asking for</h2>
        <LoanFields value={loan} onChange={setLoan} disabled={busy} />
      </section>

      <section className="card space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="section-head">3. CIBIL score check</h2>
          {!check && (
            <Button onClick={checkCibil} disabled={checking || busy}>{checking ? <Loader2 className="animate-spin" /> : <Gauge />} Check CIBIL score</Button>
          )}
        </div>
        {checkError && <Banner tone="problem">{checkError}</Banner>}
        {check ? (
          <CreditScore bare credit={check.credit} rateTable={check.rate_table} emis={check.credit.emi_total} onRefresh={checkCibil} refreshing={checking} />
        ) : checking ? <CreditScoreSkeleton /> : !checkError && (
          <p className="text-sm text-muted-foreground">
            {mode === 'existing' ? 'Pick the customer, then check their CIBIL score.' : 'Enter the PAN and date of birth, then check the CIBIL score.'}
          </p>
        )}
      </section>

      <section className="card space-y-4">
        <h2 className="section-head">4. Income proof</h2>
        <p className="text-sm text-muted-foreground">{incomeHelp(employment)} The AI reads each one when you save.</p>
        {staged('income')}
        <IncomePicker key={employment} employment={employment} onPick={pick} busy={busy} counts={counts} />
      </section>

      <section className="card space-y-4">
        <h2 className="section-head">5. {GROUP_TITLE.pan}</h2>
        <p className="text-sm text-muted-foreground">Required. The AI checks the name, date of birth and PAN on it against the customer's details.</p>
        {staged('pan')}
        <IncomePicker group="pan" onPick={pick} busy={busy} counts={counts} />
      </section>

      <section className="card space-y-4">
        <h2 className="section-head">6. {GROUP_TITLE.id}</h2>
        <p className="text-sm text-muted-foreground">Required: one of masked Aadhaar, driving licence or passport. The AI checks the name and date of birth on it against the customer's details.</p>
        {staged('id')}
        <IncomePicker group="id" onPick={pick} busy={busy} counts={counts} />
      </section>
      {progress && <AiReviewing key={progress.token} token={progress.token} label={progress.file} />}

      {problem && <Banner tone="problem">{problem}</Banner>}
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={() => { kept.clear(); navigate('/enquiries') }} disabled={busy}>Cancel</Button>
        <Button onClick={submit} disabled={busy}>{busy && <Loader2 className="animate-spin" />} {progress?.text ?? 'Save draft and check'}</Button>
      </div>
    </div>
  )
}
