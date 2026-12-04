"""Public contract tests (EXPECTED TO FAIL until app/quotes.py is implemented).

WARNING: The fixture deletes and reseeds data in DATABASE_URL between tests.
Never run against a production or shared database.
"""

import asyncio

import httpx
import pytest
from httpx import ASGITransport

from app.db import connect
from app.main import app

ALPHA_QUOTE = "11111111-1111-4111-8111-111111111111"
BETA_QUOTE = "22222222-2222-4222-8222-222222222222"
pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("reset_data")]


def sql(statement: str, params: tuple = ()):
    with connect() as db:
        return db.execute(statement, params).fetchall()


async def request(method: str, path: str, *, headers=None, json=None):
    async with httpx.AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://testserver") as client:
        response = await client.request(method, path, headers=headers, json=json)
    return response.status_code, response.json()


async def get_quote(quote_id=ALPHA_QUOTE, company_id="company-alpha", user_id="alice"):
    path = f"/api/quotes/{quote_id}"
    if company_id is not None:
        path += f"?companyId={company_id}"
    headers = {"x-user-id": user_id} if user_id is not None else {}
    return await request("GET", path, headers=headers)


async def post_quote(*, user_id="alice", company_id="company-alpha", rfq_id="rfq-new",
                     amount_minor=1200, key="key-one", body_extras=None):
    headers = {"content-type": "application/json", "idempotency-key": key}
    if user_id is not None:
        headers["x-user-id"] = user_id
    return await request("POST", "/api/quotes", headers=headers, json={
        "companyId": company_id, "rfqId": rfq_id, "amountMinor": amount_minor,
        **(body_extras or {}),
    })


async def test_member_reads_own_company_quote():
    status, body = await get_quote()
    assert status == 200
    assert body["id"] == ALPHA_QUOTE
    assert body["companyId"] == "company-alpha"


async def test_no_cross_company_quote_read():
    status, body = await get_quote(BETA_QUOTE, "company-alpha", "alice")
    assert status == 404
    assert body.get("id") is None


async def test_selected_company_context_matters_for_multi_member():
    denied, _ = await get_quote(ALPHA_QUOTE, "company-beta", "charlie")
    allowed, _ = await get_quote(ALPHA_QUOTE, "company-alpha", "charlie")
    assert (denied, allowed) == (404, 200)


async def test_anonymous_get_rejected():
    status, _ = await get_quote(user_id=None)
    assert status == 401


async def test_submitter_creates_quote_and_consumes_one_unit():
    status, body = await post_quote()
    assert status == 201
    assert body["companyId"] == "company-alpha"
    assert body["rfqId"] == "rfq-new"
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id = %s", ("company-alpha",))[0]["used_count"] == 2


async def test_unrelated_user_cannot_submit():
    status, _ = await post_quote(user_id="bob", company_id="company-alpha")
    assert status == 403


async def test_viewer_cannot_submit():
    status, _ = await post_quote(user_id="viewer")
    assert status == 403


async def test_two_distinct_concurrent_submissions_compete_for_last_unit():
    outcomes = await asyncio.gather(
        post_quote(key="parallel-1", rfq_id="rfq-one"),
        post_quote(key="parallel-2", rfq_id="rfq-two"),
    )
    assert sorted(status for status, _ in outcomes) == [201, 409]
    counts = sql("""SELECT (SELECT used_count FROM quota_accounts WHERE company_id='company-alpha') AS used,
            (SELECT COUNT(*)::integer FROM quotes WHERE company_id='company-alpha') AS quotes""")[0]
    assert (counts["used"], counts["quotes"]) == (2, 2)


async def test_identical_replay_does_not_consume_quota():
    first_status, first = await post_quote(key="retry-001")
    second_status, second = await post_quote(key="retry-001")
    assert (first_status, second_status) == (201, 200)
    assert second["id"] == first["id"]
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id = 'company-alpha'")[0]["used_count"] == 2


async def test_changed_payload_with_same_key_conflicts():
    first, _ = await post_quote(key="collision-001", amount_minor=1200)
    second, _ = await post_quote(key="collision-001", amount_minor=1300)
    assert (first, second) == (201, 409)


async def test_other_request_rejected_when_quota_exhausted():
    first, _ = await post_quote(key="first")
    second, _ = await post_quote(key="second", rfq_id="rfq-other")
    assert (first, second) == (201, 409)


async def test_negative_amount_rejected_without_quota_consumption():
    status, _ = await post_quote(amount_minor=-100)
    assert status == 400
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 1


async def test_viewer_can_read_own_company_quote():
    status, body = await get_quote(user_id="viewer")
    assert status == 200
    assert body["id"] == ALPHA_QUOTE
    assert isinstance(body["amountMinor"], int) and not isinstance(body["amountMinor"], bool)


async def test_known_non_member_gets_403():
    status, body = await get_quote(BETA_QUOTE, "company-beta", "alice")
    assert status == 403
    assert body.get("id") is None


async def test_unknown_user_rejected_for_read_and_write():
    get_status, _ = await get_quote(user_id="unknown-person")
    post_status, _ = await post_quote(user_id="unknown-person")
    assert (get_status, post_status) == (401, 401)
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 1


