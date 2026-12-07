"""Additional tests (candidate-written). Supplied contract tests are untouched."""

import asyncio

import httpx
import pytest
from httpx import ASGITransport

from app.db import connect
from app.main import app

ALPHA_QUOTE = "11111111-1111-4111-8111-111111111111"
pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("reset_data")]


async def call(method, path, *, headers=None, json=None):
    async with httpx.AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://testserver") as c:
        r = await c.request(method, path, headers=headers, json=json)
    return r.status_code, r.json()


def post(user, company, key, rfq="rfq-x", amount=100):
    return call("POST", "/api/quotes", headers={"x-user-id": user, "Idempotency-Key": key},
                json={"companyId": company, "rfqId": rfq, "amountMinor": amount})


def used(company):
    with connect() as db:
        return db.execute("SELECT used_count FROM quota_accounts WHERE company_id=%s", (company,)).fetchone()["used_count"]


async def test_read_validation_and_authorization_edges():
    h = {"x-user-id": "alice"}
    assert (await call("GET", f"/api/quotes/{ALPHA_QUOTE}", headers=h))[0] == 400            # companyId missing
    assert (await call("GET", f"/api/quotes/{ALPHA_QUOTE}?companyId=%20", headers=h))[0] == 400  # blank
    assert (await call("GET", "/api/quotes/not-a-uuid?companyId=company-alpha", headers=h))[0] == 400
    # Unknown company: no membership -> 403, and nothing about the quote leaks.
    status, body = await call("GET", f"/api/quotes/{ALPHA_QUOTE}?companyId=company-nope", headers=h)
    assert status == 403 and "rfqId" not in body


async def test_replay_after_exhaustion_succeeds_but_new_key_conflicts_and_viewer_blocked():
    status, first = await post("alice", "company-alpha", "k1")
    assert status == 201 and used("company-alpha") == 2
    status, replay = await post("alice", "company-alpha", "k1")        # quota now exhausted
    assert (status, replay) == (200, first)
    assert (await post("alice", "company-alpha", "k2", rfq="other"))[0] == 409
    assert (await post("viewer", "company-alpha", "k1"))[0] == 403
    assert used("company-alpha") == 2


async def test_parallel_load_in_two_companies_is_isolated_and_never_overspends():
    jobs = [post("charlie", c, f"{c}-{i}", rfq=f"r{i}") for c in ("company-alpha", "company-beta") for i in range(6)]
    results = await asyncio.gather(*jobs)
    for idx, company in enumerate(("company-alpha", "company-beta")):
        codes = [s for s, _ in results[idx * 6:(idx + 1) * 6]]
        assert sorted(codes) == [201] + [409] * 5, (company, codes)
        assert used(company) == 2
    with connect() as db:
        assert db.execute("SELECT COUNT(*)::int AS n FROM quotes").fetchone()["n"] == 4  # 2 seeded + 2 new
