# Implementation Notes

**Authorization.** Every request re-reads `users` and `company_memberships` from PostgreSQL; nothing is cached or taken from the JSON body. Reads filter by `id AND company_id`, so another company's quote is a 404 and leaks nothing. Writes require the `submitter` role, checked on replays too. The membership row is read `FOR SHARE`, so a concurrent revocation waits for the transaction instead of racing it.

**Concurrency.** `create_quote` runs in one transaction that locks the company's `quota_accounts` row with `SELECT ... FOR UPDATE`. This serializes same-company submissions across any number of app instances, and different companies do not block each other. The debit is also a conditional `UPDATE ... WHERE used_count < quota_limit` as defense in depth.

**Idempotency.** Under the lock, `(company_id, Idempotency-Key)` is looked up before the quota check. Same fingerprint (SHA-256 of companyId, rfqId, amountMinor) returns 200 with the same quote and no debit, even when quota is exhausted; a different fingerprint returns 409. The `UNIQUE` constraint remains the final backstop.

**Rollback.** Debit and insert share a transaction (`with connect()`); any exception rolls both back, leaving no debit, no orphan quote and no reserved key. Unexpected errors become a generic 500.

**Tests.** 32/32 supplied acceptance tests pass, plus 3 of my own in `tests/test_quotes_extra.py` (44 total, run 5 times, stable). Run against a local PostgreSQL 16.

**AI tools.** Claude (design, code, tests, notes); I reviewed and can explain the code.

**Known limitations.** Identity is the simulated `x-user-id` header. No migration or index changes. A request waits up to `lock_timeout` (10 s) under heavy contention, then returns 500. No test covers a membership revoked mid-transaction.
