import { PublicLayout } from '@/pages/public/PublicLayout'

const QA: [string, string][] = [
  ['Does the AI approve loans?',
    'No. The AI reads documents, checks them, finds the relevant policy passages and recommends one of three outcomes. Only an Assistant Manager or a Branch Manager can approve or decline, and the database refuses any decision that does not come from them. Every recommendation is shown as "AI recommendation, human decides".'],
  ['What does "Prepared data" mean?',
    'Some documents are deliberately degraded scans. Their values are prepared in advance and labelled exactly like that. It is never treated as evidence: a person confirms or keys every value.'],
  ['How are documents read and checked?',
    'Born-digital PDFs are read from their own text layer; scans and photos are read by Gemini from the image. When every value is read cleanly and the name, date of birth, PAN and income match the application, the AI verifies the document itself. Anything that differs goes to a person.'],
  ['Where do the policy figures come from?',
    'From a versioned rule set. Each figure is labelled either as an assumption or as verified, with a quote from the official Bank of Baroda or RBI page. A daily monitor compares the official pages with the rules; what it finds is listed on the public Policy page.'],
  ['Who can change a rule?',
    'The system, from the official sources. Each change the monitor finds becomes a candidate rule set; it goes live only if the golden test cases pass, and a figure meant for one group (for example metro branches) or two sources that disagree is never applied. Applications already in progress keep the version frozen at their intake.'],
  ['Why might the first page load be slow?',
    'The backend runs on a free server that sleeps after fifteen idle minutes. The sign-in page wakes it, which can take up to a minute.'],
  ['Where do the emails go?',
    'Every approval and disbursement email is redirected to a test inbox. The intended address is named in the message, and the customers never receive anything.'],
  ['Can I try it?',
    'Yes. The sign-in page has one-click logins for the three roles. Anyone can use them, so what you see may include other visitors\' changes; the owner can reset the data.'],
]

export function Faq() {
  return (
    <PublicLayout eyebrow="FAQ" title="Questions people ask">
      <div className="max-w-3xl space-y-3">
        {QA.map(([q, a]) => (
          <details key={q} className="card group">
            <summary className="cursor-pointer list-none text-sm font-medium marker:hidden">
              <span className="mr-2 inline-block text-brand transition-transform group-open:rotate-90">›</span>{q}
            </summary>
            <p className="mt-2 text-sm leading-relaxed text-ink-2">{a}</p>
          </details>
        ))}
      </div>
    </PublicLayout>
  )
}
