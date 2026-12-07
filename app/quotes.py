"""Quote reads and idempotent, quota-safe quote submission.

Design summary
- Every request re-checks the user and membership in PostgreSQL (no caching).
- create_quote runs in ONE transaction. The company's quota row is locked with
  SELECT ... FOR UPDATE, which serializes all submissions of a company across
  any number of app instances. Under that lock we look up the idempotency key,
  then debit quota with a conditional UPDATE and insert the quote.
- Any exception rolls the whole transaction back: no debit, no orphan quote,
  and no reserved idempotency key.
"""

import hashlib
import json
from uuid import uuid4

from app.db import connect
from app.errors import ApiError

MAX_SAFE_INTEGER = 9_007_199_254_740_991


def _quote_json(row: dict) -> dict:
    return {
        "id": str(row["id"]),
        "companyId": row["company_id"],
        "rfqId": row["rfq_id"],
        "amountMinor": int(row["amount_minor"]),
    }


def _require_user(db, user_id: str) -> None:
    row = db.execute("SELECT 1 FROM users WHERE id = %s", (user_id,)).fetchone()
    if row is None:
        raise ApiError(401, "UNKNOWN_USER", "Unknown user")


def get_quote(*, user_id: str, company_id: str, quote_id: str) -> dict:
    """Return a quote visible to this user in the selected company."""
    with connect() as db:
        _require_user(db, user_id)
        member = db.execute(
            "SELECT 1 FROM company_memberships WHERE user_id = %s AND company_id = %s",
            (user_id, company_id),
        ).fetchone()
        if member is None:
            raise ApiError(403, "FORBIDDEN", "Not a member of this company")
        # company_id is part of the WHERE clause: other companies' quotes are
        # indistinguishable from missing ones (404, no data leak).
        row = db.execute(
            "SELECT id, company_id, rfq_id, amount_minor FROM quotes WHERE id = %s AND company_id = %s",
            (quote_id, company_id),
        ).fetchone()
        if row is None:
            raise ApiError(404, "NOT_FOUND", "Quote not found")
        return _quote_json(row)


def _non_blank_string(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate(payload: dict) -> tuple[str, str, int]:
    company_id = payload.get("companyId")
    rfq_id = payload.get("rfqId")
    amount = payload.get("amountMinor")
    if not _non_blank_string(company_id):
        raise ApiError(400, "INVALID_COMPANY", "companyId must be a non-blank string")
    if not _non_blank_string(rfq_id):
        raise ApiError(400, "INVALID_RFQ", "rfqId must be a non-blank string")
    # bool is a subclass of int: reject it explicitly.
    if type(amount) is not int or not 0 <= amount <= MAX_SAFE_INTEGER:
        raise ApiError(400, "INVALID_AMOUNT", "amountMinor must be an integer between 0 and 2^53-1")
    return company_id, rfq_id, amount


def _fingerprint(company_id: str, rfq_id: str, amount: int) -> str:
    canonical = json.dumps(
        {"companyId": company_id, "rfqId": rfq_id, "amountMinor": amount},
        sort_keys=True, separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def create_quote(*, user_id: str, idempotency_key: str, payload: dict) -> tuple[int, dict]:
    """Submit an authorized, quota-safe, idempotent company quote.

    Return (201, quote) on first success or (200, same_quote) on replay.
    """
    company_id, rfq_id, amount = _validate(payload)
    fingerprint = _fingerprint(company_id, rfq_id, amount)

    with connect() as db:  # commit on success, rollback on ANY exception
        _require_user(db, user_id)

        # Live authorization. FOR SHARE blocks a concurrent revocation (DELETE/UPDATE
        # of this membership row) until we commit, so the check cannot go stale.
        membership = db.execute(
            "SELECT role FROM company_memberships WHERE user_id = %s AND company_id = %s FOR SHARE",
            (user_id, company_id),
        ).fetchone()
        if membership is None or membership["role"] != "submitter":
            raise ApiError(403, "FORBIDDEN", "Submitter permission required")

        # Serialize all submissions for this company (works across app instances).
        quota = db.execute(
            "SELECT quota_limit, used_count FROM quota_accounts WHERE company_id = %s FOR UPDATE",
            (company_id,),
        ).fetchone()
        if quota is None:
            raise ApiError(409, "QUOTA_EXHAUSTED", "No quota available")

        # Idempotency lookup happens BEFORE the quota check so a legitimate replay
        # still succeeds after quota is exhausted.
        existing = db.execute(
            """SELECT id, company_id, rfq_id, amount_minor, request_fingerprint
               FROM quotes WHERE company_id = %s AND idempotency_key = %s""",
            (company_id, idempotency_key),
        ).fetchone()
        if existing is not None:
            if existing["request_fingerprint"] != fingerprint:
                raise ApiError(409, "IDEMPOTENCY_CONFLICT", "Idempotency key was used with a different payload")
            return 200, _quote_json(existing)

        # Atomic conditional debit (defense in depth on top of the row lock).
        debited = db.execute(
            """UPDATE quota_accounts SET used_count = used_count + 1
               WHERE company_id = %s AND used_count < quota_limit""",
            (company_id,),
        )
        if debited.rowcount != 1:
            raise ApiError(409, "QUOTA_EXHAUSTED", "No quota available")

        row = db.execute(
            """INSERT INTO quotes
                 (id, company_id, rfq_id, amount_minor, created_by, idempotency_key, request_fingerprint)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               RETURNING id, company_id, rfq_id, amount_minor""",
            (str(uuid4()), company_id, rfq_id, amount, user_id, idempotency_key, fingerprint),
        ).fetchone()
        return 201, _quote_json(row)
