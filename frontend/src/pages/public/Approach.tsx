import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Bot, Braces, Cloud, Database, FileSearch, FileText, FolderLock, Gavel, Globe, Landmark, Layers, Lock, ScanSearch,
  Sparkles, Table2, UserCheck, type LucideIcon,
} from 'lucide-react'
import { PublicLayout } from '@/pages/public/PublicLayout'

const still = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches

// Adds `is-in` to every `.reveal` inside the page the first time it scrolls into view.
function useReveal() {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const els = ref.current?.querySelectorAll('.reveal') ?? []
    const io = new IntersectionObserver((entries) => entries.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add('is-in'); io.unobserve(e.target) }
    }), { threshold: 0.2 })
    els.forEach((el) => io.observe(el))
    return () => io.disconnect()
  }, [])
  return ref
}

/** A dot that travels along a path, forever. Nothing moves when the reader asked for less motion. */
function Flow({ d, dur = 2.4, delay = 0, color = 'var(--brand)', dots = 2 }: { d: string; dur?: number; delay?: number; color?: string; dots?: number }) {
  return (
    <g>
      <path d={d} className="flow-line" />
      {!still && Array.from({ length: dots }, (_, i) => (
        <circle key={i} r="4" fill={color}>
          <animateMotion dur={`${dur}s`} begin={`-${delay + (i * dur) / dots}s`} repeatCount="indefinite" path={d} />
        </circle>
      ))}
    </g>
  )
}

/** A rounded node: icon on top, a title and one short line. `on` lights it up for the current story step. */
function Node({ x, y, w, h, icon: Icon, title, line, tone = 'plain', className, on }: {
  x: number; y: number; w: number; h: number; icon: LucideIcon; title: string; line?: string
  tone?: 'plain' | 'brand' | 'good' | 'locked'; className?: string; on?: boolean
}) {
  return (
    <g className={`node node--${tone} ${on ? 'is-on' : ''} ${className ?? ''}`} transform={`translate(${x} ${y})`}>
      <rect width={w} height={h} rx="16" />
      <Icon x={w / 2 - 13} y={h / 2 - (line ? 34 : 24)} width={26} height={26} className="node__icon" />
      <text x={w / 2} y={h / 2 + (line ? 12 : 22)} className="node__title">{title}</text>
      {line && <text x={w / 2} y={h / 2 + 30} className="node__line">{line}</text>}
    </g>
  )
}

/* ---------------------------------------------------------------- Act 1, part 1: what data we have -- */

function TablePic() {
  return (
    <svg viewBox="0 0 120 80" className="pic">
      {[0, 1, 2, 3].map((r) => (
        <g key={r} className="pic-row" style={{ animationDelay: `${r * 0.35}s` }}>
          {[0, 1, 2].map((c) => <rect key={c} x={8 + c * 36} y={8 + r * 17} width="32" height="12" rx="3" />)}
        </g>
      ))}
    </svg>
  )
}
function JsonPic() {
  return (
    <svg viewBox="0 0 120 80" className="pic">
      <text x="6" y="48" className="pic-brace">{'{'}</text>
      {[0, 1, 2].map((r) => <rect key={r} x={30} y={18 + r * 18} width={64 - r * 14} height="8" rx="4" className="pic-type" style={{ animationDelay: `${r * 0.5}s` }} />)}
      <text x="100" y="48" className="pic-brace">{'}'}</text>
    </svg>
  )
}
function DocPic() {
  return (
    <svg viewBox="0 0 120 80" className="pic">
      <rect x="38" y="4" width="44" height="72" rx="5" className="pic-paper" />
      {[0, 1, 2, 3, 4].map((r) => <rect key={r} x="45" y={14 + r * 11} width={30 - (r % 2) * 10} height="4" rx="2" className="pic-ink" />)}
      {!still && <rect x="34" y="6" width="52" height="3" rx="1.5" className="pic-scan" />}
    </svg>
  )
}

const KINDS = [
  { pic: <TablePic />, icon: Table2, title: 'Structured', what: 'Customers, accounts, loans, repayments, credit scores', real: false, from: '600 existing + 400 new customers' },
  { pic: <JsonPic />, icon: Braces, title: 'Semi-structured', what: 'Bank rules cut into passages, app events, AI answers', real: true, from: 'Bank of Baroda and RBI websites' },
  { pic: <DocPic />, icon: FileText, title: 'Unstructured', what: 'PAN, Aadhaar (masked), payslips, bank statements', real: false, from: 'Test documents we made' },
]

function DataKinds() {
  return (
    <ul className="grid grid-cols-3 gap-4">
      {KINDS.map(({ pic, icon: Icon, title, what, real, from }, i) => (
        <li key={title} className="reveal kind" style={{ transitionDelay: `${i * 120}ms` }}>
          <div className="kind__pic">{pic}</div>
          <p className="flex items-center gap-2 font-semibold"><Icon className="size-4 text-brand" />{title}</p>
          <p className="text-sm text-ink-2">{what}</p>
          <p className={`kind__tag ${real ? 'kind__tag--real' : ''}`}>{real ? 'Real, public' : 'Synthetic'} · {from}</p>
        </li>
      ))}
    </ul>
  )
}

