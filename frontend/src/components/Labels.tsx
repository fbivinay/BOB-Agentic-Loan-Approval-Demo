import type { ReactNode } from 'react'
import { AlertTriangle, Info } from 'lucide-react'
import { Pill, StatusPill } from '@/components/StatusPill'
import { METHOD_LABEL, type Tone } from '@/lib/status'
import { cn } from '@/lib/utils'

/** The AI's recommendation, always with the words that put it in its place. */
export function AiPill({ recommendation }: { recommendation: string | null | undefined }) {
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5" title="AI recommendation, human decides">
      {recommendation ? <StatusPill status={recommendation} /> : <Pill>Not assessed yet</Pill>}
    </span>
  )
}

/** How a value was read. */
export function MethodChip({ method }: { method: string | null | undefined }) {
  if (!method) return null
  return (
    <span className={cn('inline-flex items-center rounded-md border px-1.5 py-px font-mono text-[0.62rem]',
      method === 'PREPARED_DEMO_TEXT' ? 'border-watch/40 bg-watch-bg text-watch' : 'border-border bg-surface text-ink-2')}>
      {METHOD_LABEL[method] ?? method}
    </span>
  )
}

/** A full-width notice. Text the API supplies as a label goes in verbatim. `hint`: a short explanation shown on the icon (mouse or keyboard). */
export function Banner({ tone = 'neutral', children, className, hint }: { tone?: Tone | 'brand'; children: ReactNode; className?: string; hint?: string }) {
  const styles = {
    brand: 'border-brand/30 bg-brand-tint text-brand-deep', good: 'border-good/30 bg-good-bg text-good', watch: 'border-watch/30 bg-watch-bg text-watch',
    problem: 'border-problem/30 bg-problem-bg text-problem', neutral: 'border-border bg-surface/70 text-ink-2',
  }[tone]
  const Icon = tone === 'problem' || tone === 'watch' ? AlertTriangle : Info
  return (
    <div role="note" className={cn('flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed', styles, className)}>
      {hint ? (
        <button type="button" aria-label={hint} className="group relative mt-0.5 shrink-0 cursor-help rounded-full">
          <Icon className="size-3.5" aria-hidden="true" />
          <span aria-hidden="true" className="pointer-events-none absolute bottom-full -left-2 z-20 mb-2 w-64 rounded-lg bg-ink px-3 py-2 text-left text-xs font-normal text-white opacity-0 shadow-lg transition-opacity group-hover:opacity-100 group-focus:opacity-100">{hint}</span>
        </button>
      ) : <Icon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />}
      <div>{children}</div>
    </div>
  )
}
