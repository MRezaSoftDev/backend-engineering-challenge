-- Development and test fixtures. Running this file RESETS all challenge data.
TRUNCATE TABLE quotes, quota_accounts, company_memberships, companies, users CASCADE;

INSERT INTO companies (id, name) VALUES
 ('company-alpha', 'Alpha Industrial'),
 ('company-beta', 'Beta Supply');

INSERT INTO users (id, name) VALUES
 ('alice', 'Alice'),
 ('bob', 'Bob'),
 ('charlie', 'Charlie'),
 ('viewer', 'Viewer');

INSERT INTO company_memberships (user_id, company_id, role) VALUES
 ('alice', 'company-alpha', 'submitter'),
 ('bob', 'company-beta', 'submitter'),
 ('charlie', 'company-alpha', 'submitter'),
 ('charlie', 'company-beta', 'submitter'),
 ('viewer', 'company-alpha', 'viewer');

-- Each company has exactly ONE remaining submission.
INSERT INTO quota_accounts (company_id, quota_limit, used_count) VALUES
 ('company-alpha', 2, 1),
 ('company-beta', 2, 1);

INSERT INTO quotes
 (id, company_id, rfq_id, amount_minor, created_by, idempotency_key, request_fingerprint)
VALUES
 ('11111111-1111-4111-8111-111111111111', 'company-alpha', 'rfq-seed-alpha', 5000, 'alice', 'seed-alpha', 'seed-only'),
 ('22222222-2222-4222-8222-222222222222', 'company-beta', 'rfq-seed-beta', 8000, 'bob', 'seed-beta', 'seed-only');
