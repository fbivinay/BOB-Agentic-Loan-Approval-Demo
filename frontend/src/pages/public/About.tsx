import { PublicLayout, Section } from '@/pages/public/PublicLayout'

export function About() {
  return (
    <PublicLayout title="About">
      <div className="max-w-3xl space-y-8 text-ink-2">
        <p className="text-lg leading-relaxed">
          Baroda Lending Desk is a demo of how a bank branch could approve personal loans faster with AI. Staff upload a customer’s
          documents, AI agents read them and check them against the bank’s rules, and a manager makes the final decision.
          From the first enquiry to the money being released, every step happens in one place.
        </p>

        <Section title="What it does">
          <ul className="list-disc space-y-1.5 pl-5">
            <li>Records a customer’s loan enquiry and shows an early estimate of what they can borrow.</li>
            <li>Reads PAN, Aadhaar, payslips and bank statements, and fills in the details automatically.</li>
            <li>Flags anything that does not match, for a person to check.</li>
            <li>Checks eligibility against the bank’s rules and explains the result in plain words.</li>
            <li>Lets a manager approve or decline, then sends the sanction letter by email.</li>
            <li>Tracks the customer’s acceptance, the final checklist and the release of the money.</li>
            <li>Watches the RBI and Bank of Baroda websites every day and updates the rules when they change.</li>
          </ul>
        </Section>

        <Section title="Who uses it">
          <ul className="list-disc space-y-1.5 pl-5">
            <li><strong>Loan Officer:</strong> meets the customer, uploads documents, prepares the file.</li>
            <li><strong>Assistant Manager:</strong> reviews files and approves or declines.</li>
            <li><strong>Branch Manager:</strong> does the same, can change terms, and sees the analytics.</li>
          </ul>
        </Section>

        <Section title="What keeps it safe">
          <ul className="list-disc space-y-1.5 pl-5">
            <li>The AI suggests; a person always decides.</li>
            <li>No one can decide on a file they worked on.</li>
            <li>A full Aadhaar number is never stored or shown to the AI.</li>
            <li>Every action is recorded and cannot be edited later.</li>
          </ul>
        </Section>

        <Section title="Good to know">
          <ul className="list-disc space-y-1.5 pl-5">
            <li>It is a demo with 1,000 made-up customers: 600 who already bank with Bank of Baroda, and 400 who are new to the bank. Their PANs and documents are made up too.</li>
            <li>Interest rates and limits are examples, not Bank of Baroda’s actual policy.</li>
            <li>It runs entirely on free services, at zero cost.</li>
          </ul>
        </Section>
      </div>
    </PublicLayout>
  )
}
