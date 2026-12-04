"""Tests run against the real ClickHouse on port 8125, in a scratch database.

HACK_DB is set before any `hack` module is imported, so nothing here can touch
the `hack` database that holds real proposals. Tracing is switched off the
same way, so the tests send nothing to Langfuse.

Each run has a database of its own, so two worktrees can run the tests at the
same time against the one ClickHouse. A run that is killed leaves its database
behind: `SHOW DATABASES LIKE 'hack_test_%'` lists them.
"""
import os

SCRATCH = f"hack_test_{os.getpid()}"
os.environ["HACK_DB"] = SCRATCH
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"

import pytest  # noqa: E402

from hack import clickhouse, store  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def scratch_database():
    assert clickhouse.DB == SCRATCH
    clickhouse.run(f"DROP DATABASE IF EXISTS {SCRATCH}")
    store.init()
    yield
    clickhouse.run(f"DROP DATABASE IF EXISTS {SCRATCH}")
