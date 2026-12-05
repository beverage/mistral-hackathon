"""The one way this project talks to ClickHouse: SQL over HTTP to port 8125, or to ClickHouse Cloud.

For Cloud, set in .env: CLICKHOUSE_URL (https://<host>, which is port 443; Cloud also answers on 8443, but the
venue's network blocks that port), CLICKHOUSE_USER and CLICKHOUSE_PASSWORD.

The connection to Cloud drops now and then ("Connection reset by peer"). A statement that changes no data is
sent again, here or there. A write is sent again only to Cloud: every write carries a deduplication token, and
Cloud keeps one of two sends with the same token (tried on 5 December 2026). The local server keeps both, so a
write to it is sent once and the error is raised.

One connection is kept open between statements, for each thread its own: opening one to Cloud is a TLS
handshake, which takes longer than most statements here. No proxy is used, whatever the environment names.
"""
import http.client
import json
import os
import re
import secrets
import ssl
import threading
import time
import urllib.parse

URL = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")
PARTS = urllib.parse.urlsplit(URL)
CLOUD = (PARTS.hostname or "").endswith(".clickhouse.cloud")

ATTEMPTS = 3  # sends of one statement when the connection drops
# The other end closed the connection: not a timeout, not a refused connection. The last two are how TLS says it.
DROPPED = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, ssl.SSLEOFError, ssl.SSLZeroReturnError)
# A kept connection unused for longer is opened again: Cloud closes its end after 10 s, the local server after 30.
IDLE_S = 5

# Database for forecasts, proposals, decisions and the action log. The tests
# point this at a scratch database. The series themselves are always in `hack`.
DB = os.environ.get("HACK_DB", "hack")

# Sent only when set: the local server needs none.
AUTH = {k: v for k, v in (("X-ClickHouse-User", os.environ.get("CLICKHOUSE_USER")),
                          ("X-ClickHouse-Key", os.environ.get("CLICKHOUSE_PASSWORD"))) if v}


def writes(sql: str) -> bool:
    """Whether the statement adds rows: any INSERT, with or without a SELECT, comments before it or not."""
    return re.search(r"^\s*insert\b", re.sub(r"--[^\n]*", "", sql), re.IGNORECASE | re.MULTILINE) is not None


_kept = threading.local()  # .connection and .used (when it last answered): this thread's kept connection


def _send(path: str, body: bytes, timeout_s: float) -> tuple[int, bytes]:
    """One request on this thread's kept connection: the status and the body of the answer.

    The connection is closed when it has been idle for IDLE_S, so that a statement is not sent into one the
    server has closed, and after any failure, so that a late answer is never read as the next statement's.
    A closed one opens again with the next request."""
    connection = getattr(_kept, "connection", None)
    if connection is None:
        kind = http.client.HTTPSConnection if PARTS.scheme == "https" else http.client.HTTPConnection
        connection = _kept.connection = kind(PARTS.hostname, PARTS.port)
    elif time.monotonic() - getattr(_kept, "used", 0.0) > IDLE_S:  # never answered: closed already
        connection.close()
    connection.timeout = timeout_s  # for opening it
    if connection.sock is not None:
        connection.sock.settimeout(timeout_s)
    try:
        connection.request("POST", path, body=body, headers=AUTH)
        response = connection.getresponse()
        status, answer = response.status, response.read()
    except BaseException as error:
        connection.close()
        if isinstance(error, http.client.IncompleteRead):
            raise ConnectionResetError(f"ClickHouse closed the connection mid-answer: {error}") from None
        raise
    _kept.used = time.monotonic()
    return status, answer


def run(sql: str, params: dict | None = None, data: bytes | None = None, timeout_s: float = 30) -> str:
    """Run one statement and return the response text.

    `params` fill the {name:Type} placeholders in the SQL; {db:Identifier} is
    always available. `data` is the body of an INSERT ... FORMAT statement.

    After a dropped connection the statement is sent again, up to ATTEMPTS sends in all, unless it is a write
    to a server that would keep both copies. A refusal is an answer and is never sent again. A connection that
    cannot be opened, or a statement that takes longer than `timeout_s`, raises an OSError and is not sent again.
    """
    query = {"param_db": DB, **{f"param_{name}": value for name, value in (params or {}).items()}}
    body, write = sql.encode(), writes(sql)
    if data is not None:
        query["query"], body = sql, data
    if write:
        query["insert_deduplication_token"] = secrets.token_hex(16)  # one per call: every send of it is one write
        query["async_insert"] = "0"  # Cloud's default collects inserts at its end and answers 0.05 s later
    path = PARTS.path.rstrip("/") + "/?" + urllib.parse.urlencode(query)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            status, answer = _send(path, body, timeout_s)
        except DROPPED:
            if attempt == ATTEMPTS or (write and not CLOUD):
                raise
            time.sleep(0.3 * attempt)
            continue
        if not 200 <= status < 300:
            raise RuntimeError(f"ClickHouse refused: {' '.join(answer.decode().split())[:300]}")
        return answer.decode()


def rows(sql: str, params: dict | None = None) -> list[dict]:
    """Run a SELECT and return one dict per row."""
    return [json.loads(line) for line in run(sql + " FORMAT JSONEachRow", params).splitlines()]


def insert(table: str, row: dict) -> None:
    """Insert one row into a table of the project's database."""
    run(f"INSERT INTO {{db:Identifier}}.{table} FORMAT JSONEachRow", data=json.dumps(row).encode())
