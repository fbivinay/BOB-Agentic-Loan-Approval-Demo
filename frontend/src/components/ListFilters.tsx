import { useEffect, useRef, type MouseEvent } from 'react'
import { X } from 'lucide-react'
import { cn } from '@/lib/utils'

// The time filter: a preset window back from now, or a custom from–to range of calendar days read in India time
// (so it agrees with the dates shown in the lists).
const RANGES = [['', 'Any time'], ['3d', 'Last 3 days'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days'],
  ['6m', 'Last 6 months'], ['12m', 'Last 12 months'], ['custom', 'Custom']] as const
export type When = { range: (typeof RANGES)[number][0]; from: string; to: string }
export const NO_WHEN: When = { range: '', from: '', to: '' }
const istDayFmt = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' })  // en-CA formats as YYYY-MM-DD
const istDay = (iso: string | Date) => istDayFmt.format(new Date(iso))

const DAY_MS = 86_400_000
const istMidnight = (day: string) => new Date(`${day}T00:00:00+05:30`).getTime()

/** The filter as query parameters (`&since=…&until=…`, until exclusive) so the server filters the rows AND the counts.
 *  Reads "now", so wrap it in useMemo on `when`: a new string every render would refetch every render. */
export function whenQuery(w: When): string {
  let since: number | undefined, until: number | undefined
  if (w.range === 'custom') {
    if (w.from) since = istMidnight(w.from)
    if (w.to) until = istMidnight(w.to) + DAY_MS  // the whole "to" day is included
  } else if (w.range) {
    const d = new Date(), n = parseInt(w.range)
    if (w.range.endsWith('d')) d.setDate(d.getDate() - n)
    else d.setMonth(d.getMonth() - n)
    since = d.getTime()
  }
  return (since ? `&since=${new Date(since).toISOString()}` : '') + (until ? `&until=${new Date(until).toISOString()}` : '')
}

/** One time filter in its own pill, kept apart from the status filters. Custom slides open a from–to pair.
 *  The page passes the period to the server, so the list, the filter counts and the figure boxes all follow it. */
export function WhenFilter({ when, onWhen }: { when: When; onWhen: (w: When) => void }) {
  const fromRef = useRef<HTMLInputElement>(null)
  const custom = when.range === 'custom'
  const today = istDay(new Date())
  // Choosing Custom opens the calendar straight away, so it is one step, not two.
  useEffect(() => { if (custom && !when.from) try { fromRef.current?.showPicker() } catch { fromRef.current?.focus() } }, [custom])
  const pill = (on: boolean) => cn('h-[1.773rem] cursor-pointer rounded-full px-[0.659rem] text-[0.705rem] font-medium outline-none transition-all focus-visible:ring-3 focus-visible:ring-ring/50',
    on ? 'bg-brand text-white shadow-sm [color-scheme:dark]' : 'bg-transparent text-ink-2 hover:bg-zinc-100 hover:text-foreground')
  const day = 'h-[1.773rem] w-[6.818rem] cursor-pointer rounded-full [&::-webkit-calendar-picker-indicator]:cursor-pointer [&::-webkit-datetime-edit]:cursor-pointer [&::-webkit-datetime-edit-fields-wrapper]:cursor-pointer border border-zinc-200 bg-surface px-3 text-[0.682rem] tabular-nums text-foreground outline-none transition-colors hover:border-zinc-400 focus-visible:border-brand focus-visible:ring-3 focus-visible:ring-ring/50'
  // A click anywhere on a date box opens its calendar, not only on the small icon at the side.
  const openPicker = (e: MouseEvent<HTMLInputElement>) => { try { e.currentTarget.showPicker() } catch { /* already open or unsupported: typing still works */ } }
  return (
    <div className="inline-flex w-fit items-center gap-1 rounded-full border border-zinc-300 bg-surface p-1 shadow-sm" role="group" aria-label="Filter by time">
      <select className={cn(pill(!!when.range), 'select-chevron appearance-none pr-8 [&>option]:bg-surface [&>option]:text-foreground')} value={when.range} aria-label="Time period"
        onChange={(e) => onWhen({ ...NO_WHEN, range: e.target.value as When['range'] })}>
        {RANGES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
      {custom && (
        <div className="flex items-center gap-1.5 pl-1 animate-in fade-in-0 slide-in-from-left-2 duration-200">
          <input ref={fromRef} type="date" className={day} onClick={openPicker} value={when.from} max={when.to || today} aria-label="From"
            onChange={(e) => onWhen({ ...when, from: e.target.value })} />
          <span className="text-sm text-muted-foreground">to</span>
          <input type="date" className={day} onClick={openPicker} value={when.to} min={when.from || undefined} max={today} aria-label="To"
            onChange={(e) => onWhen({ ...when, to: e.target.value })} />
        </div>
      )}
      {when.range && (
        <button type="button" onClick={() => onWhen(NO_WHEN)} aria-label="Clear the time filter"
          className="inline-flex size-[1.773rem] cursor-pointer items-center justify-center rounded-full text-ink-2 transition-all animate-in fade-in-0 hover:bg-zinc-100 hover:text-foreground">
          <X className="size-4" />
        </button>
      )}
    </div>
  )
}

/** The status filters as one segmented bar, centred: a white pill holding the options, the chosen one filled with the brand colour. */
export function SegmentedFilter<K extends string>({ filters, show, onShow }: {
  filters: { key: K; label: string; count: number | string | undefined }[]
  show: K
  onShow: (k: K) => void
}) {
  return (
    <div className="flex justify-center">
      <div className="inline-flex w-fit flex-wrap items-center justify-center gap-1 rounded-full border border-zinc-300 bg-surface p-1 shadow-sm" role="group" aria-label="Show">
        {filters.map((f) => (
          <button key={f.key} type="button" onClick={() => onShow(f.key)} aria-pressed={show === f.key}
            className={cn('inline-flex cursor-pointer items-center rounded-full px-[0.659rem] py-[0.386rem] text-[0.705rem] font-medium whitespace-nowrap transition-all',
              show === f.key ? 'bg-brand text-white shadow-sm' : 'text-ink-2 hover:bg-zinc-100 hover:text-foreground')}>
            {f.label}<span className="ml-1.5 tabular-nums opacity-80">{f.count ?? '—'}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
