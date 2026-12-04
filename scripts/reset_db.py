"""Reset the disposable assessment database to its seeded state.

WARNING: This script deletes challenge records from DATABASE_URL.
"""

from pathlib import Path
from app.db import connect

ROOT = Path(__file__).resolve().parents[1]


def main():
    schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    seed = (ROOT / "db" / "seed.sql").read_text(encoding="utf-8")
    with connect(autocommit=True) as connection:
        connection.execute(schema)
        connection.execute(seed)
    print("Database schema initialized and fixtures restored.")


if __name__ == "__main__":
    main()