/* ---------------------------------------------------------------- Act 1, part 2: where it is stored -- */

function StorageDiagram() {
  return (
    <svg viewBox="0 0 1000 360" className="story-svg" role="img"
      aria-label="Structured and semi-structured data go to BigQuery on Google Cloud. Uploaded documents go to Supabase file storage, and live work sits in the Supabase database.">
      <Flow d="M 210 60 C 300 60, 320 95, 400 95" />
      <Flow d="M 210 180 C 300 180, 320 110, 400 110" delay={0.5} />
      <Flow d="M 210 300 C 300 300, 320 300, 400 300" delay={1} />
      <Flow d="M 690 258 L 690 172" dur={1.8} dots={1} color="var(--ink-3)" />

      <Node x={10} y={22} w={200} h={76} icon={Landmark} title="Structured" line="bank records" className="pop" />
      <Node x={10} y={142} w={200} h={76} icon={Braces} title="Semi-structured" line="rules, events" className="pop" />
      <Node x={10} y={262} w={200} h={76} icon={FileText} title="Unstructured" line="uploaded files" className="pop" />

      <g className="pop">
        <rect x="400" y="14" width="590" height="158" rx="22" className="home home--gcp" />
        <Cloud x={420} y={28} width={22} height={22} className="node__icon" />
        <text x="450" y="45" className="home__label">Google Cloud · BigQuery</text>
        <text x="695" y="92" className="home__big">The lakehouse</text>
        <text x="695" y="120" className="node__line">history, credit data, bank rules, document text, dashboard numbers</text>
        <text x="695" y="146" className="node__line">for analysis and for the agents</text>
      </g>
      <g className="pop">
        <rect x="400" y="190" width="590" height="160" rx="22" className="home home--supa" />
        <Database x={420} y={204} width={22} height={22} className="node__icon" />
        <text x="450" y="221" className="home__label">Supabase</text>
        <Node x={420} y={240} w={260} h={96} icon={Database} title="Database" line="live work: applications, decisions" />
        <Node x={710} y={240} w={260} h={96} icon={FolderLock} title="Private file storage" line="the uploaded PDFs and photos" />
      </g>
      <text x="700" y="186" className="node__line home__hint">document text and events copied up</text>
    </svg>
  )
}

/* ---------------------------------------------------------------- Act 1, part 3: how it is cleaned -- */

function CleaningDiagram({ at }: { at: number }) {
  const inputs = [
    { icon: Landmark, title: 'Bank records', line: 'synthetic' },
    { icon: Globe, title: 'Bank rules', line: 'real, public' },
    { icon: FileText, title: 'Document text', line: 'Aadhaar blanked' },
  ]
  const layers = [
    { x: 290, icon: Database, title: 'Raw', line: 'copied as it came' },
    { x: 470, icon: Layers, title: 'Clean', line: 'worked out, joined' },
    { x: 650, icon: Sparkles, title: 'Gold', line: 'ready to use' },
  ]
  return (
    <svg viewBox="0 0 1000 380" className="story-svg" role="img"
      aria-label="Data lands raw, is cleaned, and becomes gold: one record per customer. The answer key sits apart, locked.">
      {inputs.map((s, i) => (
        <g key={s.title}>
          <Flow d={`M 200 ${80 + i * 110} C 245 ${80 + i * 110}, 245 190, 290 190`} delay={i * 0.4} />
          <Node x={10} y={42 + i * 110} w={190} h={76} icon={s.icon} title={s.title} line={s.line} className="pop" />
        </g>
      ))}
      <rect x="276" y="30" width="528" height="320" rx="24" className="lake lake--strong" />
      <text x="540" y="56" className="lake__label">BigQuery lakehouse</text>
      <Flow d="M 440 190 L 470 190" dur={1.2} dots={1} />
      <Flow d="M 620 190 L 650 190" dur={1.2} dots={1} delay={0.4} />
      {layers.map((l, i) => (
        <g key={l.title}>
          <Node x={l.x} y={80} w={150} h={220} icon={l.icon} title={l.title} line={l.line} tone={i === 2 ? 'brand' : 'plain'} className="pop" on={at === i} />
          {[0, 1, 2].map((r) => (
            <rect key={r} x={l.x + 22} y={252 + r * 12} width={106 - r * 18 + i * 6} height="6" rx="3" className="bar" style={{ animationDelay: `${i * 0.5 + r * 0.15}s` }} />
          ))}
        </g>
      ))}
      <g className="pop">
        <Node x={840} y={110} w={150} h={160} icon={Lock} title="Answer key" line="app cannot open" tone="locked" on={at === 3} />
        <path d="M 812 190 L 836 190" className="cut" />
      </g>
    </svg>
  )
}

/* ---------------------------------------------------------------------------- Act 2: the agents -- */

