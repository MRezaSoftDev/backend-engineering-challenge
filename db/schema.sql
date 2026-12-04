-- Intentionally small schema for the assessment. Do not treat this as a production design.
CREATE TABLE IF NOT EXISTS companies (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS company_memberships (
  user_id TEXT NOT NULL REFERENCES users(id),
  company_id TEXT NOT NULL REFERENCES companies(id),
  role TEXT NOT NULL CHECK (role IN ('viewer', 'submitter')),
  PRIMARY KEY (user_id, company_id)
);

CREATE TABLE IF NOT EXISTS quota_accounts (
  company_id TEXT PRIMARY KEY REFERENCES companies(id),
  quota_limit INTEGER NOT NULL CHECK (quota_limit >= 0),
  used_count INTEGER NOT NULL DEFAULT 0 CHECK (used_count >= 0),
  CONSTRAINT valid_quota CHECK (used_count <= quota_limit)
);

CREATE TABLE IF NOT EXISTS quotes (
  id UUID PRIMARY KEY,
  company_id TEXT NOT NULL REFERENCES companies(id),
  rfq_id TEXT NOT NULL,
  amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
  created_by TEXT NOT NULL REFERENCES users(id),
  idempotency_key TEXT NOT NULL,
  request_fingerprint TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT unique_quote_request UNIQUE (company_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS quotes_company_id_idx ON quotes (company_id);
