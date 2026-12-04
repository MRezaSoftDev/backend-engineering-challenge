# Backend Engineering Challenge — Python / FastAPI (90 Minutes)

> **STRICT TIME LIMIT: 90 MINUTES MAXIMUM.** This includes reading the requirements, environment setup, coding, testing, and submission notes. **Stop when 90 minutes have elapsed.** Submit your current work, including any incomplete parts and known limitations. Do not extend the clock to make tests pass.

This is a deliberately demanding but bounded assessment of **multi-company authorization, transactional data integrity, race conditions, and idempotent API writes**. It evaluates practical engineering judgment rather than memorized syntax.

**AI-assisted development is explicitly permitted** (ChatGPT, Claude Code, Codex, Cursor, etc.). You must still understand and be able to explain, test, and adapt your code. Do not use any real customer data.

## Your deliverables — within 90 minutes total

1. Implement `get_quote` and `create_quote` in [`app/quotes.py`](app/quotes.py). They intentionally return `501 NOT_IMPLEMENTED` in the starter.
2. Make as many of the existing **32 acceptance tests** pass as reasonably possible within the timebox. They are the public minimum observable contract, not the only cases that may be discussed.
3. Add **at least two meaningful automated tests** of your own in `tests/test_*.py`, ideally one involving authorization/validation and one involving a failure or concurrency edge. Tests needing seed data can request `reset_data`. Do not edit, disable, skip, weaken, or replace supplied contract tests. Reviewers may rerun the original suite independently of your changes.
4. Add `IMPLEMENTATION_NOTES.md` (roughly **150–250 words**) covering your approach to authorization, concurrency, idempotency, transaction rollback, test results, AI tools used, and known limitations.
5. Open a GitHub **Pull Request to this repository's `main` branch**. State your actual elapsed time and unfinished requirements. Partial work submitted at the time limit is preferable to overtime.

**Provided environment:** Python 3.11+ (CI uses 3.12), FastAPI, PostgreSQL 16, psycopg 3, pytest, and HTTPX. No frontend, production authentication, external AI API, queue, or deployment is required. You may refactor supporting files if you preserve the HTTP contract.

## Scenario

Two industrial supply companies share one backend and one PostgreSQL database. Users submit price quotes for RFQ references. Each company has a limited quota for successful quote submissions. The backend must prevent unauthorized cross-company access, quota overspending under concurrent requests, and duplicate submissions caused by retries.

| Demo user (`x-user-id`) | Memberships | Role |
| --- | --- | --- |
| `alice` | Alpha | `submitter` |
| `bob` | Beta | `submitter` |
| `charlie` | Alpha and Beta | `submitter` in both |
| `viewer` | Alpha | `viewer` (read-only) |

Companies are `company-alpha` and `company-beta`. Both start with `quota_limit = 2`, `used_count = 1`, **one remaining submission**, and one seeded quote. See [`db/schema.sql`](db/schema.sql) and [`db/seed.sql`](db/seed.sql).

### Identity is a simulation, not production authentication

For this exercise, the **`x-user-id` HTTP header identifies a trusted demo user**. A client-controlled identity header is **not secure production authentication**. Do not build login, JWT verification, or an identity provider. Instead, confirm that the demo user **exists**, and use the database to enforce **current membership and roles on every request**, including replays. Never accept user/role/ownership claims from untrusted JSON as authority.

## Authoritative API contract

### A. Read a quote

`GET /api/quotes/:id?companyId=company-alpha`

Rules:

- The requester is a known demo user identified by `x-user-id`.
- `companyId` is the required **selected company context**. Membership in another company does not override this selection.
- Check the user's **current** membership in that company before returning the quote. Both `viewer` and `submitter` may read.
- Return a quote only when `quote.company_id` matches the selected company. A user belonging to both companies must not read an Alpha quote while explicitly querying in Beta context.
- Do not leak cross-company quote data or raw SQL errors. Use parameterized SQL.
- Return `amountMinor` as a JSON **integer number**, not a string. Python can represent PostgreSQL `BIGINT`, but the public API must respect the safe integer range described below.

