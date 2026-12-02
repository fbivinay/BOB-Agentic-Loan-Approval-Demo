import { useEffect, useState } from 'react'
import type { ColumnDef } from '@tanstack/react-table'
import { ExternalLink } from 'lucide-react'
import { DataTable } from '@/components/DataTable'
import { Pill } from '@/components/StatusPill'
import { API_URL } from '@/lib/api'
import { dateIN } from '@/lib/format'
import { PublicLayout, Section } from '@/pages/public/PublicLayout'

type Source = { source_id: string; publisher: string; title: string; url: string; fetched_at: string }
type Update = { id: string; date: string; summary: string; before: unknown; after: string | null; applies_to: string | null
  status: 'Applied' | 'Not applied' | 'Pending' | 'Reversed' | 'No change needed'; note: string | null; source: string; url: string | null
  published: string | null; first_reading: boolean; quote: string | null }

// Public, no sign-in: the backend serves both lists newest first.
function usePublic<T>(path: string) {
  const [state, set] = useState<{ data?: T; error?: string }>({})
  useEffect(() => {
    fetch(`${API_URL}${path}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`The server answered ${r.status}`))))
      .then((data) => set({ data }), (e) => set({ error: e instanceof Error ? e.message : String(e) }))
  }, [path])
  return state
}

const link = (url: string | null, text: string) => (url
  ? <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand hover:underline" onClick={(e) => e.stopPropagation()}>{text}<ExternalLink className="size-3" /></a>
  : text)

const sourceColumns: ColumnDef<Source>[] = [
  { accessorKey: 'fetched_at', header: 'Last read', cell: ({ row }) => <span className="whitespace-nowrap text-xs">{dateIN(row.original.fetched_at.replace(' ', 'T'))}</span> },
  { accessorKey: 'publisher', header: 'Publisher' },
  { accessorKey: 'title', header: 'Document', cell: ({ row }) => link(row.original.url, row.original.title) },
]

const TONE = { Applied: 'good', 'Not applied': 'problem', Pending: 'watch', Reversed: 'problem', 'No change needed': 'neutral' } as const
const updateColumns: ColumnDef<Update>[] = [
  { accessorKey: 'date', header: 'Found', cell: ({ row: { original: u } }) => (
    <span className="flex flex-col whitespace-nowrap text-xs">
      <span>{dateIN(u.date)}</span>
      <span className="text-muted-foreground">{u.published ? `Published ${dateIN(u.published)}` : u.first_reading ? 'First reading of the page' : 'Publication date not given'}</span>
    </span>) },
  { accessorKey: 'summary', header: 'What changed', cell: ({ row }) => (
    <span className="flex min-w-72 flex-col whitespace-normal">
      <span>{row.original.summary}</span>
      {row.original.applies_to && <span className="text-xs text-muted-foreground">For: {row.original.applies_to}</span>}
      {row.original.quote && <span className="mt-1 text-xs text-ink-2">“{row.original.quote}”</span>}
    </span>) },
  { id: 'before', header: 'Before', accessorFn: (u) => String(u.before), cell: ({ row }) => <span className="tabular-nums">{typeof row.original.before === 'number' ? row.original.before.toLocaleString('en-IN') : String(row.original.before)}</span> },
  { accessorKey: 'after', header: 'Official', cell: ({ row }) => link(row.original.url, row.original.after ?? '—') },
  { accessorKey: 'status', header: 'Status', cell: ({ row }) => (
    <span className="flex w-56 flex-col items-start gap-0.5 whitespace-normal">
      <Pill tone={TONE[row.original.status]}>{row.original.status}</Pill>
      {(row.original.status === 'Not applied' || row.original.status === 'Reversed') && row.original.note && <span className="text-xs text-muted-foreground">{row.original.note}</span>}
    </span>) },
]

export function PolicyUpdates() {
  const sources = usePublic<{ sources: Source[] }>('/public/policy/sources')
  const updates = usePublic<{ updates: Update[] }>('/public/policy/updates')
  return (
    <PublicLayout title="Policy sources and updates">
      <Section title="Knowledge base">
        {sources.error ? <p className="text-sm text-problem">{sources.error}</p>
          : <DataTable serial rows={sources.data?.sources} columns={sourceColumns} empty="No sources read yet." />}
      </Section>
      <Section title="Proposals">
        {updates.error ? <p className="text-sm text-problem">{updates.error}</p>
          : <DataTable serial rows={updates.data?.updates} columns={updateColumns} empty="No changes found yet." />}
      </Section>
    </PublicLayout>
  )
}
