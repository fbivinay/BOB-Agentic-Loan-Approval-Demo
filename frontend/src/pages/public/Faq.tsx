import { PublicLayout } from '@/pages/public/PublicLayout'

const QA: [string, string][] = [
  ['What is this project?',
    'A demo of a bank branch’s personal loan desk. AI agents read and check the customer’s documents, and a manager makes the decision, from the first enquiry to the money being released. It runs on free services, at zero cost.'],
  ['Does the AI approve loans?',
    'No. It gives one of three recommendations: recommended for approval, refer for further review, or potentially ineligible. Only an Assistant Manager or Branch Manager can approve or decline, and the database blocks anyone else.'],
  ['Who are the customers in the demo?',
    'There are 1,000 made-up customers, with made-up PANs and documents. 600 already bank with Bank of Baroda, so the bank already has their accounts, salary and loans. 400 are new to the bank, so everything about them comes from the documents they bring. In both groups, some have a long credit history, some very little and some none.'],
  ['Is this Bank of Baroda’s actual policy?',
    'No. The rules are read from public RBI and Bank of Baroda pages and quote them, but rates and limits are demo examples, labelled as such.'],
  ['Where does the credit score come from?',
    'There is no real CIBIL check. Each PAN gets a simulated credit profile that stays the same for the whole month.'],
  ['How are documents read?',
    'A digital PDF is read from its own text; a scan or photo is read by Gemini. Every value must quote the line it came from, or it is not trusted.'],
  ['What if something does not match?',
    'It is flagged, and a person checks it. A document read cleanly that matches the application is verified by the AI on its own.'],
  ['Is the Aadhaar number safe?',
    'Yes. A full Aadhaar number is blanked out as soon as a document is read. It is never stored, and the AI never sees it.'],
  ['Who works out eligibility and the EMI?',
    'Plain code, not the AI. A versioned rule set calculates eligibility, EMI and APR. The AI only explains the result, and may not invent numbers.'],
  ['How do the bank rules stay up to date?',
    'Every day the system reads the RBI and Bank of Baroda pages. A change is applied only if every test case still passes. Files already in progress keep the rules they started with.'],
  ['Can the same person prepare a file and approve it?',
    'No. Whoever raised, uploaded, verified or forwarded a file can never decide it. Another manager does.'],
  ['Where is the data stored?',
    'History and analytics are in Google BigQuery, the lakehouse. Live applications, decisions and uploaded files are in Supabase.'],
  ['Where do the emails go?',
    'Approval emails (with the sanction letter) and decline emails are sent through Resend to a test inbox. Real customers never receive anything.'],
  ['Why is the first page load slow?',
    'The backend runs on a free server that sleeps after 15 idle minutes. The sign-in page wakes it, which can take up to a minute.'],
  ['Can I try it?',
    'Yes. The sign-in page has one-click logins for all three roles. Everyone shares the same demo, so you may see other visitors’ changes.'],
]


export function Faq() {
  return (
    <PublicLayout title="FAQ">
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
