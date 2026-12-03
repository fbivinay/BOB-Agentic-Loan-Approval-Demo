import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowRight, Calculator, FileCheck2, XCircle } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { PageHead } from '@/components/PageHead'
import { PageSkeleton } from '@/components/AppShell'
import { ConfirmDialog, ReasonDialog } from '@/components/Dialogs'
import { Banner } from '@/components/Labels'
import { Pill, StatusPill } from '@/components/StatusPill'
import { Need } from '@/components/ProtectedRoute'
import { api } from '@/lib/api'
import { useAction, useApi } from '@/lib/useApi'
import { can, useSession } from '@/lib/session'
import { checkLoan } from '@/lib/enquiryForm'
import { EMPLOYMENT } from '@/lib/documents'
import { dateTimeIN } from '@/lib/format'
import type { Enquiry } from '@/lib/types'
import { Indicative } from '@/pages/enquiry/Indicative'
import { DocumentFields, LoanFields, type Loan } from '@/pages/enquiry/LoanFields'
import { AiReviewing, IncomeCheckResult, IncomePicker, ReadingRow, isId, type IncomeType } from '@/pages/enquiry/IncomeProof'

const loanOf = (e: Enquiry): Loan => {
  const i = e.indicative.inputs
  return { amount: String(Number(i.requested_amount)), tenure: String(i.requested_tenure_months), docs: i.documents_available, incomeHere: Boolean(i.income_credited_here),
    declared: i.income_credited_here && i.declared_net_income ? String(Number(i.declared_net_income)) : '' }
}

export function EnquiryDetail() {
  return (
    <Need any={['enquiry.manage', 'enquiry.view']}>
      <Detail />
    </Need>
  )
}

