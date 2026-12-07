import { ArrowDown } from 'lucide-react'
import { Banner } from '@/components/Labels'
import { BlockSkeleton } from '@/components/AppShell'
import { useApi } from '@/lib/useApi'
import { ROLE_LABEL, type Role } from '@/lib/session'
import { dateTimeIN } from '@/lib/format'
import type { Tone } from '@/lib/status'
import { cn } from '@/lib/utils'
import type { TabProps } from '@/pages/ApplicationDetail'

type Step = { at: string; title: string; by: string | null; role: string | null; note: string | null; tone: Tone }
const EDGE: Record<Tone, string> = { good: 'border-l-good', watch: 'border-l-watch', problem: 'border-l-problem', neutral: 'border-l-brand' }

/** The whole journey in short, from the enquiry to now: one box per step, an arrow down to the next. */
export function HistoryTab({ app }: TabProps) {
  const { data, error } = useApi<{ steps: Step[] }>(`/applications/${app.id}/audit-trail?v=${app.version}`)
  if (error) return <Banner tone="problem">{error.message}</Banner>
  if (!data) return <BlockSkeleton />
  return (
    <section className="card space-y-4">
      <h2 className="section-head">Audit trail</h2>
      <ol className="mx-auto max-w-2xl">
        {data.steps.map((s, i) => (
          <li key={`${s.at}-${i}`}>
            {i > 0 && <ArrowDown className="trail-arrow mx-auto my-1.5 size-5 text-brand" style={{ animationDelay: `${(i % 6) * 160}ms` }} aria-hidden="true" />}
            <div className={cn('rounded-xl border border-l-4 border-border bg-surface px-4 py-2.5', EDGE[s.tone])}>
              <p className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm font-medium">
                {s.title}<span className="text-xs font-normal text-muted-foreground">{dateTimeIN(s.at)}</span>
              </p>
              <p className="text-xs [overflow-wrap:anywhere] text-muted-foreground">
                {[s.by ? `${s.by}${s.role ? ` (${ROLE_LABEL[s.role as Role] ?? s.role})` : ''}` : 'System', s.note].filter(Boolean).join(' · ')}
              </p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  )
}