async def test_authorized_member_gets_404_for_missing_quote():
    status, _ = await get_quote("33333333-3333-4333-8333-333333333333")
    assert status == 404


async def test_zero_amount_valid_and_numeric_on_get_and_post():
    status, body = await post_quote(amount_minor=0, key="zero-amount")
    assert status == 201
    assert type(body["amountMinor"]) is int and body["amountMinor"] == 0
    get_status, fetched = await get_quote(body["id"])
    assert get_status == 200
    assert type(fetched["amountMinor"]) is int and fetched["amountMinor"] == 0


async def test_invalid_field_types_and_blanks_do_not_consume_quota():
    cases = [
        {"amount_minor": 1.5},
        {"amount_minor": "100"},
        {"amount_minor": None},
        {"amount_minor": 2**53},
        {"amount_minor": True},
        {"company_id": "   "},
        {"rfq_id": " \t "},
        {"rfq_id": 99},
    ]
    for i, patch in enumerate(cases):
        status, _ = await post_quote(key=f"invalid-{i}", **patch)
        assert status == 400, f"invalid case {i}: {patch!r}"
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 1
    assert sql("SELECT COUNT(*)::integer AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 1


async def test_body_cannot_override_trusted_identity_or_key():
    status, body = await post_quote(
        key="real-header-key", body_extras={
            "userId": "bob", "idempotencyKey": "spoofed-body-key", "createdBy": "bob",
        }
    )
    assert status == 201
    row = sql("SELECT created_by, idempotency_key FROM quotes WHERE id = %s", (body["id"],))[0]
    assert row == {"created_by": "alice", "idempotency_key": "real-header-key"}


async def test_same_idempotency_key_is_independent_across_companies():
    first, a = await post_quote(user_id="charlie", company_id="company-alpha", key="company-local-key")
    second, b = await post_quote(user_id="charlie", company_id="company-beta", key="company-local-key")
    assert (first, second) == (201, 201)
    assert a["id"] != b["id"]
    assert [r["used_count"] for r in sql("SELECT used_count FROM quota_accounts ORDER BY company_id")] == [2, 2]


async def test_other_authorized_submitter_can_replay_company_scoped_key():
    first_status, first = await post_quote(user_id="alice", key="shared-authorized-key")
    replay_status, replay = await post_quote(user_id="charlie", key="shared-authorized-key")
    assert (first_status, replay_status) == (201, 200)
    assert replay["id"] == first["id"]
    assert sql("SELECT COUNT(*)::integer AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 2


async def test_viewer_cannot_replay_successful_write():
    first, _ = await post_quote(key="viewer-replay")
    replay, _ = await post_quote(user_id="viewer", key="viewer-replay")
    assert (first, replay) == (201, 403)
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 2


async def test_revoked_membership_blocks_reads_and_replay():
    first_status, first = await post_quote(key="membership-revoked")
    assert first_status == 201
    with connect() as db:
        db.execute("DELETE FROM company_memberships WHERE user_id = %s AND company_id = %s", ("alice", "company-alpha"))
    read_status, _ = await get_quote(first["id"], user_id="alice")
    replay_status, _ = await post_quote(user_id="alice", key="membership-revoked")
    assert (read_status, replay_status) == (403, 403)
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 2


async def test_eight_distinct_parallel_requests_cannot_overspend_last_unit():
    results = await asyncio.gather(*(post_quote(key=f"distinct-race-{i}", rfq_id=f"rfq-race-{i}") for i in range(8)))
    codes = [status for status, _ in results]
    assert codes.count(201) == 1, codes
    assert codes.count(409) == 7, codes
    counts = sql("""SELECT (SELECT used_count FROM quota_accounts WHERE company_id='company-alpha') AS used,
            (SELECT COUNT(*)::integer FROM quotes WHERE company_id='company-alpha') AS quotes""")[0]
    assert (counts["used"], counts["quotes"]) == (2, 2)


async def test_six_identical_parallel_requests_debit_only_once():
    results = await asyncio.gather(*(post_quote(key="parallel-duplicate", rfq_id="rfq-duplicate") for _ in range(6)))
    codes = [status for status, _ in results]
    assert codes.count(201) == 1, codes
    assert codes.count(200) == 5, codes
    assert len({body["id"] for _, body in results}) == 1
    counts = sql("""SELECT (SELECT used_count FROM quota_accounts WHERE company_id='company-alpha') AS used,
            (SELECT COUNT(*)::integer FROM quotes WHERE company_id='company-alpha') AS quotes""")[0]
    assert (counts["used"], counts["quotes"]) == (2, 2)


async def test_insert_failure_rolls_back_reserved_quota():
    with connect(autocommit=True) as db:
        db.execute("""
            CREATE OR REPLACE FUNCTION challenge_test_reject_insert() RETURNS trigger AS $$
            BEGIN
              IF NEW.rfq_id = 'rfq-force-failure' THEN
                RAISE EXCEPTION 'injected quote insert failure';
              END IF;
              RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
        """)
        db.execute("""
            CREATE TRIGGER challenge_test_fail_insert
            BEFORE INSERT ON quotes FOR EACH ROW
            EXECUTE FUNCTION challenge_test_reject_insert()
        """)
    try:
        status, body = await post_quote(key="rollback-test-key", rfq_id="rfq-force-failure")
        assert status == 500
        assert body["error"] == "INTERNAL_ERROR"
        assert "injected quote insert failure" not in str(body)
        counts = sql("""SELECT (SELECT used_count FROM quota_accounts WHERE company_id='company-alpha') AS used,
                (SELECT COUNT(*)::integer FROM quotes WHERE company_id='company-alpha') AS quotes""")[0]
        assert (counts["used"], counts["quotes"]) == (1, 1)
    finally:
        with connect(autocommit=True) as db:
            db.execute("DROP TRIGGER IF EXISTS challenge_test_fail_insert ON quotes")
            db.execute("DROP FUNCTION IF EXISTS challenge_test_reject_insert()")


async def test_missing_fields_and_invalid_company_type_leave_state_unchanged():
    valid = {"companyId": "company-alpha", "rfqId": "rfq-valid", "amountMinor": 1200}
    invalid = [{k: v for k, v in valid.items() if k != field} for field in valid]
    invalid += [{**valid, "companyId": 123}, {**valid, "companyId": None}]
    for index, payload in enumerate(invalid):
        status, _ = await request(
            "POST", "/api/quotes",
            headers={"x-user-id": "alice", "Idempotency-Key": f"missing-{index}"},
            json=payload,
        )
        assert status == 400, payload
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 1
    assert sql("SELECT COUNT(*) AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 1


async def test_maximum_safe_integer_round_trips_exactly():
    amount = 2**53 - 1
    status, created = await post_quote(key="safe-max", amount_minor=amount)
    assert status == 201
    assert type(created["amountMinor"]) is int and created["amountMinor"] == amount
    status, fetched = await get_quote(created["id"])
    assert status == 200 and fetched == created


async def test_changed_rfq_id_conflicts_even_with_available_quota():
    with connect() as db:
        db.execute("UPDATE quota_accounts SET quota_limit=3 WHERE company_id='company-alpha'")
    first, _ = await post_quote(key="changed-rfq", rfq_id="rfq-original")
    second, _ = await post_quote(key="changed-rfq", rfq_id="rfq-changed")
    assert (first, second) == (201, 409)
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 2
    assert sql("SELECT COUNT(*) AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 2


async def test_body_role_and_user_claims_do_not_elevate_viewer():
    status, body = await post_quote(
        user_id="viewer", key="forged-role",
        body_extras={"userId": "alice", "createdBy": "alice", "role": "submitter"},
    )
    assert status == 403
    assert body.get("id") is None
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 1


async def test_concurrent_different_payloads_with_same_key_conflict():
    with connect() as db:
        db.execute("UPDATE quota_accounts SET quota_limit=3 WHERE company_id='company-alpha'")
    results = await asyncio.gather(
        post_quote(key="mixed-race", amount_minor=1200),
        post_quote(key="mixed-race", amount_minor=1300),
    )
    assert sorted(status for status, _ in results) == [201, 409]
    winner = next(body for status, body in results if status == 201)
    status, replay = await post_quote(key="mixed-race", amount_minor=winner["amountMinor"])
    assert status == 200 and replay == winner
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 2
    assert sql("SELECT COUNT(*) AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 2


async def test_quota_update_failure_cannot_leave_orphan_quote_and_retry_can_succeed():
    # Complement the existing insert-failure test; either operation may happen first.
    with connect(autocommit=True) as db:
        db.execute("""
            CREATE OR REPLACE FUNCTION challenge_test_reject_quota() RETURNS trigger AS $$
            BEGIN
              IF NEW.company_id = 'company-alpha' AND NEW.used_count > OLD.used_count THEN
                RAISE EXCEPTION 'injected quota update failure';
              END IF;
              RETURN NEW;
            END;
            $$ LANGUAGE plpgsql
        """)
        db.execute("""
            CREATE TRIGGER challenge_test_fail_quota
            BEFORE UPDATE ON quota_accounts FOR EACH ROW
            EXECUTE FUNCTION challenge_test_reject_quota()
        """)
    try:
        status, body = await post_quote(key="quota-failure-retry")
        assert status == 500
        assert body["error"] == "INTERNAL_ERROR"
        assert "injected quota update failure" not in str(body)
        assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 1
        assert sql("SELECT COUNT(*) AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 1
    finally:
        with connect(autocommit=True) as db:
            db.execute("DROP TRIGGER IF EXISTS challenge_test_fail_quota ON quota_accounts")
            db.execute("DROP FUNCTION IF EXISTS challenge_test_reject_quota()")
    status, created = await post_quote(key="quota-failure-retry")
    assert status == 201
    assert sql("SELECT used_count FROM quota_accounts WHERE company_id='company-alpha'")[0]["used_count"] == 2
    assert sql("SELECT COUNT(*) AS n FROM quotes WHERE company_id='company-alpha'")[0]["n"] == 2
    status, replay = await post_quote(key="quota-failure-retry")
    assert status == 200 and replay == created
