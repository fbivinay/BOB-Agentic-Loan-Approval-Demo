import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { CheckCircle2, FileText, Loader2 } from 'lucide-react'
import { openSigned } from '@/pages/application/DocumentsTab'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { FactBoxes } from '@/components/FactBoxes'
import { Field, selectClass } from '@/components/Field'
import { Pill, StatusPill } from '@/components/StatusPill'
import { api } from '@/lib/api'
import { useAction } from '@/lib/useApi'
import { takeServerValues } from '@/lib/serverValues'
import { can, useSession } from '@/lib/session'
import { CREDIT_HISTORY, EMPLOYMENT } from '@/lib/documents'
import { dateIN, dateTimeIN, inr, months } from '@/lib/format'
import { statusLabel } from '@/lib/status'
import type { TabProps } from '@/pages/ApplicationDetail'

const CONTACT = ['email', 'address_line', 'city', 'state', 'pincode'] as const
const IDENTITY = ['gender', 'pan', 'residency_status'] as const
const LABEL: Record<string, string> = { email: 'Email', address_line: 'Address', city: 'City', state: 'State', pincode: 'PIN code', pan: 'PAN',
  gender: 'Gender', residency_status: 'Residency' }

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <><dt className="text-muted-foreground">{k}</dt><dd>{v ?? '—'}</dd></>
}

/** The loan going ahead: what kind it is, what it costs, and what reaches the customer once the charges are taken out. */
function LoanDetails({ loan }: { loan: NonNullable<TabProps['app']['loan']> }) {
  const boxes: [string, string][] = [
    ['Loan type', 'Personal loan'], ['Rate type', 'Fixed rate'], ['Interest method', 'Reducing balance'], ['Interest rate', `${loan.rate_percent}% a year`],
    ['Loan amount', inr(loan.amount)], ['EMI', `${inr(loan.emi)} a month`], ['Duration', months(loan.tenure_months)], ['Total to repay', inr(loan.total_payable)],
  ]
  const lines: [string, string][] = [
    ['Loan amount', inr(loan.amount)], ['Bank processing fee', `− ${inr(loan.processing_fee)}`], ['GST on the fee', `− ${inr(loan.gst_on_fee)}`],
    ...(Number(loan.stamp_duty) ? [['Stamp duty', `− ${inr(loan.stamp_duty)}`] as [string, string]] : []),
  ]
  return (
    <section className="card space-y-4">
      <h2 className="section-head">Loan details</h2>
      <FactBoxes boxes={boxes} />
      <div className="space-y-2">
        <h3 className="text-sm font-semibold">{loan.approved ? 'Charges' : 'Charges (estimate)'}</h3>
        <table className="w-full max-w-xl text-sm tabular-nums">
          <tbody>
            {lines.map(([k, v]) => <tr key={k} className="border-b border-line"><td className="py-1.5 text-muted-foreground">{k}</td><td className="py-1.5 text-right">{v}</td></tr>)}
            <tr className="font-semibold"><td className="py-2">Customer receives</td><td className="py-2 text-right text-good">{inr(loan.net_disbursed)}</td></tr>
          </tbody>
        </table>
        <p className="text-xs text-muted-foreground">Total charges {inr(loan.upfront_charges)}, taken from the loan when it is paid out. The loan and the EMI stay on the full {inr(loan.amount)}.</p>
      </div>
    </section>
  )
}

