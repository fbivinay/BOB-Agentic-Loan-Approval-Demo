# Baroda Lending Desk

A demo of how a bank branch could approve personal loans faster with AI.
Staff upload a customer's documents, AI agents read and check them against the bank's rules, and a manager makes the final decision.

**Try it:** https://baroda-lending-desk.vercel.app

> The free server sleeps when nobody uses it. The first sign-in can take up to a minute while it wakes up.

---

## 1. Sign in with a demo role

Pick one of the three roles on the sign-in page. One click, no username or password needed.

| Role | What they do |
|---|---|
| **Loan Officer** | Meets the customer, uploads documents, prepares the file |
| **Assistant Manager** | Reviews the file, approves or declines, or sends it to the Branch Manager |
| **Branch Manager** | Does the same, and can also change the loan terms |

![Sign in](docs/readme/1-sign-in.gif)

## 2. Use the test data

The [`test data`](test%20data) folder has ready-made customers with their documents (PAN, masked Aadhaar, salary slips, bank statement).

- **Existing customers** already bank with Bank of Baroda. **New customers** do not.
- Each customer comes twice: **proper documents**, and **documents with a problem** (for example a misspelt name or a wrong date of birth) so you can see the AI catch it.
- Every customer folder has a short README: the customer ID to search, the loan to ask for, and which file goes where.

Good first customer: `Existing customers / With CIBIL / 1 Salaried private / Proper documents - Deepa Salian BOB-C0002`.

## 3. Raise an enquiry (Loan Officer)

**Enquiries → New enquiry.** Search the customer ID, enter the loan amount and press **Check CIBIL score**.
Upload the documents: each has its own row. The 6-month bank statement, PAN card and ID proof are required; salary slips and income tax returns are optional. A green **Uploaded** tick shows next to each one.
Press **Save draft and check**. The AI reads each document and ticks every step as it really happens (reading, matching with the customer's record, comparing with the bank statement), showing what it found. Then it shows how much the customer can borrow, at what rate and EMI.

![Raise an enquiry](docs/readme/2-enquiry.gif)

## 4. Convert it to an application and forward it (Loan Officer)

**Convert to application** (the steps tick live as the documents move across) **→ Complete intake.** On **Documents**, press **Attest documents complete**. The AI then assesses the file and gives its recommendation.
On **Decision**, press **Forward for review**. The file now waits for a manager.

![Convert and forward](docs/readme/3-application.gif)

## 5. Review it (Assistant Manager)

Sign in as **Assistant Manager**, open the application and press **Claim**. Now you can **approve**, **decline**, or, if the terms need changing, **Forward to Branch Manager** with a note.

![Assistant Manager](docs/readme/4-assistant-manager.gif)

## 6. Decide it (Branch Manager)

Sign in as **Branch Manager**, open the file and **Claim** it. You can adjust the terms, refer it back, decline, or approve. Here the manager approves the smaller loan the AI recommended.
After approval the **sanction letter** is created and emailed (to a test inbox), and the file moves on to disbursement.

![Branch Manager](docs/readme/5-branch-manager.gif)

> **Four eyes:** whoever prepared a file can never approve it. The AI only recommends; a person always decides.

## 7. Pages anyone can read

The links under the sign-in form open without signing in.

| Page | What it shows |
|---|---|
| **Approach** | The data story: what data we have, where it is stored, how it is cleaned, and how the agents use it |
| **Architecture** | The tech stack, step by step, and who may do what |
| **Bank Policy** | The RBI and Bank of Baroda pages the rules come from, and the rule changes found so far |
| **About** | The project in one page |
| **FAQ** | 15 short answers to common questions |
| **Contact** | How to reach the author |

![Public pages](docs/readme/6-public-pages.gif)

---

## Good to know

- **Demo only.** All 1,000 customers (600 existing, 400 new to the bank) and their documents are made up. Rates and limits are examples, not Bank of Baroda's policy.
- **Shared.** Everyone uses the same demo, so you may see other visitors' files.
- **Zero cost.** Everything runs on free services: Vercel, Render, Supabase, Google BigQuery, Gemini, Resend and GitHub Actions.
