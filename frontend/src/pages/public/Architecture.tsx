import { useEffect, useState } from 'react'
import { Landmark, Users } from 'lucide-react'
import {
  siDocker, siFastapi, siGithub, siGithubactions, siGmail, siGooglebigquery, siGooglegemini, siLanggraph, siReact, siRender,
  siResend, siSupabase, siVercel, type SimpleIcon,
} from 'simple-icons'
import { PublicLayout, Section } from '@/pages/public/PublicLayout'
import { cn } from '@/lib/utils'

// Who may do what, as the database enforces it today (role_permissions plus the four-eyes guards, migrations 0015–0038).
const MATRIX: [string, boolean, boolean, boolean][] = [
  ['Raise an enquiry, upload and verify documents, forward the file', true, true, true],
  ['Approve or decline (never a file you worked on)', false, true, true],
  ['Refer a file to the Branch Manager, with a note', false, true, false],
  ['Take over a file, change the terms with a reason', false, false, true],
  ['After approval: record acceptance, checklist, release the money', true, true, true],
  ['Analytics', false, false, true],
]

type Logo = SimpleIcon | typeof Users
type Tool = { logo: Logo; name: string; lines: [string, string] }
type Stage = { label: string; tools: Tool[] }

// Follow one loan through the stack, in the order the data moves.
const STAGES: Stage[] = [
  { label: 'People', tools: [{ logo: Users, name: 'Branch staff', lines: ['Loan officer and managers.', 'Work in a desktop browser.'] }] },
  { label: 'Show', tools: [
    { logo: siVercel, name: 'Vercel', lines: ['Hosts the staff app.', 'Redeploys on every push.'] },
    { logo: siReact, name: 'React · Vite', lines: ['Every screen and chart.', 'Fast, typed, animated.'] },
  ] },
  { label: 'Sign in', tools: [{ logo: siSupabase, name: 'Supabase Auth', lines: ['Staff sign in here.', 'Roles come from the database.'] }] },
  { label: 'Serve', tools: [
    { logo: siRender, name: 'Render', lines: ['Runs the backend.', 'Free tier, wakes on request.'] },
    { logo: siFastapi, name: 'FastAPI', lines: ['The only door to data and AI.', 'Checks every permission.'] },
  ] },
  { label: 'Think', tools: [
    { logo: siLanggraph, name: 'LangGraph', lines: ['Runs the reader and checker agents.', 'Every step logged.'] },
    { logo: siGooglegemini, name: 'Gemini API', lines: ['Reads scans, explains decisions.', 'Sees no full Aadhaar.'] },
  ] },
  { label: 'Store', tools: [
    { logo: siSupabase, name: 'Supabase Postgres', lines: ['Live applications and decisions.', 'Append-only audit trail.'] },
    { logo: siSupabase, name: 'Supabase Storage', lines: ['Uploaded PDFs and photos.', 'Private buckets only.'] },
    { logo: siGooglebigquery, name: 'Google BigQuery', lines: ['The lakehouse: raw, clean, gold.', 'Answer key locked away.'] },
  ] },
  { label: 'Notify', tools: [
    { logo: siResend, name: 'Resend', lines: ['Sends sanction and decision emails.', 'With the PDFs attached.'] },
    { logo: siGmail, name: 'Mail inbox', lines: ['Where the emails land.', 'A test inbox for the demo.'] },
  ] },
  { label: 'Automate', tools: [
    { logo: siGithubactions, name: 'GitHub Actions', lines: ['Hourly: copies events to BigQuery.', 'Daily: watches the bank’s rules.'] },
    { logo: Landmark, name: 'RBI · Bank of Baroda', lines: ['Official pages, read daily.', 'Changes become proposals.'] },
    { logo: siGithub, name: 'GitHub', lines: ['All the code lives here.', 'A push deploys everything.'] },
    { logo: siDocker, name: 'Docker', lines: ['Tests only, never live.', 'A throwaway database for each run.'] },
  ] },
]

function LogoMark({ logo }: { logo: Logo }) {
  if ('path' in logo) {
    return (
      <svg viewBox="0 0 24 24" className="size-6" role="img" aria-label={logo.title}>
        <path d={logo.path} fill={`#${logo.hex}`} />
      </svg>
    )
  }
  const Icon = logo
  return <Icon className="size-6 text-brand" />
}

function Connector({ dir }: { dir: 'right' | 'left' | 'down' }) {
  return <span className={`stack-link stack-link--${dir}`} aria-hidden><i /><i /></span>
}

export function Architecture() {
  const [at, setAt] = useState(0)
  useEffect(() => {
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const t = setInterval(() => setAt((a) => (a + 1) % STAGES.length), 2400)
    return () => clearInterval(t)
  }, [])
  return (
    <PublicLayout title="Tech Stack">
      <ol className="stack-flow">
        {STAGES.map((s, i) => {
          const row = i < 4 ? 1 : 2
          const col = row === 1 ? i + 1 : 8 - i // second row runs right to left, like a snake
          return (
            <li key={s.label} className={cn('stack-stage', i <= at && 'is-past', i === at && 'is-on')}
              style={{ gridRow: row, gridColumn: col, animationDelay: `${i * 90}ms` }}>
              <p className="stack-stage__head"><span>{i + 1}</span>{s.label}</p>
              <div className="space-y-3">
                {s.tools.map((t) => (
                  <div key={t.name} className="stack-card">
                    <span className="stack-card__logo"><LogoMark logo={t.logo} /></span>
                    <div>
                      <p className="font-semibold">{t.name}</p>
                      <p className="text-sm text-ink-2">{t.lines[0]}<br />{t.lines[1]}</p>
                    </div>
                  </div>
                ))}
              </div>
              {i < 3 && <Connector dir="right" />}
              {i === 3 && <Connector dir="down" />}
              {i > 3 && i < 7 && <Connector dir="left" />}
            </li>
          )
        })}
      </ol>
      <Section title="Who may do what">
        <div className="data-table-wrap">
          <table className="data-table">
            <thead><tr><th>Action</th><th>Loan Officer</th><th>Assistant Manager</th><th>Branch Manager</th></tr></thead>
            <tbody>
              {MATRIX.map(([what, ...who]) => (
                <tr key={what}>
                  <td className="whitespace-normal!">{what}</td>
                  {who.map((v, i) => <td key={i} className="text-center">{v ? '✔' : ''}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ul className="grid max-w-4xl list-disc gap-1 pl-5 text-sm text-ink-2">
          <li><strong>Four eyes:</strong> whoever raised, uploaded, verified or forwarded a file can never decide it. Another manager does.</li>
          <li><strong>Bank rule changes:</strong> no one switches them on by hand. A change goes live by itself only if every test case passes.</li>
        </ul>
      </Section>
    </PublicLayout>
  )
}