| Result | HTTP status |
| --- | --- |
| Authorized read | `200` |
| Missing / unknown demo user | `401` |
| Known user not a member of selected company | `403` |
| Missing/blank company context or malformed quote UUID | `400` |
| Quote absent **within an authorized company context** | `404` |

Example `200` response:

```json
{
  "id": "11111111-1111-4111-8111-111111111111",
  "companyId": "company-alpha",
  "rfqId": "rfq-seed-alpha",
  "amountMinor": 5000
}
```

### B. Submit a quote

`POST /api/quotes`

Required headers: `x-user-id` and nonblank `Idempotency-Key`.

Required JSON body:

```json
{
  "companyId": "company-alpha",
  "rfqId": "rfq-new-101",
  "amountMinor": 1200
}
```

**Validation**

- `companyId` and `rfqId` must be nonempty strings containing a non-whitespace character.
- `amountMinor` must represent a **non-negative, safe integer** between **0 and 9007199254740991** inclusive; reject negative/fractional, string, `null`, boolean, and unsafe numeric values with `400`. In Python, remember that `bool` is a subclass of `int` and must **not** be accepted as a price. Minor units are integers; do not use floating-point currency amounts.
- Malformed JSON (including non-standard NaN/Infinity constants) is rejected with `400`; request bodies over 16 KiB receive `413`. The starter HTTP layer handles these checks.
- JSON fields such as `userId`, `createdBy`, `role`, or `idempotencyKey` must **never** override trusted identity/key headers.

**Authorization**

- Only a user with **current `submitter` membership** in the requested company may create quotes.
- A `viewer` may read but must not submit or replay a write.
- If a membership is revoked, the **next request**, including an idempotency replay, must respect revocation.

**Quota and transaction consistency**

- Every **new successful** quote consumes **exactly one** remaining unit in its own company quota account.
- Quota reservation and quote insertion must be **atomic**. If either database operation fails, neither a quota debit nor an orphan quote may remain committed.
- For two or more **distinct concurrent** submissions for the last unit, **exactly one** must return `201`; the other requests must return `409`.
- Your approach must work across **multiple app instances**. An in-process lock, UI disabling, or an unprotected read-then-write is insufficient. A row lock, conditional atomic update, serializable transactions with safe retries, or another demonstrably safe database-backed solution is acceptable.

**Idempotency**

- The logical request key is **(`companyId`, `Idempotency-Key`)** (company-scoped, not global).
- The first successful submission returns `201` with a newly created quote.
- A replay with the same company, key, and payload returns `200` with the **same quote**, and **no additional quota debit**, even after quota is exhausted.
- A failed submission must not reserve a key permanently; a retry may succeed after the failure is resolved. Seeded historical fixture keys (`seed-alpha`, `seed-beta`) are not included in replay assessment because their fingerprints are placeholders.
- Reusing the same key/company with a changed `rfqId` or `amountMinor` returns `409`.
- **Simultaneous identical requests with the same key** yield one `201` and `200` for the other authorized replays; only one quote and one quota debit are recorded.
- The same key can be used independently in another company.
- **Check current authorization before returning a replay.** Another currently authorized submitter may replay the same company-scoped request; a viewer or revoked user may not.

**Statuses and errors**

| Case | HTTP status |
| --- | --- |
| New authorized quote, quota available | `201` |
| Identical authorized replay | `200` |
| Missing / unknown demo identity | `401` |
| Missing idempotency key, malformed JSON, invalid fields | `400` |
| No current submitter permission | `403` |
| Exhausted quota or changed payload using a prior key | `409` |
| Unexpected SQL error | `500` with safe generic response; zero partial quota debit |

Success responses use the JSON quote shape in section A. Intentional failures may raise `ApiError(status, code, message)` (see [`app/errors.py`](app/errors.py)); errors are returned as `{ "error": "...", "message": "..." }`. Unexpected failures are mapped to a generic `500` by FastAPI's error handler. Do **not** expose database errors or stack traces to API consumers.

**Correctness ordering:** Validate input; enforce **current** user/company authorization; handle any legitimate idempotent replay **before** rejecting a new submission for exhausted quota; otherwise atomically reserve quota and insert. The exact SQL ordering and locking strategy is for you to design, and must remain race-safe.