export function SummaryTab({ app, reload }: TabProps) {
  const { me } = useSession()
  const run = useAction()
  const a = app.applicant
  const open = app.status === 'INTAKE' && !app.intake.completed && can(me, 'application.intake')
  const ntb = a.bank_relationship === 'NTB'
  const initial = Object.fromEntries([...CONTACT, ...IDENTITY].map((k) => [k, (a[k] as string | null) ?? '']))
  const [form, setForm] = useState<Record<string, string>>(initial)
  // Just after conversion the server fills the email and address in from the records and the ID proof: they arrive in the
  // fields the officer has not touched, marked as filled for them (lib/serverValues.ts)
  const server = useRef(initial)
  const [filled, setFilled] = useState<string[]>([])
  useEffect(() => {
    const was = server.current
    if (was === initial) return
    server.current = initial
    const next = takeServerValues(form, was, initial)
    setForm(next.form)
    setFilled((f) => [...f, ...next.filled])
  }, [JSON.stringify(initial)])
  // anything still missing is filled in from the bank's and PAN records as the intake opens
  const incomplete = open && app.intake.missing_details.length > 0
  useEffect(() => {
    if (incomplete) void api<{ filled: string[] }>(`/applications/${app.id}/intake/autofill`, { method: 'POST' }).then((r) => { if (r.filled.length) reload() }).catch(() => {})
  }, [app.id, incomplete])
  const [saving, setSaving] = useState(false)

  async function save() {
    const changes = Object.fromEntries(Object.entries(form).filter(([k, v]) => v.trim() && v.trim() !== (initial[k] ?? '') && (ntb || !(IDENTITY as readonly string[]).includes(k)))
      .map(([k, v]) => [k, k === 'pan' ? v.trim().toUpperCase() : v.trim()]))
    if (!Object.keys(changes).length) return
    setSaving(true)
    await run(() => api(`/applications/${app.id}/applicant`, { method: 'PATCH', body: changes }), { ok: 'Applicant details saved', onDone: reload })
    setSaving(false)
  }

  return (
    <div className="space-y-5">
      {open && (
        <section className="card space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="section-head">Intake</h2>
            {app.intake.missing_details.length
              ? <Pill tone="watch">Still needed: {app.intake.missing_details.map((k) => LABEL[k] ?? k).join(', ')}</Pill>
              : <Pill tone="good">All details on file</Pill>}
          </div>
          <div className="grid grid-cols-3 gap-4">
            {CONTACT.map((k) => (
              <Field key={k} label={LABEL[k]} htmlFor={k} fill={filled.includes(k) ? 'filled' : undefined} order={CONTACT.indexOf(k)}>
                <Input id={k} value={form[k]} onChange={(e) => { setForm({ ...form, [k]: e.target.value }); setFilled((f) => f.filter((x) => x !== k)) }} />
              </Field>
            ))}
            {ntb && (
              <>
                <Field label="PAN" htmlFor="pan">
                  <Input id="pan" value={form.pan} onChange={(e) => setForm({ ...form, pan: e.target.value.toUpperCase() })} />
                </Field>
                <Field label="Gender" htmlFor="gender">
                  <select id="gender" className={selectClass} value={form.gender} onChange={(e) => setForm({ ...form, gender: e.target.value })}>
                    <option value="">Not stated</option><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option>
                  </select>
                </Field>
                <Field label="Residency" htmlFor="residency_status">
                  <select id="residency_status" className={selectClass} value={form.residency_status} onChange={(e) => setForm({ ...form, residency_status: e.target.value })}>
                    <option value="RESIDENT">Resident</option><option value="NRI">Non-resident (NRI)</option>
                  </select>
                </Field>
              </>
            )}
          </div>
          {!ntb && (
            <label className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-0.5 accent-brand" checked={app.income_credited_here}
                onChange={(e) => run(() => api(`/applications/${app.id}/income-account`, { method: 'PATCH', body: { income_credited_here: e.target.checked } }),
                  { ok: 'Saved', onDone: reload })} />
              <span>
                Salary is credited to this Bank of Baroda account
                <span className="block text-xs text-muted-foreground">Then the bank's own record of the salary is used too.</span>
              </span>
            </label>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={save} disabled={saving}>{saving && <Loader2 className="animate-spin" />} Save details</Button>
            <Button disabled={app.intake.missing_details.length > 0}
              onClick={() => run(() => api(`/applications/${app.id}/intake/complete`, { body: { expected_version: app.version } }),
                { ok: 'Intake complete: the document checklist is fixed', onDone: reload })}>
              <CheckCircle2 /> Complete intake
            </Button>
          </div>
        </section>
      )}

      {app.loan && <LoanDetails loan={app.loan} />}

      <div className="grid grid-cols-2 gap-4">
        <section className="card space-y-3">
          <h2 className="section-head">Applicant</h2>
          <dl className="grid grid-cols-[10rem_1fr] gap-y-1.5 text-sm">
            <Row k="Relationship" v={statusLabel(a.bank_relationship)} />
            <Row k="Date of birth" v={dateIN(a.date_of_birth)} />
            <Row k="Mobile" v={a.mobile} />
            <Row k="Email" v={a.email} />
            <Row k="PAN" v={a.pan && <span className="font-mono">{a.pan}</span>} />
            <Row k="Employment" v={EMPLOYMENT[a.employment_type] ?? a.employment_type} />
            <Row k="Address" v={[a.address_line, a.city, a.state, a.pincode].filter(Boolean).join(', ') || null} />
            <Row k="Residency" v={a.residency_status === 'NRI' ? 'Non-resident (NRI)' : 'Resident'} />
          </dl>
        </section>
        <section className="card space-y-3">
          <h2 className="section-head">Declared at the enquiry</h2>
          <dl className="grid grid-cols-[10rem_1fr] gap-y-1.5 text-sm">
            {app.declared.monthly_net && <Row k="Monthly net income" v={inr(app.declared.monthly_net)} />}
            <Row k="EMIs to other lenders" v={inr(app.declared.other_lender_emi)} />
            <Row k="Credit history" v={app.declared.credit_history ? CREDIT_HISTORY[app.declared.credit_history] : null} />
            {!ntb && <Row k="Salary credited here" v={app.income_credited_here ? 'Yes, to this Bank of Baroda account' : 'No'} />}
            <Row k="Intake completed" v={app.intake.completed ? dateTimeIN(app.intake.completed_at) : 'Not yet'} />
          </dl>
        </section>
      </div>

      <section className="card space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="section-head">KYC on file</h2>
            {app.kyc && <StatusPill status={app.kyc.kyc_status} />}
            {app.kyc?.reused && <Pill tone="good">Reused: not asked for again</Pill>}
          </div>
          {app.kyc && <Link to={`/kyc/${app.kyc.profile_id}`} className="text-sm text-brand hover:underline">Open the KYC record</Link>}
        </div>
        {!app.kyc ? (
          <p className="text-sm text-muted-foreground">
            {ntb ? 'New to the bank: KYC is completed in this application. Attesting the verified PAN and address proof creates the KYC record.'
              : 'No KYC record on file for this customer.'}
          </p>
        ) : (
          <>
            <p className="text-xs text-muted-foreground">
              {app.kyc.verified_on && `Verified ${dateIN(app.kyc.verified_on)} · `}{app.kyc.reused ? 'Reused' : 'Not current: PAN and address proof needed'}
            </p>
            <ul className="flex flex-wrap gap-2">
              {app.kyc.documents.map((d) => (
                <li key={d.id}>
                  <Button variant="outline" size="sm" onClick={() => openSigned(`/kyc/${app.kyc!.profile_id}/documents/${d.id}/url`)}>
                    <FileText /> {statusLabel(d.doc_type)}
                  </Button>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </div>
  )
}