function AgentsDiagram({ at }: { at: number }) {
  return (
    <svg viewBox="0 0 1000 420" className="story-svg" role="img"
      aria-label="An application uploaded by a loan officer is read by the document agent, checked by the assessment agent against the bank's rules, and decided by a manager. Both agents read the gold layer.">
      <Flow d="M 170 180 L 230 180" />
      <Flow d="M 410 180 L 470 180" delay={0.6} />
      <Flow d="M 650 180 L 750 180" delay={1.2} color="var(--good)" />
      <Flow d="M 560 92 L 560 120" dur={1.4} dots={1} />
      {[320, 560].map((x, i) => <Flow key={x} d={`M ${x} 330 L ${x} 250`} dur={1.6} delay={i * 0.5} dots={1} />)}

      <g className="pop">
        <Node x={20} y={120} w={150} h={120} icon={FileSearch} title="Loan officer" line="uploads documents" on={at === 0} />
        {!still && <rect x="40" y="134" width="110" height="3" rx="1.5" className="scan" />}
      </g>
      <Node x={230} y={110} w={180} h={140} icon={ScanSearch} title="Reader agent" line="reads every document" tone="brand" className="pop" on={at === 1} />
      <Node x={470} y={110} w={180} h={140} icon={Bot} title="Checker agent" line="applies bank rules" tone="brand" className="pop" on={at === 2} />
      <Node x={470} y={10} w={180} h={82} icon={Globe} title="Rule watcher" className="pop pulse" on={at === 2} />
      <g className="pop">
        <Node x={750} y={100} w={230} h={160} icon={UserCheck} title="Manager" line="approves or declines" tone="good" on={at === 3} />
        <g transform="translate(940 118)">
          <g className="stamp"><circle r="24" /><Gavel x={-11} y={-11} width={22} height={22} /></g>
        </g>
      </g>

      <rect x="20" y="330" width="960" height="70" rx="20" className="lake" />
      <Sparkles x={282} y={352} width={24} height={24} className="node__icon" />
      <text x="510" y="370" className="lake__label">Gold: the customer view from Act 1</text>
    </svg>
  )
}

/* ---------------------------------------------------------------------------------- page parts -- */

/** A diagram that lights up one step at a time, with the steps to read out underneath. Hover a step to hold it. */
function Steps({ steps, children }: { steps: string[]; children: (at: number) => ReactNode }) {
  const [at, setAt] = useState(0)
  const [paused, setPaused] = useState(false)
  useEffect(() => {
    if (still || paused) return
    const t = setInterval(() => setAt((a) => (a + 1) % steps.length), 3200)
    return () => clearInterval(t)
  }, [paused, steps.length])
  return (
    <>
      <div className="reveal story-stage">{children(at)}</div>
      <ol className="reveal story-steps" style={{ gridTemplateColumns: `repeat(${steps.length}, 1fr)` }} onMouseLeave={() => setPaused(false)}>
        {steps.map((s, i) => (
          <li key={s}>
            <button type="button" className={i === at ? 'is-on' : ''} aria-pressed={i === at}
              onMouseEnter={() => { setPaused(true); setAt(i) }} onFocus={() => { setPaused(true); setAt(i) }} onClick={() => setAt(i)}>
              <span className="story-steps__n">{i + 1}</span>{s}
            </button>
          </li>
        ))}
      </ol>
    </>
  )
}

function ActHead({ n, title }: { n: number; title: string }) {
  return (
    <header className="reveal">
      <p className="eyebrow">Act {n}</p>
      <h2 className="display mt-1">{title}</h2>
    </header>
  )
}

function Part({ n, title, children }: { n: string; title: string; children: ReactNode }) {
  return (
    <div className="space-y-4">
      <h3 className="reveal part-head"><span>{n}</span>{title}</h3>
      {children}
    </div>
  )
}

export function Approach() {
  const ref = useReveal()
  return (
    <PublicLayout title="Data Approach">
      <div ref={ref} className="space-y-14">
        <div className="story-progress" aria-hidden />

        <section id="act-1" className="act space-y-10">
          <Part n="A" title="What data we have">
            <DataKinds />
          </Part>
          <Part n="B" title="Where it is stored">
            <div className="reveal story-stage"><StorageDiagram /></div>
          </Part>
          <Part n="C" title="How it is cleaned">
            <Steps steps={[
              'Raw: copied in exactly as it came.',
              'Clean: salary per month, late payments, rules cut into passages.',
              'Gold: one record per customer, ready to use.',
              'Answer key: locked. The app can’t open it, so the AI is tested fairly.',
            ]}>{(at) => <CleaningDiagram at={at} />}</Steps>
          </Part>
        </section>

        <section id="act-2" className="act space-y-5">
          <ActHead n={2} title="Agents do the work, people decide" />
          <Steps steps={[
            'At the branch, a loan officer uploads the customer’s documents.',
            'The reader agent reads them and shows where each value came from.',
            'The checker agent applies the bank’s latest rules and explains why.',
            'A manager approves or declines. People make the final call.',
          ]}>{(at) => <AgentsDiagram at={at} />}</Steps>
        </section>
      </div>
    </PublicLayout>
  )
}