## Setup

**Requirements:** Python **3.11+**, pip, Docker Compose (or an equivalent local PostgreSQL 16).

```bash
# 1. Clone the repository (or your fork)
git clone https://github.com/MRezaSoftDev/backend-engineering-challenge.git
cd backend-engineering-challenge

# 2. Create and activate an isolated Python environment
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# 3. Install app and test dependencies
python -m pip install -e ".[test]"

# 4. Start disposable PostgreSQL
docker compose up -d --wait

# 5. Reset the exercise's demo data
cp .env.example .env
python -m scripts.reset_db

# 6. Start the API
uvicorn app.main:app --reload
```

The API listens at `http://127.0.0.1:8000` by default. Starting the API server manually is optional for automated tests. In another terminal (with the same virtual environment active):

```bash
python -m compileall -q app scripts tests
python -m pytest -q tests/test_smoke.py       # MUST PASS on untouched starter
python -m pytest -q tests/test_database_smoke.py # MUST PASS after db:reset
python -m pytest -q tests/test_acceptance.py  # EXPECTED TO FAIL until implementation
python -m pytest -q                       # After implementation
```

**Important:** `python -m scripts.reset_db` and the acceptance suite **erase and reseed** the database pointed to by `DATABASE_URL`. Only use a local, disposable test database. Two acceptance tests inject temporary PostgreSQL triggers to verify rollback on failures at either database write; each removes its trigger afterward. Tests using `reset_data` have independent seed state. Do not run these database tests in parallel across separate pytest workers against the same database.

Manual calls:

```bash
curl -i http://127.0.0.1:8000/health

curl -i 'http://127.0.0.1:8000/api/quotes/11111111-1111-4111-8111-111111111111?companyId=company-alpha' \
  -H 'x-user-id: alice'

curl -i http://127.0.0.1:8000/api/quotes \
  -X POST \
  -H 'content-type: application/json' \
  -H 'x-user-id: alice' \
  -H 'Idempotency-Key: demo-key-1' \
  -d '{"companyId":"company-alpha","rfqId":"rfq-101","amountMinor":1200}'
```

## Submission: Fork and PR to **`main`**

1. Fork this repository into your GitHub account.
2. Clone your fork and create a feature branch with `git switch -c submission/your-handle`.
3. Work for **no more than 90 minutes total**, including reading, setup, testing and writing notes.
4. Add `IMPLEMENTATION_NOTES.md` (aim for 150–250 words) with your approach and results.
5. Push your work to your fork and open a Pull Request into `MRezaSoftDev/backend-engineering-challenge` on the `main` branch.
6. State the actual time spent, results of test commands, AI tools used, and known limitations. Leave the PR open for review. Do not include secrets or real customer data.

An optional follow-up may involve explaining or adapting one small scenario. No unpaid production work is requested.

## Evaluation (100 points)

| Dimension | Weight |
| --- | ---: |
| Company isolation and live role authorization | 25 |
| Race-safe quota and transaction rollback | 25 |
| Correct concurrent idempotency | 20 |
| Meaningful automated tests | 15 |
| Maintainability and safety | 10 |
| Clear explanation and code ownership | 5 |

A cross-company data leak, authorization bypass, or quota overspend is a serious correctness failure regardless of the total score.

## Project map

```text
app/
  main.py                    FastAPI routes and safe error responses
  quotes.py                  YOUR IMPLEMENTATION (two functions)
  db.py                      psycopg PostgreSQL connection helper
  errors.py                  ApiError class
db/
  schema.sql                 Shared table definitions and constraints
  seed.sql                   Disposable fixture data
scripts/
  reset_db.py                Initialize/reseed disposable database
tests/
  test_smoke.py              Starter tests that pass without DB
  conftest.py                Shared opt-in reset_data / AnyIO fixtures
  test_database_smoke.py     Verifies fixture setup with DB
  test_acceptance.py         32 acceptance tests (red until implementation)
.github/
  workflows/checks.yml       Smoke + DB fixtures on main, all tests on PRs
  pull_request_template.md   Handover checklist
pyproject.toml               Python dependencies and pytest setup
docker-compose.yml           Local PostgreSQL only
```
