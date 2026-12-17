import { useEffect, useState } from 'react'
import type { ColumnDef } from '@tanstack/react-table'
import { ExternalLink } from 'lucide-react'
import { DataTable } from '@/components/DataTable'
import { API_URL } from '@/lib/api'
import { dateIN, dateTimeIN } from '@/lib/format'
import { PublicLayout, Section } from '@/pages/public/PublicLayout'

type Source = { source_id: string; publisher: string; title: string; url: string; fetched_at: string }

// Public, no sign-in: the backend serves the sources newest first, with when the daily monitor last checked them.
function usePublic<T>(path: string) {
  const [state, set] = useState<{ data?: T; error?: string }>({})
  useEffect(() => {
    fetch(`${API_URL}${path}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`The server answered ${r.status}`))))
      .then((data) => set({ data }), (e) => set({ error: e instanceof Error ? e.message : String(e) }))
  }, [path])
  return state
}

const link = (url: string, text: string) => (
  <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-brand hover:underline">{text}<ExternalLink className="size-3.5" /></a>
)

// fetched_at moves only when the page's text changed and a new copy was saved; unchanged pages are still checked daily.
const sourceColumns: ColumnDef<Source>[] = [
  { accessorKey: 'fetched_at', header: 'Last changed', cell: ({ row }) => <span className="whitespace-nowrap">{dateIN(row.original.fetched_at.replace(' ', 'T'))}</span> },
  { accessorKey: 'publisher', header: 'Publisher' },
  { accessorKey: 'title', header: 'Document', cell: ({ row }) => <span className="whitespace-normal">{link(row.original.url, row.original.title)}</span> },
]

export function PolicyUpdates() {
  const sources = usePublic<{ sources: Source[]; last_checked: string | null }>('/public/policy/sources')
  const checked = sources.data?.last_checked
  return (
    <PublicLayout title="Policy sources">
      <Section title="Knowledge base">
        {checked && <p className="text-sm text-muted-foreground">All sources checked daily. Last checked {dateTimeIN(checked)}.</p>}
        {sources.error ? <p className="text-sm text-problem">{sources.error}</p>
          : <div className="[&_.data-table]:text-sm [&_.data-table_td]:py-4 [&_.data-table_th]:py-3">
              <DataTable serial rows={sources.data?.sources} columns={sourceColumns} empty="No sources read yet." />
            </div>}
      </Section>
    </PublicLayout>
  )
}
