"""PostgreSQL connection helper for the assessment.

The database — not an in-memory Python lock — is the source of truth.
Use `with connect() as conn:` for commit-on-success / rollback-on-error.
"""

import os
import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv

load_dotenv()

DEFAULT_DSN = "postgresql://challenge:challenge@localhost:5432/challenge"


def connect(*, autocommit: bool = False) -> psycopg.Connection:
    return psycopg.connect(
        os.environ.get("DATABASE_URL", DEFAULT_DSN),
        row_factory=dict_row,
        autocommit=autocommit,
        connect_timeout=5,
        options="-c statement_timeout=15000 -c lock_timeout=10000",
    )
