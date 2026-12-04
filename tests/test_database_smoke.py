"""Database fixture setup smoke check; requires a disposable PostgreSQL instance."""

from app.db import connect


def test_database_seeds_and_quota_constraints(reset_data):
    with connect() as db:
        company_count = db.execute("SELECT COUNT(*) AS n FROM companies").fetchone()["n"]
        quota = db.execute("SELECT quota_limit, used_count FROM quota_accounts WHERE company_id = %s", ("company-alpha",)).fetchone()
        quote_count = db.execute("SELECT COUNT(*) AS n FROM quotes").fetchone()["n"]
    assert company_count == 2
    assert quota == {"quota_limit": 2, "used_count": 1}
    assert quote_count == 2
