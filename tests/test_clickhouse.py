"""A dropped connection to ClickHouse: what is sent again, and what is not.

The remote ClickHouse drops a connection now and then. A read can always be sent again. A write can only where
the server drops the second copy: ClickHouse Cloud does, for two sends that carry one deduplication token; the
local server does not, and its loopback connection does not drop.
"""
import urllib.error
import urllib.parse
import urllib.request

import pytest

from hack import clickhouse

REAL = urllib.request.urlopen


@pytest.fixture
def dropping(monkeypatch):
    """The connection drops on the first `state["drops"]` sends. `state["sent"]` keeps each request's settings."""
    state = {"drops": 1, "sent": []}

    def urlopen(request, timeout=None):
        state["sent"].append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(request.full_url).query)))
        if len(state["sent"]) <= state["drops"]:
            raise urllib.error.URLError(ConnectionResetError(54, "Connection reset by peer"))
        return REAL(request, timeout=timeout)

    monkeypatch.setattr(clickhouse.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(clickhouse.time, "sleep", lambda seconds: None)
    return state


def test_a_read_is_sent_again_after_a_dropped_connection(dropping):
    assert clickhouse.rows("SELECT 1 AS one") == [{"one": 1}]
    assert len(dropping["sent"]) == 2


def test_a_read_gives_up_after_three_drops(dropping):
    dropping["drops"] = 99
    with pytest.raises(urllib.error.URLError):
        clickhouse.run("SELECT 1")
    assert len(dropping["sent"]) == clickhouse.ATTEMPTS == 3


def test_a_refusal_is_an_answer_and_is_not_sent_again(dropping):
    dropping["drops"] = 0
    with pytest.raises(RuntimeError, match="ClickHouse refused"):
        clickhouse.run("SELECT no_such_column")
    assert len(dropping["sent"]) == 1


def test_a_write_is_sent_again_only_where_the_second_copy_is_dropped(dropping, monkeypatch):
    clickhouse.run("CREATE TABLE IF NOT EXISTS {db:Identifier}.drops (id String) ENGINE = MergeTree ORDER BY id")
    dropping["sent"].clear()

    monkeypatch.setattr(clickhouse, "CLOUD", False)  # the local server keeps both copies: one send, and the error
    dropping["drops"] = 1
    with pytest.raises(urllib.error.URLError):
        clickhouse.insert("drops", {"id": "local"})
    assert len(dropping["sent"]) == 1

    monkeypatch.setattr(clickhouse, "CLOUD", True)  # Cloud keeps one of two sends that carry the same token
    dropping["sent"].clear()
    dropping["drops"] = 1
    clickhouse.insert("drops", {"id": "cloud"})
    first, second = dropping["sent"]
    assert first["insert_deduplication_token"] == second["insert_deduplication_token"] != ""

    dropping["sent"].clear()
    dropping["drops"] = 0
    clickhouse.insert("drops", {"id": "cloud"})  # a second write of the same row is a write of its own
    assert dropping["sent"][0]["insert_deduplication_token"] != first["insert_deduplication_token"]
    assert "insert_deduplication_token" not in clickhouse_settings_of_a_read(dropping)


def clickhouse_settings_of_a_read(dropping) -> dict:
    dropping["sent"].clear()
    clickhouse.run("SELECT 1")
    return dropping["sent"][0]


def test_the_gates_statement_counts_as_a_write():
    from hack import store
    assert clickhouse.writes(store.GATE_SQL) and clickhouse.writes("-- a comment\ninsert into t select 1")
    assert not clickhouse.writes("SELECT 'INSERTED' FROM t") and not clickhouse.writes("CREATE TABLE IF NOT EXISTS t (a Int8)")
