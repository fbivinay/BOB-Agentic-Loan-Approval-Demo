import { useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { FileText, Gauge, Loader2, PencilLine } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Field, selectClass } from '@/components/Field'
import { ReasonDialog } from '@/components/Dialogs'
import { PageHead } from '@/components/PageHead'
import { Banner } from '@/components/Labels'
import { Pill, StatusPill } from '@/components/StatusPill'
import { Timeline } from '@/components/Timeline'
import { Need } from '@/components/ProtectedRoute'
import { api, ApiError } from '@/lib/api'
import { useAction, useApi } from '@/lib/useApi'
import { can, useSession } from '@/lib/session'
import { dateIN, dateTimeIN } from '@/lib/format'
import { statusLabel } from '@/lib/status'
import type { CreditProfile, KycProfile } from '@/lib/types'
import { openSigned } from '@/pages/application/DocumentsTab'
import { PageSkeleton } from '@/components/AppShell'
import { CreditScore } from '@/pages/enquiry/CreditScore'

const SOURCE: Record<string, string> = { ACCOUNT_OPENING: 'Account opening', LOAN_ONBOARDING: 'Loan onboarding', KYC_UPDATE: 'KYC update', LOAN_APPLICATION: 'Loan application' }
const ADDRESS = [['address_line', 'Address'], ['city', 'City'], ['state', 'State'], ['pincode', 'PIN code']] as const

export function KycDetail() {
  return (
    <Need any={['application.view']}>
      <Detail />
    </Need>
  )
}

function Detail() {
  const { id } = useParams()
  const { me } = useSession()
  const run = useAction()
  const { data: k, error, reload } = useApi<KycProfile>(`/kyc/${id}`)
  const [credit, setCredit] = useState<CreditProfile | null>(null)
  const [checking, setChecking] = useState(false)
  if (error) return <Banner tone="problem">{error.message}</Banner>
  if (!k) return <PageSkeleton />
  const cp = credit ?? k.credit_profile
  const current = k.documents.filter((d) => d.status === 'CURRENT')
  const older = k.documents.filter((d) => d.status === 'SUPERSEDED')
  const check = () => { setChecking(true); void run(async () => { const r = await api<CreditProfile>('/credit-profile', { body: { pan: k.pan } }); setCredit(r); return r },
    { ok: 'Credit profile checked' }).finally(() => setChecking(false)) }

  return (
    <div className="space-y-6">
      <PageHead eyebrow={k.customer_id ? `KYC record · ${k.customer_id}` : 'KYC record · new to bank'} title={k.full_name}
        lede={`${SOURCE[k.source] ?? k.source}${k.verified_on ? ` · verified ${dateIN(k.verified_on)}` : ''}`} />
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={k.kyc_status} />
        {k.is_current ? <Pill tone="good">Reused for new loans</Pill> : <Pill tone="watch">Needs updating before a loan</Pill>}
        {can(me, 'application.intake') && <UpdateKyc key={k.version} k={k} onDone={reload} />}
      </div>

      <div className="grid grid-cols-2 gap-4">
        <section className="card space-y-3">
          <h2 className="section-head">Details on record</h2>
          <dl className="grid grid-cols-[9rem_1fr] gap-y-1.5 text-sm">
            <dt className="text-muted-foreground">PAN</dt><dd className="font-mono">{k.pan}</dd>
            <dt className="text-muted-foreground">Date of birth</dt><dd>{dateIN(k.date_of_birth)}</dd>
            <dt className="text-muted-foreground">Gender</dt><dd>{k.gender ? statusLabel(k.gender) : '—'}</dd>
            <dt className="text-muted-foreground">Aadhaar</dt><dd className="font-mono">{k.aadhaar_masked ?? '—'}</dd>
            <dt className="text-muted-foreground">Address</dt><dd>{[k.address_line, k.city, k.state, k.pincode].filter(Boolean).join(', ') || '—'}</dd>
          </dl>
        </section>
        {/* the same CIBIL card and dial as the enquiry and the assessment; the profile is the same all month, so Refresh shows this month's */}
        {cp ? (
          <CreditScore rateTable={undefined} onRefresh={check} refreshing={checking}
            credit={{ score: cp.score ?? -1, source: cp.source, history_status: cp.history_status, checked_for: cp.period_start, checked_on: cp.generated_at }} />
        ) : (
          <section className="card flex flex-col items-start justify-center gap-3">
            <h2 className="section-head">Credit profile</h2>
            <p className="text-sm text-muted-foreground">Not checked this month yet.</p>
            <Button variant="outline" size="sm" onClick={check} disabled={checking}>{checking ? <Loader2 className="animate-spin" /> : <Gauge />} Check CIBIL score</Button>
          </section>
        )}
      </div>

      <section className="card space-y-3">
        <h2 className="section-head">Existing KYC documents</h2>
        <DocList docs={current} profileId={k.id} />
        {older.length > 0 && (
          <>
            <h3 className="pt-2 text-sm font-medium">Earlier versions (kept, never deleted)</h3>
            <DocList docs={older} profileId={k.id} />
          </>
        )}
      </section>

      <section className="card space-y-3">
        <h2 className="section-head">Version history</h2>
        <Timeline items={k.history.map((h) => ({ at: h.at, title: `${SOURCE[h.source] ?? h.source}`,
          note: `${h.reason}${h.by ? ` · by ${h.by}` : ''}` }))} />
      </section>
    </div>
  )
}