function Detail() {
  const { id } = useParams()
  const { me } = useSession()
  const navigate = useNavigate()
  const run = useAction()
  const { data: e, error, reload } = useApi<Enquiry>(`/enquiries/${id}`)
  const [loan, setLoan] = useState<Loan | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [rechecking, setRechecking] = useState(false)
  const [uploading, setUploading] = useState<'income' | 'id' | null>(null)
  const [converting, setConverting] = useState(false)  // documents move across and the AI verifies them before the application opens
  useEffect(() => { if (e) setLoan(loanOf(e)) }, [e])

  if (error) return <Banner tone="problem">{error.message}</Banner>
  if (!e || !loan) return <PageSkeleton />
  const editable = e.status === 'DRAFT' && can(me, 'enquiry.manage')

  async function recalculate() {
    const p = checkLoan(loan!)
    setProblem(p)
    if (p) return
    const before = loanOf(e!)
    const body: Record<string, unknown> = { expected_version: e!.version }
    if (loan!.amount !== before.amount) body.requested_amount = loan!.amount
    if (loan!.tenure !== before.tenure) body.requested_tenure_months = Number(loan!.tenure)
    if ([...loan!.docs].sort().join() !== [...before.docs].sort().join()) body.documents_available = loan!.docs
    if (loan!.incomeHere !== before.incomeHere) body.income_credited_here = loan!.incomeHere
    if (loan!.incomeHere && loan!.declared !== before.declared && Number(loan!.declared) > 0) body.declared_net_income = loan!.declared
    if (Object.keys(body).length === 1) return setProblem('Nothing has changed.')
    await run(() => api(`/enquiries/${e!.id}`, { method: 'PATCH', body }), { ok: 'Indicative figures updated', onDone: reload })
  }

  async function convert() {
    setConverting(true)
    const r = await run(() => api<{ application_id: string; reference: string; warnings: string[] }>(`/enquiries/${e!.id}/convert`,
      { body: { expected_version: e!.version, confirm: true } }), { onDone: reload })
    setConverting(false)
    if (r) {
      toast.success(`Application ${r.reference} created`)
      r.warnings.forEach((w) => toast.warning(w))
      navigate(`/applications/${r.application_id}`)
    }
    return r
  }

  // income proof (false) or ID proof (true): its documents, the problems they show, and an upload
  const docSection = (id: boolean) => {
    const docs = e.income_documents.filter((d) => isId(d.doc_type) === id)
    const problems = id ? docs.flatMap((d) => (d.reading?.problems ?? []).map((p) => `${d.reading?.kind}: ${p}`))
      : (e.document_problems ?? []).filter((p) => !p.startsWith('PAN card:') && !p.startsWith('Aadhaar (masked):'))
    return (
      <section className="card space-y-3">
        <h2 className="section-head">{id ? 'ID proof' : 'Income proof'}</h2>
        {problems.length > 0 && (
          <Banner tone="problem">
            <span className="font-medium">{problems.length === 1 ? 'A problem' : `${problems.length} problems`} found:</span>
            <ul className="mt-1 list-disc pl-5">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </Banner>
        )}
        {id && !!e.missing_id?.length && <Banner tone="watch">Still required before converting: {e.missing_id.join(' and ')}.</Banner>}
        {!id && e.indicative.income_check && <IncomeCheckResult check={e.indicative.income_check} customerId={e.applicant.customer_id} />}
        {docs.length > 0
          ? <ul className="divide-y divide-line">{docs.map((d) => <ReadingRow key={d.id} name={d.original_name} reading={d.reading} />)}</ul>
          : <p className="text-sm text-muted-foreground">{id ? 'No ID proof uploaded yet.' : 'No income proof uploaded yet.'}</p>}
        {uploading === (id ? 'id' : 'income') && <AiReviewing label={id ? 'the ID proof' : 'the income proof'} />}
        {editable && (
          <IncomePicker id={id} busy={!!uploading} onPick={async (type: IncomeType, file: File) => {
            setUploading(id ? 'id' : 'income')
            await run(() => api(`/enquiries/${e.id}/documents?doc_type=${type}&file_name=${encodeURIComponent(file.name)}`, { method: 'PUT', file }),
              { ok: 'Document read', onDone: reload })
            setUploading(null)
          }} />
        )}
      </section>
    )
  }

  return (
    <div className="space-y-6">
      <PageHead
        eyebrow={`Enquiry · ${e.reference}`}
        title={e.applicant.full_name}
        lede={
          <span className="inline-flex flex-wrap items-center gap-2">
            <StatusPill status={e.status} />
            {e.applicant.customer_id ? <span className="font-mono text-xs">{e.applicant.customer_id}</span> : <Pill>New to bank</Pill>}
            <span>{EMPLOYMENT[e.applicant.employment_type] ?? e.applicant.employment_type}</span>
            <span className="text-xs text-muted-foreground">updated {dateTimeIN(e.updated_at)}</span>
          </span>
        }
        actions={editable && (
          <>
            <ReasonDialog trigger={<Button variant="outline"><XCircle /> Close</Button>} title="Close this enquiry"
              description="The customer has decided not to go ahead for now. The draft stays on record." label="Why is it being closed?" min={5} max={500}
              confirmLabel="Close enquiry"
              onConfirm={(reason) => run(() => api(`/enquiries/${e.id}/close`, { body: { expected_version: e.version, reason } }), { ok: 'Enquiry closed', onDone: reload })} />
            {can(me, 'application.intake') && (
              <ConfirmDialog trigger={<Button disabled={!!e.missing_id?.length} title={e.missing_id?.length ? `Upload the ID proof first: ${e.missing_id.join(' and ')}` : undefined}><FileCheck2 /> Convert to application</Button>} title="Convert to a formal application"
                body={<p>The customer has chosen to apply formally. This creates the application; documents, checks and assessment start from intake.</p>}
                confirmLabel="Create application" onConfirm={convert} />
            )}
          </>
        )}
      />

      {e.status === 'CONVERTED' && e.converted_application_id && (
        <Banner tone="good">
          This enquiry is now a formal application.{' '}
          <Link className="font-medium underline" to={`/applications/${e.converted_application_id}`}>Open the application <ArrowRight className="inline size-3" /></Link>
        </Banner>
      )}
      {e.status === 'CLOSED' && <Banner>Closed: {e.indicative.closed_reason ?? 'no reason recorded'}</Banner>}

      <Indicative est={e.indicative} refreshingCredit={rechecking} onRefreshCredit={editable ? async () => {
        setRechecking(true)
        await run(() => api(`/enquiries/${e.id}/credit-check`, { body: { expected_version: e.version } }), { ok: 'Credit score checked', onDone: reload })
        setRechecking(false)
      } : undefined} />

      {converting && <AiReviewing label="the documents as they move into the application" />}
      {docSection(false)}
      {docSection(true)}

      {editable && (
        <section className="card space-y-4">
          <h2 className="section-head">Change the request</h2>
          <LoanFields value={loan} onChange={setLoan} />
          <DocumentFields value={loan} onChange={setLoan} existingCustomer={e.applicant.relationship === 'ETB'} customerId={e.applicant.customer_id}
            initialCheck={e.indicative.income_check} />
          {problem && <Banner tone="problem">{problem}</Banner>}
          <div className="flex justify-end">
            <Button variant="outline" onClick={recalculate}><Calculator /> Recalculate</Button>
          </div>
        </section>
      )}
    </div>
  )
}
