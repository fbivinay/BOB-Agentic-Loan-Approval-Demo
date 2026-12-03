-- The bank's own statement of each existing customer's Bank of Baroda account, month by month (12 months): what an existing customer's
-- account really shows. When staff tick "salary credited to this account", the declared income is checked against the last 6 months here,
-- and the assessment reads its income from here. Only some customers are paid into this bank; the rest show no salary credits.

CREATE TABLE bank_account_statements (
  customer_id         text NOT NULL,
  account_id          text NOT NULL,
  month               date NOT NULL CHECK (extract(day FROM month) = 1),
  salary_credits      numeric(14, 2) NOT NULL DEFAULT 0 CHECK (salary_credits >= 0),  -- salary, pension or business receipts
  salary_credit_count integer NOT NULL DEFAULT 0 CHECK (salary_credit_count >= 0),
  salary_from         text,                                                          -- the payer as printed on the credit
  other_credits       numeric(14, 2) NOT NULL DEFAULT 0 CHECK (other_credits >= 0),
  emi_debits          numeric(14, 2) NOT NULL DEFAULT 0 CHECK (emi_debits >= 0),
  other_debits        numeric(14, 2) NOT NULL DEFAULT 0 CHECK (other_debits >= 0),
  closing_balance     numeric(14, 2) NOT NULL,
  PRIMARY KEY (customer_id, month)
);

ALTER TABLE bank_account_statements ENABLE ROW LEVEL SECURITY;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN REVOKE ALL ON bank_account_statements FROM anon; END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN REVOKE ALL ON bank_account_statements FROM authenticated; END IF;
END $$;
