// The diagrams from docs/ARCHITECTURE.md, kept in step with it. Fixed text in the source: nothing user-supplied.

export const SYSTEM = `flowchart LR
  subgraph Staff["Branch staff (desktop browser)"]
    LO[Loan Officer]
    AM[Assistant Manager]
    BM[Branch Manager]
  end
  FE["Vite staff app<br/>(Vercel Hobby)"]
  API["FastAPI backend<br/>(Render free)"]
  SB[("Supabase<br/>Auth, Postgres workflow + audit,<br/>private Storage buckets")]
  BQ[("BigQuery sandbox lakehouse<br/>lh_raw / lh_curated / lh_gold<br/>(lh_truth isolated)")]
  GEM["Gemini Developer API<br/>(reading scans, extraction, policy facts, explanations)"]
  RS["Resend<br/>(approval and disbursement emails)"]
  GHA["GitHub Actions<br/>(hourly drain, daily policy monitor)"]
  SRC["Official sources<br/>RBI Master Directions + feed,<br/>Bank of Baroda pages"]

  Staff --> FE -->|Supabase JWT| API
  API --> SB
  API -->|app identity, no ground truth| BQ
  API -->|text, PANs redacted| GEM
  API --> RS
  GHA -->|internal token| API
  API -->|allow-listed hosts only| SRC`

export const LIFECYCLE = `sequenceDiagram
  autonumber
  actor LO as Loan Officer
  participant SYS as System / agents
  actor REV as Assistant or Branch Manager
  participant CUS as Customer
  LO->>LO: Enquiry: search the customer, indicative figures, missing documents
  LO->>SYS: Convert to an application, intake (KYC details, frozen checklist)
  LO->>SYS: Upload documents (private bucket, type checked)
  SYS->>SYS: Document graph: text by one labelled method, Gemini fields with quotes
  LO->>SYS: Review and confirm fields, resolve discrepancies, attest
  SYS->>SYS: Assessment graph: customer 360, policy engine, policy citations, explanation
  SYS-->>LO: AI_ASSESSED: recommendation only
  LO->>REV: Forward with a note
  REV->>REV: Claim (or Branch Manager take-over), review, adjust terms (Branch Manager)
  REV->>SYS: Decide: approve / decline (reason) / refer (Branch Manager)
  SYS->>SYS: Sanction pack (letter, KFS, EMI schedule), SANCTIONED
  SYS-->>CUS: Approval email with the three PDFs (redirected to a test inbox)
  LO->>SYS: Customer acceptance, pre-disbursement checklist
  REV->>SYS: Release (anyone, once approved): disbursement
  SYS-->>CUS: Disbursement confirmation email`

export const DOCUMENT_GRAPH = `flowchart LR
  U[Upload] --> T{Text method}
  T -->|born-digital PDF| E[EMBEDDED_TEXT]
  T -->|degraded document| D[Prepared data<br/>never evidence]
  T -->|scan or photo| V[GEMINI_VISION: Gemini reads the image,<br/>page text + value + page + quote]
  E --> R[Redact PANs] --> G[Gemini: fixed schema,<br/>value + page + quote]
  G & V --> C[Check: quote on page,<br/>value in quote, normalise]
  C --> F[Fields: AI_EXTRACTED<br/>flagged ones need a person]
  F --> H[Loan Officer confirms or corrects<br/>verifies, resolves discrepancies, attests]`

export const ASSESSMENT_GRAPH = `flowchart LR
  A[load_application<br/>verified docs, frozen rule set] --> B[load_credit_record<br/>customer 360 by ID, or PAN + DOB]
  B --> C[gather_evidence<br/>income and obligations, with sources]
  C --> D[evaluate_policy<br/>deterministic engine, 15 rules]
  D --> E[retrieve_policy<br/>BM25 over official sources, citations]
  E --> F[write_summary<br/>Gemini; rejected if a number is invented<br/>or it speaks as the decider]
  F --> G[app_record_assessment<br/>recommendation only]`

export const MONITOR = `flowchart LR
  S[Watchlist + RBI feed] --> F[Conditional fetch<br/>allow-listed hosts]
  F --> A[Layer A: document change]
  A --> B[Layer B: Gemini facts with quotes]
  B --> C[Layer C: human-maintained<br/>fact to rule map]
  C --> R[Change report + proposals]
  R --> Q[Only for everyone or the matching group,<br/>no conflicting figures]
  Q --> H[System drafts a rule set<br/>with the one change]
  H --> T[Golden cases run]
  T --> X[Activated automatically if they pass<br/>otherwise Not applied]`
