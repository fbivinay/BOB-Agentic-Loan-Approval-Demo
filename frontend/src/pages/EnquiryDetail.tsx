import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowRight, BadgeCheck, Calculator, CheckCircle2, FileCheck2, Trash2, XCircle } from 'lucide-react'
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
import { checkUpload } from '@/lib/upload'
import { EMPLOYMENT } from '@/lib/documents'
import { dateTimeIN, inr, months } from '@/lib/format'
import type { Enquiry } from '@/lib/types'
import { Indicative } from '@/pages/enquiry/Indicative'
import { DocumentFields, LoanFields, type Loan } from '@/pages/enquiry/LoanFields'
import { AiReviewing, DocumentsSummary, GROUP_TITLE, IncomeCheckResult, IncomePicker, ReadingRow, groupOf, incomeHelp, type DocGroup, type IncomeType } from '@/pages/enquiry/IncomeProof'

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
  const [uploading, setUploading] = useState<DocGroup | null>(null)
  const [uploadingFile, setUploadingFile] = useState('')  // "2 of 3" when several files were chosen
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

  // display only: the stored text is what a pass is matched on, so it stays as it was
  const say = (text: string) => text.replace("the bank statement's credits", "the bank statement's monthly average is")
  // every problem the documents show is checked and passed by a person before the enquiry becomes an application
  const unchecked = !!e.problem_items?.length
  const cannotConvert = e.missing_id?.length ? `Upload first: ${e.missing_id.join(' and ')}` : unchecked ? 'Check the problems in red first: Verify and pass' : undefined
  const canPass = e.status === 'DRAFT' && can(me, 'document.verify')
  // one upload section (income proof, PAN card or ID proof): its documents, the problems they show (each can be checked and passed), an upload
  const docSection = (group: DocGroup) => {
    const docs = e.income_documents.filter((d) => groupOf(d.doc_type) === group)
    const problems = (e.problem_items ?? []).filter((p) => p.section === group)
    const passed = (e.passed_items ?? []).filter((p) => p.section === group)
    const missing = (e.missing_id ?? []).filter((m) => (m === 'PAN card' ? 'pan' : m.startsWith('Aadhaar') ? 'id' : 'income') === group)
    return (
      <section className="card space-y-3">
        <h2 className="section-head">{GROUP_TITLE[group]}</h2>
        {group === 'income' && editable && <p className="text-sm text-muted-foreground">{incomeHelp(e.applicant.employment_type)}</p>}
        {problems.length > 0 && (
          <Banner tone="problem">
            <span className="font-medium">{problems.length === 1 ? 'A problem' : `${problems.length} problems`} found. Check against the original and pass it, or remove it and upload a correct copy:</span>
            <ul className="mt-2 space-y-2">
              {problems.map((p) => (
                <li key={`${p.doc_id}-${p.text}`} className="flex flex-wrap items-center justify-between gap-2">
                  <span>{p.doc_id ? `${p.kind}: ` : ''}{say(p.text)}</span>
                  {canPass && (
                    <ReasonDialog trigger={<Button size="sm"><BadgeCheck /> Verify and pass</Button>} title="Verify and pass"
                      description={`${p.doc_id ? `${p.kind}: ` : ''}${say(p.text)}. Passing it records your name and note; the application takes your decision with it.`}
                      label="What did you check?" min={10} max={1000} initial="Checked against the original document; the difference is acceptable."
                      confirmLabel="Verify and pass"
                      onConfirm={(note) => run(() => api(`/enquiries/${e.id}/problems/pass`, { body: { doc_id: p.doc_id, text: p.doc_id ? null : p.text, note } }),
                        { ok: 'Checked and passed', onDone: reload })} />
                  )}
                </li>
              ))}
            </ul>
          </Banner>
        )}
        {passed.length > 0 && (
          <ul className="space-y-1 text-xs text-muted-foreground">
            {passed.map((p) => (
              <li key={`${p.doc_id}-${p.text}`}>
                <CheckCircle2 className="mr-1 inline size-3.5 text-good" />{p.doc_id ? `${p.kind}: ` : ''}{say(p.text)}. Passed by {p.accepted?.by_name}: “{p.accepted?.note}”
              </li>
            ))}
          </ul>
        )}
        {editable && problems.length > 0 && <Banner tone="watch">Verify and pass, or remove the wrong document, before converting.</Banner>}
        {missing.length > 0 && <Banner tone="watch">Still required before converting: {missing.join(' and ')}.</Banner>}
        {group === 'income' && e.indicative.income_check && <IncomeCheckResult check={e.indicative.income_check} customerId={e.applicant.customer_id} />}
        {docs.length > 0
          ? <ul className="divide-y divide-line">{docs.map((d) => (
              <ReadingRow key={d.id} name={d.original_name} reading={d.reading} action={editable && (
                <ConfirmDialog trigger={<Button size="sm" variant="outline" disabled={!!uploading} aria-label={`Remove ${d.original_name}`}><Trash2 /> Remove</Button>} title="Remove this document" destructive
                  body={<p>{d.original_name} is taken off this enquiry, so you can upload a correct copy. Who removed it stays on record.</p>} confirmLabel="Remove"
                  onConfirm={() => run(() => api(`/enquiries/${e.id}/documents/${d.id}/remove`, { method: 'POST' }), { ok: 'Document removed', onDone: reload })} />
              )} />
            ))}</ul>
          : <p className="text-sm text-muted-foreground">{{ income: 'No income proof uploaded yet.', pan: 'No PAN card uploaded yet.', id: 'No Aadhaar, driving licence or passport uploaded yet.' }[group]}</p>}
        {uploading === group && <AiReviewing key={uploadingFile} label={{ income: 'the income proof', pan: 'the PAN card', id: 'the ID proof' }[group] + uploadingFile} />}
        {editable && (
          <IncomePicker group={group} employment={e.applicant.employment_type} busy={!!uploading} initial={docs[docs.length - 1]?.doc_type} onPick={async (type: IncomeType, files: File[]) => {
            setUploading(group)
            for (const [i, file] of files.entries()) {  // one after another: each upload updates the same enquiry
              setUploadingFile(files.length > 1 ? `, file ${i + 1} of ${files.length}` : '')
              const bad = checkUpload(file, type)
              if (bad) toast.error(`${file.name}: ${bad}`)
              else await run(() => api(`/enquiries/${e.id}/documents?doc_type=${type}&file_name=${encodeURIComponent(file.name)}`, { method: 'PUT', file }),
                { ok: files.length > 1 ? `${file.name} read` : 'Document read', onDone: reload })
            }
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
              <ConfirmDialog trigger={<Button disabled={!!cannotConvert} title={cannotConvert}><FileCheck2 /> Convert to application</Button>} title="Convert to a formal application"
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
      } : undefined}
        // once the documents' problems are settled: until then the figures rest on the lower income
        onUse={editable && !unchecked ? (o) => run(() => api(`/enquiries/${e.id}`, { method: 'PATCH', body: { expected_version: e.version,
          ...(o.amount !== Number(e.requested_amount) && { requested_amount: String(o.amount) }), ...(o.tenure !== e.requested_tenure_months && { requested_tenure_months: o.tenure }) } }),
        { ok: `Request changed to ${inr(o.amount)} for ${months(o.tenure)}`, onDone: reload }) : undefined} />

      <DocumentsSummary e={e} />

      {converting && <AiReviewing label="the documents as they move into the application" />}
      {docSection('income')}
      {docSection('pan')}
      {docSection('id')}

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
