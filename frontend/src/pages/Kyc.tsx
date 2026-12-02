import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Search } from 'lucide-react'
import type { ColumnDef } from '@tanstack/react-table'
import { Input } from '@/components/ui/input'
import { PageHead } from '@/components/PageHead'
import { DataTable } from '@/components/DataTable'
import { NO_WHEN, SegmentedFilter, WhenFilter, whenQuery, type When } from '@/components/ListFilters'
import { Pill, StatusPill } from '@/components/StatusPill'
import { Banner } from '@/components/Labels'
import { Need } from '@/components/ProtectedRoute'
import { useApi } from '@/lib/useApi'
import { dateIN } from '@/lib/format'
import type { KycRow } from '@/lib/types'

const SOURCE: Record<string, string> = { ACCOUNT_OPENING: 'Account opening', LOAN_ONBOARDING: 'Loan onboarding', KYC_UPDATE: 'KYC update' }

const columns: ColumnDef<KycRow>[] = [
  { accessorKey: 'full_name', header: 'Customer', cell: ({ row: { original: k } }) => (
    <span className="flex flex-col items-start gap-0.5">{k.full_name}{k.customer_id ? <span className="font-mono text-xs text-muted-foreground">{k.customer_id}</span> : <Pill>New to bank</Pill>}</span>
  ) },
  { accessorKey: 'pan', header: 'PAN', cell: ({ row }) => <span className="font-mono text-xs">{row.original.pan}</span> },
  { accessorKey: 'city', header: 'City' },
  { accessorKey: 'kyc_status', header: 'KYC', cell: ({ row }) => <StatusPill status={row.original.kyc_status} /> },
  { accessorKey: 'verified_on', header: 'Verified', cell: ({ row }) => <span className="text-xs">{dateIN(row.original.verified_on)}</span> },
  { accessorKey: 'updated_at', header: 'Latest change', cell: ({ row: { original: k } }) => (
    <span className="flex flex-col text-xs"><span>{SOURCE[k.source] ?? k.source}</span><span className="text-muted-foreground">{dateIN(k.updated_at)}</span></span>
  ) },
]

export function Kyc() {
  return (
    <Need any={['application.view']}>
      <List />
    </Need>
  )
}

const STATUSES = [['VERIFIED', 'Verified'], ['EXPIRED', 'Expired'], ['PENDING', 'Pending']] as const
const SOURCES = [['ACCOUNT_OPENING', 'Account opening'], ['LOAN_ONBOARDING', 'Loan onboarding'], ['KYC_UPDATE', 'KYC update']] as const
type Counts = { status: Record<string, number>; source: Record<string, number> }

function List() {
  const navigate = useNavigate()
  const [typed, setTyped] = useState('')
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('ALL')
  const [source, setSource] = useState('ALL')
  const [when, setWhen] = useState<When>(NO_WHEN)
  const period = useMemo(() => whenQuery(when), [when])
  const path = `/kyc?limit=1000${q ? `&q=${encodeURIComponent(q)}` : ''}${status !== 'ALL' ? `&status=${status}` : ''}${source !== 'ALL' ? `&source=${source}` : ''}${period}`
  const { data, error } = useApi<{ total: number; counts: Counts; profiles: KycRow[] }>(path)
  const n = (group: keyof Counts, k: string) => (data ? data.counts[group][k] ?? 0 : undefined)
  const sum = (group: keyof Counts) => (data ? Object.values(data.counts[group]).reduce((a, b) => a + b, 0) : undefined)
  return (
    <div className="space-y-6">
      <PageHead eyebrow="Customers" title="KYC records" />
      <div className="flex items-center justify-between gap-3">
        <h2 className="section-head shrink-0 whitespace-nowrap">{q ? `Matching "${q}"` : 'Most recently changed'}</h2>
        <div className="flex min-w-0 items-center justify-end gap-3">
          <WhenFilter when={when} onWhen={setWhen} />
          <form className="relative w-96 min-w-44 shrink" onSubmit={(e) => { e.preventDefault(); setQ(typed.trim()) }}>
            <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-8" placeholder="Name, customer ID or PAN" value={typed} onChange={(e) => { setTyped(e.target.value); if (!e.target.value) setQ('') }} />
          </form>
        </div>
      </div>
      <SegmentedFilter show={status} onShow={setStatus}
        filters={[{ key: 'ALL', label: 'All', count: sum('status') }, ...STATUSES.map(([k, label]) => ({ key: k as string, label, count: n('status', k) }))]} />
      <SegmentedFilter show={source} onShow={setSource}
        filters={[{ key: 'ALL', label: 'All types', count: sum('source') }, ...SOURCES.map(([k, label]) => ({ key: k as string, label, count: n('source', k) }))]} />
      {error ? <Banner tone="problem">{error.message}</Banner> : (
        <DataTable serial rows={data?.profiles} columns={columns} onRowClick={(k) => navigate(`/kyc/${k.id}`)}
          empty={q ? 'No KYC record matches that search.' : 'No KYC records for these filters.'} />
      )}
    </div>
  )
}