function DocList({ docs, profileId }: { docs: KycProfile['documents']; profileId: string }) {
  if (!docs.length) return <p className="text-sm text-muted-foreground">None.</p>
  return (
    <ul className="divide-y divide-line">
      {docs.map((d) => (
        <li key={d.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
          <div className="space-y-0.5">
            <p className="flex items-center gap-2 text-sm font-medium">{statusLabel(d.doc_type)}
              <StatusPill status={d.status} /></p>
            <p className="text-xs text-muted-foreground">{!d.is_sample && `${d.label} · `}{SOURCE[d.source] ?? d.source} · {dateTimeIN(d.created_at)}</p>
          </div>
          <Button variant="outline" size="sm" onClick={() => openSigned(`/kyc/${profileId}/documents/${d.id}/url`)}><FileText /> View or download</Button>
        </li>
      ))}
    </ul>
  )
}

const READABLE = ['AADHAAR_MASKED', 'PAN_CARD']
type CardReading = { fields: Record<string, string>; read_how: string; pan_differs: boolean; dob_differs: boolean; pan_read: string | null }

function UpdateKyc({ k, onDone }: { k: KycProfile; onDone: () => void }) {
  const run = useAction()
  const onRecord: Record<string, string> = { full_name: k.full_name, date_of_birth: k.date_of_birth, gender: k.gender ?? '', address_line: k.address_line ?? '',
    city: k.city ?? '', state: k.state ?? '', pincode: k.pincode ?? '', aadhaar_last4: '' }
  const [f, setF] = useState(onRecord)
  const [docType, setDocType] = useState('AADHAAR_MASKED')
  const [file, setFile] = useState<File | null>(null)
  const [reading, setReading] = useState(false)
  const [wrongCard, setWrongCard] = useState(false)
  const [note, setNote] = useState<{ tone: 'good' | 'problem'; text: string } | null>(null)
  const latest = useRef(0) // only the last file chosen may fill the form
  const filled = useRef<Record<string, string>>({}) // what the last card filled in

  async function choose(type: string, chosen: File | null) {
    const turn = ++latest.current
    setDocType(type); setFile(chosen); setNote(null); setReading(false); setWrongCard(false)
    // another card: what the previous one filled in goes, what the person typed stays
    const before = filled.current
    filled.current = {}
    setF((old) => Object.fromEntries(Object.entries(old).map(([key, v]) => [key, key in before && before[key] === v ? onRecord[key] : v])))
    if (!chosen || !READABLE.includes(type)) return
    setReading(true)
    try {
      const r = await api<CardReading>(`/kyc/${k.id}/read-id?doc_type=${type}`, { method: 'PUT', file: chosen })
      if (turn !== latest.current) return
      if (r.pan_differs) {
        setWrongCard(true)
        setNote({ tone: 'problem', text: `The PAN on this card (${r.pan_read}) is not the PAN on this record (${k.pan}). Check that it is the right customer's card.` })
        return
      }
      filled.current = r.fields
      setF((old) => ({ ...old, ...r.fields }))
      setNote(r.dob_differs ? { tone: 'problem', text: "Filled in from the card, but its date of birth differs from the record. Check that it is this customer's card." }
        : { tone: 'good', text: 'Filled in from the card. Check each detail before saving.' })
    } catch (e) {
      if (turn !== latest.current) return
      setWrongCard(e instanceof ApiError && e.status === 409) // a full Aadhaar number: never saved
      setNote({ tone: 'problem', text: e instanceof Error ? e.message : 'The card could not be read. Fill in the details by hand.' })
    } finally {
      if (turn === latest.current) setReading(false)
    }
  }

  const text = (key: string, label: string) => (
    <Field key={key} label={label} htmlFor={`k-${key}`}><Input id={`k-${key}`} value={f[key]} disabled={reading} onChange={(e) => setF({ ...f, [key]: e.target.value })} /></Field>
  )
  return (
    <ReasonDialog trigger={<Button variant="outline" size="sm"><PencilLine /> Update KYC</Button>} title="Update KYC"
      description="Upload the new Aadhaar or PAN card and the details fill themselves. The previous version and document are kept."
      label="What changed, and what did you check?" min={10} confirmLabel="Save new version"
      onOpen={() => { setF(onRecord); filled.current = {}; void choose(docType, null) }}
      extra={
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <Field label="New document" htmlFor="k-doctype">
              <select id="k-doctype" className={selectClass} value={docType} onChange={(e) => void choose(e.target.value, file)}>
                <option value="AADHAAR_MASKED">Aadhaar (masked)</option><option value="PAN_CARD">PAN card</option><option value="ADDRESS_PROOF">Address proof</option>
                <option value="PASSPORT">Passport</option><option value="VOTER_ID">Voter ID</option>
              </select>
            </Field>
            <Field label="File (PDF, PNG or JPEG)" htmlFor="k-file"><Input id="k-file" type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => void choose(docType, e.target.files?.[0] ?? null)} /></Field>
          </div>
          <div role="status">
            {reading ? <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="size-4 animate-spin" /> Reading the card…</p>
              : note && <p className={note.tone === 'good' ? 'text-sm text-good' : 'text-sm text-problem'}>{note.text}</p>}
          </div>
          <div className="grid grid-cols-2 gap-3">
            {text('full_name', 'Full name')}
            <Field label="Date of birth" htmlFor="k-dob"><Input id="k-dob" type="date" value={f.date_of_birth} disabled={reading} onChange={(e) => setF({ ...f, date_of_birth: e.target.value })} /></Field>
            <Field label="Gender" htmlFor="k-gender">
              <select id="k-gender" className={selectClass} value={f.gender} disabled={reading} onChange={(e) => setF({ ...f, gender: e.target.value })}>
                <option value="">Not given</option><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option>
              </select>
            </Field>
            <Field label="Aadhaar last 4 digits (if changed)" htmlFor="k-aadhaar"><Input id="k-aadhaar" inputMode="numeric" maxLength={4} value={f.aadhaar_last4} disabled={reading}
              onChange={(e) => setF({ ...f, aadhaar_last4: e.target.value.replace(/\D/g, '') })} /></Field>
            {ADDRESS.map(([key, label]) => text(key, label))}
          </div>
        </div>
      }
      onConfirm={(reason) => run(async () => {
        if (reading) throw new ApiError(0, 'The card is still being read. Wait a moment, then save.')
        if (wrongCard) throw new ApiError(0, note?.text ?? 'This card belongs to another PAN.')
        if (file) await api(`/kyc/${k.id}/documents?doc_type=${docType}&file_name=${encodeURIComponent(file.name)}`, { method: 'PUT', file })
        const changes = Object.fromEntries(Object.entries(f).filter(([key, v]) => v.trim() && v.trim() !== onRecord[key]).map(([key, v]) => [key, v.trim()]))
        return api(`/kyc/${k.id}/update`, { body: { expected_version: k.version, reason, verified_original: true, ...changes } })
      }, { ok: 'KYC updated: a new version is on record', onDone })} />
  )
}
