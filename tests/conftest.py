"""Tests run against the real ClickHouse on port 8125, in a scratch database.

HACK_DB is set before any `hack` module is imported, so nothing here can touch
the `hack` database that holds real proposals. Tracing is switched off the
same way, so the tests send nothing to Langfuse.
"""
import os

os.environ["HACK_DB"] = "hack_test"
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"

import pytest  # noqa: E402

from hack import clickhouse, store  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def scratch_database():
    assert clickhouse.DB == "hack_test"
    clickhouse.run("DROP DATABASE IF EXISTS hack_test")
    store.init()
    yield
    clickhouse.run("DROP DATABASE IF EXISTS hack_test")
