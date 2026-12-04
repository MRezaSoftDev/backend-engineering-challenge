"""Small FastAPI HTTP layer; business logic belongs in app/quotes.py.

This challenge uses x-user-id only as a **trusted test fixture**, never as
production authentication. Identity headers take precedence over JSON fields.
"""

import json
import logging
from uuid import UUID

from fastapi import FastAPI, Header, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from app.errors import ApiError
from app.quotes import create_quote, get_quote

app = FastAPI(title="Backend Engineering Challenge", docs_url=None, redoc_url=None)
LOG = logging.getLogger(__name__)
MAX_BODY_BYTES = 16_384


@app.exception_handler(ApiError)
async def handle_api_error(_request: Request, error: ApiError):
    return JSONResponse(status_code=error.status, content={"error": error.code, "message": error.message})


@app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, error: Exception):
    LOG.exception("Unhandled request error")
    return JSONResponse(status_code=500, content={"error": "INTERNAL_ERROR", "message": "Internal server error"})


def required_header(value: str | None, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(401 if name == "x-user-id" else 400, "MISSING_HEADER", f"Missing required header: {name}")
    return value.strip()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/quotes/{quote_id}")
def read_quote(
    quote_id: str,
    company_id: str | None = Query(None, alias="companyId"),
    x_user_id: str | None = Header(None, alias="x-user-id"),
):
    user_id = required_header(x_user_id, "x-user-id")
    if company_id is None or not company_id.strip():
        raise ApiError(400, "MISSING_COMPANY", "companyId is required")
    try:
        parsed_id = UUID(quote_id)
        if str(parsed_id) != quote_id.lower():
            raise ValueError("Expected canonical UUID")
    except ValueError:
        raise ApiError(400, "INVALID_QUOTE_ID", "quote ID must be a UUID") from None
    return get_quote(user_id=user_id, company_id=company_id, quote_id=str(parsed_id))


def reject_non_json_constant(value: str):
    """JSON does not permit NaN or Infinity."""
    raise ValueError(f"Invalid JSON constant: {value}")


@app.post("/api/quotes")
async def submit_quote(
    request: Request,
    x_user_id: str | None = Header(None, alias="x-user-id"),
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
):
    user_id = required_header(x_user_id, "x-user-id")
    key = required_header(idempotency_key, "Idempotency-Key")
    chunks = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "Request body exceeds 16 KiB")
        chunks.append(chunk)
    try:
        data = json.loads(b"".join(chunks), parse_constant=reject_non_json_constant)
        if not isinstance(data, dict):
            raise ValueError("Expected object")
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise ApiError(400, "INVALID_JSON", "Expected a JSON object") from None

    # Trusted user and key are distinct arguments: JSON cannot override them.
    status, quote = await run_in_threadpool(create_quote, user_id=user_id, idempotency_key=key, payload=data)
    return JSONResponse(status_code=status, content=quote)
