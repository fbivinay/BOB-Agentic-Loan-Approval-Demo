import { useMemo, useState } from 'react'
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { BarChart3 } from 'lucide-react'
import { PageHead } from '@/components/PageHead'
import { PageSkeleton } from '@/components/AppShell'
import { Figure, FiguresPanel } from '@/components/Figure'
import { EmptyState } from '@/components/EmptyState'
import { StatusPill } from '@/components/StatusPill'
import { Need } from '@/components/ProtectedRoute'
import { NO_WHEN, SegmentedFilter, WhenFilter, whenQuery, type When } from '@/components/ListFilters'
import { useApi } from '@/lib/useApi'
import { inr, pct } from '@/lib/format'
import { statusLabel } from '@/lib/status'
import { EMPLOYMENT } from '@/lib/documents'
import { cn } from '@/lib/utils'

type Segment = { key: string; applications: number; approved: number; declined: number; approval_rate: number | null; avg_requested: number | null }
type Overview = {
  headline: { applications: number; requested_amount: number; approved: number; declined: number; referred: number; approval_rate: number | null
    avg_tat_days: number | null; approved_amount: number; override_rate: number | null }
  monthly: { month: string; received: number; approved: number; declined: number; approval_rate: number | null }[]
  pipeline: { status: string; applications: number }[]
  ai_vs_human: { ai_recommendation: string; outcome: string; decisions: number }[]
  by_employment: Segment[]
  by_relationship: Segment[]
  by_role: { role: string; approved: number; declined: number; referred: number; overrides: number }[]
  loan_book: { loans: number; sanctioned: number; net_disbursed: number; weighted_rate: number | null; avg_tenure_months: number | null
    bands: { band: string; loans: number; amount: number }[] }
  as_of: string
}

const BRAND = '#C2410C'
const SOFT = '#FED7AA'
const GOOD = '#16704a'
const LINE = '#e3e3e6'
const tip = { borderRadius: 12, border: `1px solid ${LINE}`, fontSize: 12 }
const LIVE_MS = 30_000  // re-read every 30 s while open, so work done elsewhere shows without a reload
const CUSTOMER = [['', 'All customers'], ['ETB', 'Existing customers'], ['NTB', 'New to bank']] as const

function Panel({ title, note, children, className }: { title: string; note?: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn('card space-y-3', className)}>
      <h2 className="section-head">{title}</h2>
      {children}
      {note && <p className="text-[0.65rem] text-muted-foreground">{note}</p>}
    </section>
  )
}

const rate = (r: number | null) => (r === null ? '—' : pct(r))

