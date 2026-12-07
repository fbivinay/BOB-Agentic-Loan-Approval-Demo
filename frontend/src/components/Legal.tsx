import { useRef, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'

// The Terms & Conditions and the Privacy Policy, opened from Settings in the sidebar. Plain words, and true to how this demo works:
// if the app changes (services, limits, what is kept), change the text here and the date below.
const UPDATED = '7 Dec 2026'
const contact = <Link to="/contact" className="font-medium text-brand underline-offset-2 hover:underline">Contact page</Link>

type Doc = { title: string; intro: string; short: string[]; sections: { title: string; points: ReactNode[] }[] }

export const TERMS: Doc = {
  title: 'Terms & Conditions',
  intro: 'The rules for using Baroda Lending Desk.',
  short: [
    'This is a demo with made-up data. It is not a Bank of Baroda service.',
    'No real loan is given and no real money moves.',
    'The AI only recommends. A manager makes every decision.',
    'Do not enter or upload real personal details or documents.',
  ],
  sections: [
    { title: 'What this is', points: [
      'Baroda Lending Desk shows how a bank branch could handle personal loan applications with the help of AI, from the first enquiry to the disbursement.',
      'It was built as a demonstration. It is not run, approved or endorsed by Bank of Baroda.',
      'It covers personal loans only.',
    ] },
    { title: 'Who can use it', points: [
      'Anyone can try it with the one-click demo logins for the three roles: Loan Officer, Assistant Manager and Branch Manager.',
      'Each role sees only the sections and buttons it is allowed to use.',
    ] },
    { title: 'The logins are shared', points: [
      'Other visitors use the same demo logins. They can see and change what you enter, and you may see their changes.',
      'Everything done with a login is recorded in the audit trail under that login.',
      'Sign out when you finish, especially on a shared computer.',
    ] },
    { title: 'What you enter', points: [
      'Every customer, document, credit history and bank figure in the demo is made up.',
      'Use only sample or test data. Do not type in or upload real names, PAN or Aadhaar numbers, bank statements, salary slips or other real documents.',
      'Upload only loan documents. Nothing harmful, offensive or that you have no right to share.',
    ] },
    { title: 'The AI', points: [
      'The AI reads documents, checks them against the application and the bank\'s published policy, and recommends one of three outcomes. It can be wrong.',
      'Only an Assistant Manager or a Branch Manager can approve or decline. A Loan Officer never can.',
      'A manager never decides a file they started (raised the enquiry or converted it) or worked on. The other manager does.',
      'Check the documents and figures on the screen before you rely on what the AI says.',
    ] },
    { title: 'Loans, money and emails', points: [
      'Sanction letters, loan accounts and disbursements are all simulated. No money is ever moved and no real loan account is opened.',
      'Customers never receive an email. Every email goes to a test inbox.',
      'Rates, charges and limits come from the bank\'s public pages or are marked as assumptions. They are not an offer of a loan.',
    ] },
    { title: 'Fair use', points: [
      'The demo runs on free services, so AI reading, uploads and emails have daily limits. When a limit is reached, that feature waits until the next day.',
      'The server sleeps when nobody is using it. The first page after a quiet spell can take up to a minute.',
      'Do not try to break, overload or get around the security of the system.',
    ] },
    { title: 'Resets and availability', points: [
      'The owner may reset the demo at any time. A reset removes the enquiries, applications, documents and emails that visitors created.',
      'The demo may change, pause or stop without notice. It is offered as it is, with no promise that it will always work or be free of mistakes.',
    ] },
    { title: 'Changes and questions', points: [
      'These terms may be updated. The date at the top shows the latest version. Using the demo means you accept them.',
      'They are governed by the laws of India.',
      <>Questions go through the {contact}.</>,
    ] },
  ],
}

export const PRIVACY: Doc = {
  title: 'Privacy Policy',
  intro: 'How Baroda Lending Desk handles information.',
  short: [
    'Every customer in this demo is made up. Please do not enter real personal details.',
    'Only what the loan work needs is kept, along with a record of who did what.',
    'Uploaded documents are read by Google\'s Gemini AI service.',
    'There are no advertising or tracking cookies, and nothing is sold.',
  ],
  sections: [
    { title: 'What is kept', points: [
      'Demo staff logins: name, email, role, and the password, which the sign-in service stores only in scrambled (hashed) form.',
      'Customers (all made up): name, date of birth, gender, mobile, email, address, PAN, employment, income, existing loans, KYC records and credit history.',
      'Documents uploaded to an application, and the text and figures read from them.',
      'The loan work itself: enquiries, applications, checks, AI recommendations, decisions, loan terms, sanction letters, emails and simulated disbursements.',
      'An audit trail of every step: who did it, and when.',
    ] },
    { title: 'Why it is kept', points: [
      'To run the loan work from enquiry to disbursement.',
      'To show each role only what it may see and do.',
      'To keep a true record of every decision and who made it.',
      'It is not used for advertising and it is never sold.',
    ] },
    { title: 'Who can see it', points: [
      'Signed-in users, each limited to what their role allows. The demo logins are shared, so anyone using a role sees what that role sees.',
      'Every request is checked on the server against the role, and the database itself refuses what a role may not do. A hidden button is not the only lock.',
      'Document files sit in private storage. A link to open one works for one minute only.',
    ] },
    { title: 'Services that handle it', points: [
      'Supabase keeps the database and the files (servers in Japan) and runs the sign-in.',
      'The app\'s server runs on Render (Singapore), and the web pages are served by Vercel.',
      'Google Gemini reads scans and photos of uploaded documents and helps write the assessment summary. Before document text is sent, PAN numbers are swapped for placeholders and full Aadhaar numbers are removed. Scans and photos are sent as images, so this cannot be done for them.',
      'The demo uses Gemini\'s free tier, so Google may use what is sent to improve its services. One more reason to upload only sample documents.',
      'Google BigQuery (United States) keeps workflow events for the Analytics page, with no name, PAN, mobile, email or address, and a copy of the text read from documents, so the same file is never read twice.',
      'Resend sends the emails, always to a test inbox, never to the customer.',
    ] },
    { title: 'How it is kept safe', points: [
      'Passwords are never stored in a readable form.',
      'Your sign-in is remembered in this browser until you sign out. On a shared computer, always sign out.',
      'Decisions, loan terms and the audit trail cannot be changed or deleted in normal use. The database itself enforces this.',
      'Daily limits on uploads, AI use and emails protect the free services from misuse.',
      'No advertising or tracking cookies are used.',
    ] },
    { title: 'How long it is kept', points: [
      'Data stays until the owner resets the demo. A reset removes visitors\' enquiries, applications, documents, emails and the audit entries about them.',
      'A reset keeps the staff logins, the made-up bank data, the policy records, and the text already read from documents.',
    ] },
    { title: 'Your rights', points: [
      'Under India\'s Digital Personal Data Protection Act, 2023, you can ask what personal data is held about you, and ask for it to be corrected or erased.',
      <>If you entered real details by mistake, say so through the {contact} and they will be removed. We aim to reply within 7 days.</>,
      'If you are not satisfied with the reply, you can complain to the Data Protection Board of India.',
    ] },
    { title: 'Changes', points: ['If this policy changes, the date at the top changes too.'] },
  ],
}

/** One of the two documents in a dialog over the page: a short summary first, then numbered sections. */
export function LegalDialog({ doc, onClose }: { doc: Doc | null; onClose: () => void }) {
  const body = useRef<HTMLDivElement>(null)
  return (
    <Dialog open={!!doc} onOpenChange={(o) => !o && onClose()}>
      {doc && (
        // Focus starts on the text (not the Close button), so arrow keys and screen readers begin at the top of the document.
        <DialogContent className="gap-0 overflow-hidden p-0 sm:max-w-2xl" onOpenAutoFocus={(e) => { e.preventDefault(); body.current?.focus() }}>
          <DialogHeader className="border-b px-6 pt-5 pb-4 text-left">
            <DialogTitle className="text-lg">{doc.title}</DialogTitle>
            <DialogDescription>{doc.intro} Last updated {UPDATED}.</DialogDescription>
          </DialogHeader>
          <div ref={body} tabIndex={-1} className="max-h-[65vh] space-y-5 overflow-y-auto px-6 py-5 outline-none!">
            <section className="rounded-xl bg-brand-tint px-4 py-3">
              <h3 className="font-mono text-xs tracking-[0.12em] text-brand uppercase">In short</h3>
              <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">{doc.short.map((s) => <li key={s}>{s}</li>)}</ul>
            </section>
            {doc.sections.map((s, i) => (
              <section key={s.title} className="space-y-2">
                <h3 className="text-[0.95rem] font-semibold">{i + 1}. {s.title}</h3>
                <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-ink-2">{s.points.map((p, j) => <li key={j}>{p}</li>)}</ul>
              </section>
            ))}
          </div>
          <div className="flex justify-end border-t px-6 py-3">
            <DialogClose asChild><Button variant="outline">Close</Button></DialogClose>
          </div>
        </DialogContent>
      )}
    </Dialog>
  )
}
