import { useMemo, useState, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'
import type { ColumnDef } from '@tanstack/react-table'
import { Search } from 'lucide-react'
import { PageHead } from '@/components/PageHead'
import { Figure, FiguresPanel } from '@/components/Figure'
import { DataTable } from '@/components/DataTable'
import { Banner } from '@/components/Labels'
import { NO_WHEN, SegmentedFilter, WhenFilter, whenQuery, type When } from '@/components/ListFilters'
import { StatusPill } from '@/components/StatusPill'
import { Input } from '@/components/ui/input'
import { useApi } from '@/lib/useApi'
import { can, useSession } from '@/lib/session'
import { dateIN, inr, months } from '@/lib/format'
import type { AppRow, EnquiryRow, QueueRow } from '@/lib/types'

function greeting(): string {
  const h = Number(new Intl.DateTimeFormat('en-IN', { hour: 'numeric', hour12: false, timeZone: 'Asia/Kolkata' }).format(new Date()))
  return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'
}
// A figure's value from a read: undefined (the box shimmers) while it loads, '—' if it failed or this role cannot read it.
const fig = <D,>(q: { data?: D; loading: boolean }, pick: (d: D) => string) => (q.data !== undefined ? pick(q.data) : q.loading ? undefined : '—')
// A typed search matches the name or the reference, ignoring case.
const matches = (q: string, ...fields: (string | null | undefined)[]) => !q || fields.some((f) => f?.toLowerCase().includes(q.toLowerCase()))

const empty = (q: string, w: When, otherwise: string) => (q ? 'Nothing matches that search.' : w.range ? 'Nothing in that period.' : otherwise)

const NEXT: Record<string, string> = {
  INTAKE: 'Complete the intake details', DOCS_PENDING: 'Upload and verify documents', DISCREPANCY: 'Resolve discrepancies',
  AI_ASSESSED: 'Forward for review', SANCTIONED: 'Record acceptance and complete the checklist',
}
const appColumns: ColumnDef<AppRow>[] = [
  { accessorKey: 'reference', header: 'Reference', cell: ({ row }) => <span className="font-mono text-xs">{row.original.reference}</span> },
  { accessorKey: 'full_name', header: 'Applicant', cell: ({ row }) => <span className="whitespace-normal">{row.original.full_name}</span> },
  { id: 'requested', header: 'Requested', cell: ({ row: { original: a } }) => <span className="tabular-nums">{inr(a.requested_amount)} · {months(a.requested_tenure_months)}</span> },
  { accessorKey: 'status', header: 'Status', cell: ({ row }) => <StatusPill status={row.original.status} /> },
  { id: 'next', header: 'Next step', cell: ({ row }) => <span className="text-xs whitespace-normal">{NEXT[row.original.status]}</span> },
  { accessorKey: 'updated_at', header: 'Updated', cell: ({ row }) => <span className="text-xs">{dateIN(row.original.updated_at)}</span> },
]
const payingColumns = appColumns.filter((c) => c.id !== 'next')  // the next step named there is the Loan Officer's
const draftColumns: ColumnDef<EnquiryRow>[] = [
  { accessorKey: 'reference', header: 'Reference', cell: ({ row }) => <span className="font-mono text-xs">{row.original.reference}</span> },
  { id: 'customer', header: 'Customer', cell: ({ row: { original: e } }) => e.applicant.full_name },
  { id: 'requested', header: 'Requested', cell: ({ row: { original: e } }) => <span className="tabular">{inr(e.requested_amount)} · {months(e.requested_tenure_months)}</span> },
  { id: 'next', header: 'Next step', cell: () => <span className="text-xs">Convert or close</span> },
  { accessorKey: 'updated_at', header: 'Updated', cell: ({ row }) => <span className="text-xs">{dateIN(row.original.updated_at)}</span> },
]
const queueColumns: ColumnDef<QueueRow>[] = [
  { accessorKey: 'reference', header: 'Reference', cell: ({ row }) => <span className="font-mono text-xs">{row.original.reference}</span> },
  { accessorKey: 'applicant', header: 'Applicant', cell: ({ row }) => <span className="whitespace-normal">{row.original.applicant}</span> },
  { accessorKey: 'status', header: 'Status', cell: ({ row }) => <StatusPill status={row.original.status} /> },
  { id: 'eligible', header: 'Eligible', cell: ({ row }) => <span className="tabular-nums">{inr(row.original.eligible_amount)}</span> },
  { id: 'ai', header: () => <span className="whitespace-normal">AI recommendation (human decides)</span>, cell: ({ row }) => <StatusPill status={row.original.ai_recommendation} /> },
  { accessorKey: 'forwarded_at', header: 'Forwarded', cell: ({ row }) => <span className="text-xs">{dateIN(row.original.forwarded_at)}</span> },
]

/** "Needs you": a heading with a search box, the filters with their counts, then the list. */
function NeedsYou<K extends string>({ filters, show, onShow, q, onQ, when, onWhen, children }: {
  filters: { key: K; label: string; count: number | undefined }[]
  show: K
  onShow: (k: K) => void
  q: string
  onQ: (q: string) => void
  when: When
  onWhen: (w: When) => void
  children: ReactNode
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <h2 className="section-head shrink-0 whitespace-nowrap">Needs you</h2>
        {/* The date filter sits on its own, beside the search: the server applies it, so the list, the counts and the figure boxes all follow it. */}
        <div className="flex min-w-0 items-center justify-end gap-3">
        <WhenFilter when={when} onWhen={onWhen} />
        <div className="relative w-80 min-w-44 shrink">
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-8" placeholder="Name or reference" value={q} onChange={(e) => onQ(e.target.value)} aria-label="Search the list" />
        </div>
        </div>
      </div>
      <SegmentedFilter filters={filters} show={show} onShow={onShow} />
      {children}
    </section>
  )
}

type OfficerKey = 'all' | 'drafts' | 'intake' | 'discrepancy' | 'forward' | 'disbursement'
const GROUPS: { key: Exclude<OfficerKey, 'all' | 'drafts'>; label: string; statuses: string[]; empty: string }[] = [
  { key: 'intake', label: 'In intake', statuses: ['INTAKE', 'DOCS_PENDING'], empty: 'Nothing in intake.' },
  { key: 'discrepancy', label: 'Discrepancies', statuses: ['DISCREPANCY'], empty: 'No discrepancies to resolve.' },
  { key: 'forward', label: 'Ready to forward', statuses: ['AI_ASSESSED'], empty: 'Nothing ready to forward.' },
  { key: 'disbursement', label: 'Awaiting disbursement', statuses: ['SANCTIONED'], empty: 'Nothing awaiting disbursement.' },
]

function OfficerView() {
  const navigate = useNavigate()
  const [show, setShow] = useState<OfficerKey>('all')
  const [q, setQ] = useState('')
  const [when, setWhen] = useState<When>(NO_WHEN)
  const toggle = (k: OfficerKey) => setShow(show === k ? 'all' : k)  // a second click on the same box shows everything again
  const period = useMemo(() => whenQuery(when), [when])
  const drafts = useApi<{ enquiries: EnquiryRow[]; counts: Record<string, number> }>(`/enquiries?status=DRAFT${period}`)
  const apps = useApi<{ applications: AppRow[]; counts: Record<string, number> }>(`/applications${period && `?${period.slice(1)}`}`)
  const all = apps.data?.applications
  const by = (...s: string[]) => all?.filter((a) => s.includes(a.status))
  // the figures and filter counts are exact totals from the database, never a count of the rows loaded
  const total = (...s: string[]) => apps.data && s.reduce((t, x) => t + (apps.data!.counts[x] ?? 0), 0)
  const draftTotal = drafts.data && (drafts.data.counts.DRAFT ?? 0)
  const group = GROUPS.find((g) => g.key === show)
  const rows = by(...(group ? group.statuses : Object.keys(NEXT)))?.filter((a) => matches(q, a.full_name, a.reference))
  const draftRows = drafts.data?.enquiries.filter((e) => matches(q, e.applicant.full_name, e.reference))
  const tone = (s: string[]) => (total(...s) ? 'watch' : undefined)
  return (
    <>
      <FiguresPanel cols={5}>
        <Figure label="Enquiry drafts" value={fig(drafts, (d) => String(d.counts.DRAFT ?? 0))} onClick={() => toggle('drafts')} active={show === 'drafts'} />
        {GROUPS.map((g) => (
          <Figure key={g.key} label={g.label} value={fig(apps, () => String(total(...g.statuses)))} tone={g.key === 'intake' || g.key === 'disbursement' ? undefined : tone(g.statuses)}
            onClick={() => toggle(g.key)} active={show === g.key} />
        ))}
      </FiguresPanel>
      <NeedsYou show={show} onShow={setShow} q={q} onQ={setQ} when={when} onWhen={setWhen} filters={[
        { key: 'all' as OfficerKey, label: 'All', count: total(...Object.keys(NEXT)) },
        { key: 'drafts', label: 'Enquiry drafts', count: draftTotal },
        ...GROUPS.map((g) => ({ key: g.key as OfficerKey, label: g.label, count: total(...g.statuses) })),
      ]}>
        {show === 'drafts'
          ? (drafts.error ? <Banner tone="problem">{drafts.error.message}</Banner> : (
            <DataTable serial rows={draftRows} columns={draftColumns} onRowClick={(e) => navigate(`/enquiries/${e.id}`)}
              empty={empty(q, when, 'No enquiry drafts.')} />
          ))
          : (apps.error ? <Banner tone="problem">{apps.error.message}</Banner> : (
            <DataTable serial rows={rows} columns={appColumns} onRowClick={(a) => navigate(`/applications/${a.id}`)}
              empty={empty(q, when, group?.empty ?? 'Nothing waiting on you.')} />
          ))}
      </NeedsYou>
    </>
  )
}

type ManagerKey = 'all' | 'mine' | 'unassigned' | 'forwarded' | 'disbursement'
const MANAGER_EMPTY: Record<ManagerKey, string> = {
  all: 'Nothing waiting on you.', mine: 'Nothing assigned to you.', unassigned: 'Nothing waiting to be picked up.',
  forwarded: 'Nothing forwarded to the Branch Manager.', disbursement: 'Nothing awaiting disbursement.',
}

function ManagerView() {
  const navigate = useNavigate()
  const [show, setShow] = useState<ManagerKey>('all')
  const [q, setQ] = useState('')
  const [when, setWhen] = useState<When>(NO_WHEN)
  const toggle = (k: ManagerKey) => setShow(show === k ? 'all' : k)
  const period = useMemo(() => whenQuery(when), [when])
  const mine = useApi<{ applications: QueueRow[] }>(`/review/queue?scope=mine&limit=200${period}`)
  const free = useApi<{ applications: QueueRow[] }>(`/review/queue?scope=unassigned&limit=200${period}`)
  const paying = useApi<{ applications: AppRow[]; counts: Record<string, number> }>(`/applications?status=SANCTIONED${period}`)
  const both = mine.data && free.data ? [...mine.data.applications, ...free.data.applications.filter((f) => !mine.data!.applications.some((m) => m.id === f.id))] : undefined
  // files an Assistant Manager passed to the Branch Manager have their own box, so they are not counted as unassigned too
  const forwarded = free.data?.applications.filter((r) => r.referral?.to_role === 'BRANCH_MANAGER')
  const unassigned = free.data?.applications.filter((r) => r.referral?.to_role !== 'BRANCH_MANAGER')
  const source = show === 'mine' ? mine.data?.applications : show === 'unassigned' ? unassigned : show === 'forwarded' ? forwarded : both
  const rows = source?.filter((r) => matches(q, r.applicant, r.reference))
  const error = mine.error ?? free.error
  return (
    <>
      <FiguresPanel cols={4}>
        <Figure label="My files" value={fig(mine, (d) => String(d.applications.length))} onClick={() => toggle('mine')} active={show === 'mine'} />
        <Figure label="Unassigned" value={fig(free, () => String(unassigned!.length))} tone={unassigned?.length ? 'watch' : undefined}
          onClick={() => toggle('unassigned')} active={show === 'unassigned'} />
        <Figure label="Forwarded to manager" value={fig(free, () => String(forwarded!.length))} tone={forwarded?.length ? 'watch' : undefined}
          onClick={() => toggle('forwarded')} active={show === 'forwarded'} />
        <Figure label="Awaiting disbursement" value={fig(paying, (d) => String(d.counts.SANCTIONED ?? 0))} onClick={() => toggle('disbursement')} active={show === 'disbursement'} />
      </FiguresPanel>
      <NeedsYou show={show} onShow={setShow} q={q} onQ={setQ} when={when} onWhen={setWhen} filters={[
        { key: 'all' as ManagerKey, label: 'All', count: both?.length },
        { key: 'mine', label: 'My files', count: mine.data?.applications.length },
        { key: 'unassigned', label: 'Unassigned', count: unassigned?.length },
        { key: 'forwarded', label: 'Forwarded to manager', count: forwarded?.length },
        { key: 'disbursement', label: 'Awaiting disbursement', count: paying.data && (paying.data.counts.SANCTIONED ?? 0) },
      ]}>
        {show === 'disbursement'
          ? (paying.error ? <Banner tone="problem">{paying.error.message}</Banner> : (
            <DataTable serial rows={paying.data?.applications.filter((a) => matches(q, a.full_name, a.reference))} columns={payingColumns}
              onRowClick={(a) => navigate(`/applications/${a.id}/disbursement`)} empty={empty(q, when, MANAGER_EMPTY[show])} />
          ))
          : (error ? <Banner tone="problem">{error.message}</Banner> : (
            <DataTable serial rows={rows} columns={queueColumns} onRowClick={(r) => navigate(`/applications/${r.id}/decision`)} empty={empty(q, when, MANAGER_EMPTY[show])} />
          ))}
      </NeedsYou>
    </>
  )
}

export function Overview() {
  const { me } = useSession()
  if (!me) return null
  return (
    <div className="space-y-6">
      <PageHead eyebrow="Today" title={`${greeting()}, ${me.full_name.split(' ')[0]}`} />
      {can(me, 'decision.make') ? <ManagerView /> : <OfficerView />}
    </div>
  )
}
