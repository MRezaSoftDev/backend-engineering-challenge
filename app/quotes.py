"""Candidate implementation file: both functions are intentionally unfinished.

Use the `connect()` helper and parameterized PostgreSQL statements.
Do not change the externally documented API behavior.
"""

from app.db import connect
from app.errors import ApiError


def get_quote(*, user_id: str, company_id: str, quote_id: str) -> dict:
    """Return a quote visible to this user in the selected company.

    Expected shape: {id, companyId, rfqId, amountMinor}.
    Membership and ownership must be checked against the database.
    """
    _ = (connect, user_id, company_id, quote_id)
    raise ApiError(501, "NOT_IMPLEMENTED", "Implement get_quote in app/quotes.py")


def create_quote(*, user_id: str, idempotency_key: str, payload: dict) -> tuple[int, dict]:
    """Submit an authorized, quota-safe, idempotent company quote.

    Return (201, quote) on first success or (200, same_quote) on replay.
    On failures raise ApiError(status, code, message).
    """
    _ = (connect, user_id, idempotency_key, payload)
    raise ApiError(501, "NOT_IMPLEMENTED", "Implement create_quote in app/quotes.py")
