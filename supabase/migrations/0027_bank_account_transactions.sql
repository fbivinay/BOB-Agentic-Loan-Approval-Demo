-- The lines behind each month of an existing customer's Bank of Baroda statement (bank_account_statements is their monthly total):
-- each credit and debit with its date, narration and running balance, so a statement can be printed and checked by hand, and the
-- largest credit of a month shown when no salary is paid in.

CREATE TABLE bank_account_transactions (
  customer_id  text NOT NULL,
  account_id   text NOT NULL,
  seq          integer NOT NULL,          -- order within the customer's statement
  txn_date     date NOT NULL,
  narration    text NOT NULL,
  kind         text NOT NULL CHECK (kind IN ('SALARY', 'PENSION', 'BUSINESS', 'TRANSFER_IN', 'EMI', 'SPEND', 'TRANSFER_OUT')),
  credit       numeric(14, 2) NOT NULL DEFAULT 0 CHECK (credit >= 0),
  debit        numeric(14, 2) NOT NULL DEFAULT 0 CHECK (debit >= 0),
  balance      numeric(14, 2) NOT NULL,
  PRIMARY KEY (customer_id, seq)
);
CREATE INDEX bank_account_transactions_date_idx ON bank_account_transactions (customer_id, txn_date);

ALTER TABLE bank_account_transactions ENABLE ROW LEVEL SECURITY;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN REVOKE ALL ON bank_account_transactions FROM anon; END IF;
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN REVOKE ALL ON bank_account_transactions FROM authenticated; END IF;
END $$;
