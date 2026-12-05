"""The connection to ClickHouse: one is kept open between statements, and a dropped one is sent again or not.

The remote ClickHouse drops a connection now and then. A read can always be sent again. A write can only where
the server drops the second copy: ClickHouse Cloud does, for two sends that carry one deduplication token; the
local server does not, and its loopback connection does not drop.
"""
import socket
import threading
import urllib.parse

import pytest

from hack import clickhouse

REAL = clickhouse._send


@pytest.fixture
def dropping(monkeypatch):
    """The connection drops on the first `state["drops"]` sends. `state["sent"]` keeps each request's settings."""
    state = {"drops": 1, "sent": []}

    def send(path, body, timeout_s):
        state["sent"].append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(path).query)))
        if len(state["sent"]) <= state["drops"]:
            raise ConnectionResetError(54, "Connection reset by peer")
        return REAL(path, body, timeout_s)

    monkeypatch.setattr(clickhouse, "_send", send)
    monkeypatch.setattr(clickhouse.time, "sleep", lambda seconds: None)
    return state


def test_a_read_is_sent_again_after_a_dropped_connection(dropping):
    assert clickhouse.rows("SELECT 1 AS one") == [{"one": 1}]
    assert len(dropping["sent"]) == 2


def test_a_read_gives_up_after_three_drops(dropping):
    dropping["drops"] = 99
    with pytest.raises(ConnectionResetError):
        clickhouse.run("SELECT 1")
    assert len(dropping["sent"]) == clickhouse.ATTEMPTS == 3


def test_a_refusal_is_an_answer_and_is_not_sent_again(dropping):
    dropping["drops"] = 0
    with pytest.raises(RuntimeError, match="ClickHouse refused"):
        clickhouse.run("SELECT no_such_column")
    assert len(dropping["sent"]) == 1
    assert clickhouse.rows("SELECT 1 AS one") == [{"one": 1}]  # and the connection it came on still answers


def test_statements_in_a_row_share_one_connection():
    clickhouse.run("SELECT 1")
    kept = clickhouse._kept.connection.sock
    assert kept is not None and clickhouse.rows("SELECT 2 AS two") == [{"two": 2}]
    assert clickhouse._kept.connection.sock is kept


def test_a_connection_closed_at_the_other_end_is_replaced(monkeypatch):
    monkeypatch.setattr(clickhouse.time, "sleep", lambda seconds: None)
    clickhouse.run("SELECT 1")
    closed = clickhouse._kept.connection.sock
    closed.shutdown(socket.SHUT_RDWR)  # what a statement meets when the server has closed the kept connection
    assert clickhouse.rows("SELECT 1 AS one") == [{"one": 1}]
    assert clickhouse._kept.connection.sock is not closed


def test_a_connection_left_idle_is_replaced_before_it_is_used():
    clickhouse.run("SELECT 1")
    idle = clickhouse._kept.connection.sock
    clickhouse._kept.used -= clickhouse.IDLE_S + 1  # the server closes an idle connection at its end
    clickhouse.run("SELECT 1")
    assert clickhouse._kept.connection.sock is not idle


def test_a_statement_that_timed_out_is_not_sent_again_and_its_answer_is_never_read_as_the_next(dropping):
    dropping["drops"] = 0
    with pytest.raises(TimeoutError):
        clickhouse.run("SELECT sleep(1), 'late' AS answer", timeout_s=0.3)
    assert len(dropping["sent"]) == 1
    assert clickhouse.rows("SELECT 'next' AS answer") == [{"answer": "next"}]


def test_each_thread_keeps_a_connection_of_its_own():
    clickhouse.run("SELECT 1")
    theirs = []

    def other():
        clickhouse.run("SELECT 1")
        theirs.append(clickhouse._kept.connection)

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert theirs and theirs[0] is not clickhouse._kept.connection


def test_a_write_is_sent_again_only_where_the_second_copy_is_dropped(dropping, monkeypatch):
    clickhouse.run("CREATE TABLE IF NOT EXISTS {db:Identifier}.drops (id String) ENGINE = MergeTree ORDER BY id")
    dropping["sent"].clear()

    monkeypatch.setattr(clickhouse, "CLOUD", False)  # the local server keeps both copies: one send, and the error
    dropping["drops"] = 1
    with pytest.raises(ConnectionResetError):
        clickhouse.insert("drops", {"id": "local"})
    assert len(dropping["sent"]) == 1

    monkeypatch.setattr(clickhouse, "CLOUD", True)  # Cloud keeps one of two sends that carry the same token
    dropping["sent"].clear()
    dropping["drops"] = 1
    clickhouse.insert("drops", {"id": "cloud"})
    first, second = dropping["sent"]
    assert first["insert_deduplication_token"] == second["insert_deduplication_token"] != ""
    assert first["async_insert"] == "0"  # the row is in the table when the answer comes

    dropping["sent"].clear()
    dropping["drops"] = 0
    clickhouse.insert("drops", {"id": "cloud"})  # a second write of the same row is a write of its own
    assert dropping["sent"][0]["insert_deduplication_token"] != first["insert_deduplication_token"]
    read = clickhouse_settings_of_a_read(dropping)
    assert "insert_deduplication_token" not in read and "async_insert" not in read


def clickhouse_settings_of_a_read(dropping) -> dict:
    dropping["sent"].clear()
    clickhouse.run("SELECT 1")
    return dropping["sent"][0]


def test_the_gates_statement_counts_as_a_write():
    from hack import store
    assert clickhouse.writes(store.GATE_SQL) and clickhouse.writes("-- a comment\ninsert into t select 1")
    assert not clickhouse.writes("SELECT 'INSERTED' FROM t") and not clickhouse.writes("CREATE TABLE IF NOT EXISTS t (a Int8)")
