"""Passing starter checks; do not require a database."""

from fastapi.testclient import TestClient
from app.main import app


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_missing_user_header():
    with TestClient(app) as client:
        response = client.get("/api/quotes/11111111-1111-4111-8111-111111111111?companyId=company-alpha")
    assert response.status_code == 401
    assert response.json()["error"] == "MISSING_HEADER"


def test_missing_company_context():
    with TestClient(app) as client:
        response = client.get("/api/quotes/11111111-1111-4111-8111-111111111111", headers={"x-user-id": "alice"})
    assert response.status_code == 400


def test_invalid_json_payload():
    with TestClient(app) as client:
        response = client.post("/api/quotes", headers={"x-user-id": "alice", "Idempotency-Key": "test", "Content-Type": "application/json"}, content="not json")
    assert response.status_code == 400


def test_invalid_quote_uuid_returns_400_without_database():
    with TestClient(app) as client:
        response = client.get("/api/quotes/not-a-uuid?companyId=company-alpha", headers={"x-user-id": "alice"})
    assert response.status_code == 400
    assert response.json()["error"] == "INVALID_QUOTE_ID"


def test_missing_idempotency_key():
    with TestClient(app) as client:
        response = client.post("/api/quotes", headers={"x-user-id": "alice"}, json={"companyId": "company-alpha"})
    assert response.status_code == 400


def test_nonstandard_json_constants_rejected():
    with TestClient(app) as client:
        for value in ("NaN", "Infinity", "-Infinity"):
            response = client.post(
                "/api/quotes",
                headers={"x-user-id": "alice", "Idempotency-Key": "invalid-json", "Content-Type": "application/json"},
                content='{"companyId":"company-alpha","rfqId":"rfq-test","amountMinor":' + value + '}',
            )
            assert response.status_code == 400


def test_json_must_be_object():
    with TestClient(app) as client:
        for payload in ("[]", "1", "null"):
            response = client.post(
                "/api/quotes", headers={"x-user-id": "alice", "Idempotency-Key": "invalid-json", "Content-Type": "application/json"},
                content=payload,
            )
            assert response.status_code == 400
