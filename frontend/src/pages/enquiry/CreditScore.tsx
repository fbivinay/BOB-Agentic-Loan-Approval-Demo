import { cn } from '@/lib/utils'
import type { Indicative } from '@/lib/types'

const MAX = 900
// Bands on the dial: below the scheme's minimum, then the three priced bands (the rate table beside it gives the exact figures).
const BANDS = [
  { from: 0, to: 650, color: 'var(--problem)' },
  { from: 650, to: 700, color: 'var(--watch)' },
  { from: 700, to: 750, color: 'color-mix(in srgb, var(--good) 55%, white)' },
  { from: 750, to: MAX, color: 'var(--good)' },
]
const CX = 110, CY = 104, R = 84

// a point on the dial for a score: 0 at the far left, 900 at the far right, over the top
const at = (score: number, r = R) => {
  const a = Math.PI * (1 - Math.min(Math.max(score, 0), MAX) / MAX)
  return [CX + r * Math.cos(a), CY - r * Math.sin(a)] as const
}

function Dial({ score }: { score: number | null }) {
  const known = score !== null && score >= 0
  const [nx, ny] = at(known ? score : 0, R - 22)
  return (
    <svg viewBox="0 0 220 128" className="w-full max-w-[15rem]" role="img"
      aria-label={known ? `Credit score ${score} out of ${MAX}` : score === -1 ? 'No credit score' : 'Credit score not checked'}>
      {BANDS.map((b) => {
        const [x1, y1] = at(b.from), [x2, y2] = at(b.to)
        return <path key={b.from} d={`M ${x1} ${y1} A ${R} ${R} 0 0 1 ${x2} ${y2}`} fill="none" stroke={known ? b.color : 'var(--line)'} strokeWidth={16} />
      })}
      {[0, 300, 650, 750, MAX].map((t) => {
        const [x, y] = at(t, R + 15)
        return <text key={t} x={x} y={y} textAnchor="middle" dominantBaseline="middle" fontSize={9} fill="var(--ink-3)">{t}</text>
      })}
      {known && (
        <>
          <line x1={CX} y1={CY} x2={nx} y2={ny} stroke="var(--ink)" strokeWidth={3} strokeLinecap="round" />
          <circle cx={CX} cy={CY} r={6} fill="var(--ink)" />
        </>
      )}
    </svg>
  )
}

/** The credit score on a 0 to 900 dial, and beside it what each score band pays. -1: checked, and the customer has no score. */
export function CreditScore({ est }: { est: Indicative }) {
  const credit = est.credit ?? null
  const score = credit ? credit.score : null
  const rows = est.rate_table ?? []
  const current = (r: (typeof rows)[number]) =>
    score !== null && (score === -1 ? r.min === -1 : r.min !== -1 && score >= r.min && (r.max === null || score <= r.max))
  return (
    <div className="card space-y-3">
      <p className="text-sm font-medium">Credit score</p>
      <div className="flex items-center gap-5">
        <div className="flex shrink-0 flex-col items-center">
          <Dial score={score} />
          <span className={cn('-mt-6 text-3xl font-semibold tabular-nums', score === null && 'text-muted-foreground')}>{score ?? '—'}</span>
          <span className="text-xs text-muted-foreground">
            {score === null ? 'Not checked: needs the customer\'s PAN' : score === -1 ? 'No credit score' : `out of ${MAX}`}
          </span>
        </div>
        {rows.length > 0 && (
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-muted-foreground"><th className="py-1 font-medium">Credit score</th><th className="py-1 font-medium">Rate</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.label} className={cn('border-t border-line', current(r) && 'bg-brand/10 font-semibold')}>
                  <td className="py-1.5 pr-2">{r.label}</td>
                  <td className="py-1.5">
                    {r.rate_percent ? `${r.rate_percent}%` : <span className="text-problem">Not eligible</span>}
                    {r.note && <span className="block font-normal text-muted-foreground">{r.note}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
