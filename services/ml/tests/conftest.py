import os
import re
from pathlib import Path

import psycopg
import pytest

MIGRATIONS = Path(__file__).parents[2] / "api/src/main/resources/db/migration"


@pytest.fixture
def db():
    """An empty copy of the API's tables, removed afterwards. Runs in CI; here with `make test-db`.

    TEST_DATABASE_URL must name a server for tests: a database is made and dropped on it.
    """
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("needs TEST_DATABASE_URL")
    name = f"tangent_test_{os.getpid()}"
    with psycopg.connect(url, autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        try:
            with psycopg.connect(url, dbname=name, autocommit=True) as conn:
                for f in sorted(MIGRATIONS.glob("V*.sql"), key=lambda f: int(re.match(r"V(\d+)", f.name)[1])):
                    conn.execute(f.read_text())
                yield conn
        finally:
            server.execute(f"DROP DATABASE {name} WITH (FORCE)")