function SegmentTable({ first, rows, label }: { first: string; rows: Segment[]; label: (k: string) => string }) {
  return (
    <div className="data-table-wrap">
      <table className="data-table">
        <thead><tr><th>{first}</th><th>Applications</th><th>Approved</th><th>Declined</th><th>Approval rate</th><th>Avg requested</th></tr></thead>
        <tbody>
          {rows.length === 0 ? <tr><td colSpan={6} className="text-muted-foreground">Nothing in this selection.</td></tr> : rows.map((s) => (
            <tr key={s.key}>
              <td>{label(s.key)}</td><td className="tabular">{s.applications}</td><td className="tabular">{s.approved}</td><td className="tabular">{s.declined}</td>
              <td className="tabular">{rate(s.approval_rate)}</td><td className="tabular">{s.avg_requested === null ? '—' : inr(s.avg_requested, { compact: true })}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Analytics() {
  return (
    <Need any={['analytics.view']}>
      <Body />
    </Need>
  )
}

function Body() {
  const [when, setWhen] = useState<When>(NO_WHEN)
  const [customer, setCustomer] = useState('')
  const [employment, setEmployment] = useState('')
  const period = useMemo(() => whenQuery(when), [when])
  const qs = `${period}${customer ? `&relationship=${customer}` : ''}${employment ? `&employment=${employment}` : ''}`
  const { data: a, error } = useApi<Overview>(`/analytics/overview${qs && `?${qs.slice(1)}`}`, { pollMs: LIVE_MS })
  const filtered = Boolean(qs)

  const head = (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <PageHead eyebrow="Personal loans · live from the workflow" title="Analytics" />
      <div className="flex flex-wrap items-center justify-end gap-3">
        <WhenFilter when={when} onWhen={setWhen} />
        <select aria-label="Employment" value={employment} onChange={(e) => setEmployment(e.target.value)}
          className={cn('select-chevron h-[2.136rem] cursor-pointer appearance-none rounded-full border border-zinc-300 bg-surface pr-9 pl-4 text-[0.705rem] font-medium shadow-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
            employment ? 'text-brand' : 'text-ink-2')}>
          <option value="">All employment</option>
          {Object.entries(EMPLOYMENT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
    </div>
  )
  const customers = (
    <SegmentedFilter show={customer} onShow={setCustomer} filters={CUSTOMER.map(([key, label]) => ({ key, label, count: '' }))} />
  )
  if (error) return <div className="space-y-6">{head}<div className="card"><EmptyState icon={BarChart3} line={error.message} /></div></div>
  if (!a) return <div className="space-y-6">{head}<PageSkeleton /></div>

  const h = a.headline
  const b = a.loan_book
  const series = a.monthly.map((m) => ({ ...m, label: new Date(`${m.month}-01T00:00:00Z`).toLocaleDateString('en-IN', { month: 'short', year: '2-digit', timeZone: 'UTC' }) }))
  const recs = [...new Set(a.ai_vs_human.map((r) => r.ai_recommendation))]
  const outcomes = ['APPROVED', 'DECLINED']
  const cell = (rec: string, out: string) => a.ai_vs_human.find((r) => r.ai_recommendation === rec && r.outcome === out)?.decisions ?? 0
  const pipeline = a.pipeline.filter((p) => p.applications > 0)
  const pipeMax = Math.max(1, ...pipeline.map((p) => p.applications))
  const asOf = new Date(a.as_of).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', timeZone: 'Asia/Kolkata' })

  return (
    <div className="space-y-6">
      {head}
      {customers}

      <FiguresPanel cols={4}>
        <Figure label="Applications received" value={h.applications.toLocaleString('en-IN')} note={`${inr(h.requested_amount, { compact: true })} requested`} />
        <Figure label="Approval rate" value={rate(h.approval_rate)} note={`${h.approved} approved · ${h.declined} declined${h.referred ? ` · ${h.referred} referred` : ''}`} />
        <Figure label="Average turnaround" value={h.avg_tat_days === null ? '—' : `${h.avg_tat_days.toFixed(1)} days`} note="Application to decision" />
        <Figure label="AI overridden" value={rate(h.override_rate)} tone={h.override_rate ? 'watch' : undefined} note="Decision differed from the AI" />
      </FiguresPanel>
      <FiguresPanel cols={4}>
        <Figure label="Approved amount" value={inr(h.approved_amount, { compact: true })} />
        <Figure label="Loans disbursed" value={String(b.loans)} note={b.avg_tenure_months === null ? undefined : `Average ${Math.round(b.avg_tenure_months)} months`} />
        <Figure label="Net disbursed" value={inr(b.net_disbursed, { compact: true })} note={`${inr(b.sanctioned, { compact: true })} sanctioned`} />
        <Figure label="Average rate" value={b.weighted_rate === null ? '—' : `${b.weighted_rate.toFixed(2)}%`} note="Weighted by loan amount" />
      </FiguresPanel>

      <Panel title="Month by month" note="Applications by the month received; approvals and declines by the month decided. Line: approval rate.">
        {series.length === 0 ? <EmptyState icon={BarChart3} line="Nothing in this selection." /> : (
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={series} margin={{ left: 0, right: 8, top: 8 }}>
                <CartesianGrid vertical={false} stroke={LINE} />
                <XAxis dataKey="label" tickLine={false} axisLine={false} fontSize={11} interval="preserveStartEnd" />
                <YAxis yAxisId="n" tickLine={false} axisLine={false} fontSize={11} width={40} allowDecimals={false} />
                <YAxis yAxisId="r" orientation="right" tickLine={false} axisLine={false} fontSize={11} width={44} domain={[0, 1]} tickFormatter={(v) => `${Math.round(Number(v) * 100)}%`} />
                <Tooltip cursor={{ fill: 'rgba(11,11,12,0.05)' }} contentStyle={tip}
                  formatter={(v, n) => (n === 'Approval rate' ? [v === null ? '—' : pct(Number(v)), n] : [String(v), n])} />
                <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} formatter={(v) => <span style={{ color: '#4a4a52' }}>{v}</span>} />
                <Bar yAxisId="n" dataKey="received" name="Received" fill={SOFT} radius={[6, 6, 0, 0]} animationDuration={600} />
                <Bar yAxisId="n" dataKey="approved" name="Approved" fill={GOOD} radius={[6, 6, 0, 0]} animationDuration={600} />
                <Bar yAxisId="n" dataKey="declined" name="Declined" fill={BRAND} radius={[6, 6, 0, 0]} animationDuration={600} />
                <Line yAxisId="r" dataKey="approval_rate" name="Approval rate" type="monotone" stroke="#4a4a52" strokeWidth={2} dot={false} connectNulls animationDuration={600} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </Panel>

      <div className="grid grid-cols-[2fr_3fr] gap-4 max-lg:grid-cols-1">
        <Panel title="Where the applications are now" note="Current status of the applications received in this selection.">
          {pipeline.length === 0 ? <p className="text-sm text-muted-foreground">Nothing in this selection.</p> : (
            <ul className="space-y-1.5">
              {pipeline.map((f) => (
                <li key={f.status} className="grid grid-cols-[10rem_1fr_2.5rem] items-center gap-2 text-xs">
                  <span>{statusLabel(f.status)}</span>
                  <span className="h-2 rounded-full bg-line"><span className="block h-2 rounded-full bg-brand" style={{ width: `${(f.applications / pipeMax) * 100}%` }} /></span>
                  <span className="tabular text-right">{f.applications}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="AI recommendation against the decision" note="Final decisions only. The AI recommends; a manager decides.">
          {recs.length === 0 ? <p className="text-sm text-muted-foreground">No decisions in this selection.</p> : (
            <div className="data-table-wrap">
              <table className="data-table">
                <thead><tr><th>AI recommended</th>{outcomes.map((o) => <th key={o}>{statusLabel(o)}</th>)}</tr></thead>
                <tbody>
                  {recs.map((r) => (
                    <tr key={r}><td>{r === 'NONE' ? 'Not assessed' : <StatusPill status={r} />}</td>{outcomes.map((o) => <td key={o} className="tabular">{cell(r, o) || '—'}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>
      </div>

      <div className="space-y-4">
        <Panel title="By employment">
          <SegmentTable first="Employment" rows={a.by_employment} label={(k) => EMPLOYMENT[k] ?? 'Not given'} />
        </Panel>
        <Panel title="By customer type">
          <SegmentTable first="Customer" rows={a.by_relationship} label={statusLabel} />
        </Panel>
      </div>

      <div className="grid grid-cols-[3fr_2fr] gap-4 max-lg:grid-cols-1">
        <Panel title="Decisions by role" note="Referred: sent by the Assistant Manager to the Branch Manager.">
          <div className="data-table-wrap">
            <table className="data-table">
              <thead><tr><th>Decided by</th><th>Approved</th><th>Declined</th><th>Referred</th><th>AI overridden</th></tr></thead>
              <tbody>
                {a.by_role.length === 0 ? <tr><td colSpan={5} className="text-muted-foreground">No decisions in this selection.</td></tr> : a.by_role.map((r) => (
                  <tr key={r.role}><td>{statusLabel(r.role)}</td><td className="tabular">{r.approved}</td><td className="tabular">{r.declined}</td>
                    <td className="tabular">{r.referred}</td><td className="tabular">{r.overrides}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
        <Panel title="Loan book" note="Personal loans released through this app, by approved amount. Simulated: no money moved.">
          <div className="data-table-wrap">
            <table className="data-table">
              <thead><tr><th>Loan size</th><th>Loans</th><th>Amount</th></tr></thead>
              <tbody>
                {b.bands.map((x) => <tr key={x.band}><td>{x.band}</td><td className="tabular">{x.loans}</td><td className="tabular">{x.loans ? inr(x.amount, { compact: true }) : '—'}</td></tr>)}
              </tbody>
            </table>
          </div>
        </Panel>
      </div>

      <p className="text-center text-xs text-muted-foreground">
        {filtered ? 'Filtered. ' : ''}Read from the live workflow at {asOf}; refreshes every 30 seconds. All data is synthetic.
      </p>
    </div>
  )
}
