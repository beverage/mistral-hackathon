"""The one way this project talks to ClickHouse: SQL over HTTP to port 8125, or to ClickHouse Cloud.

For Cloud, set in .env: CLICKHOUSE_URL (https://<host>, which is port 443; Cloud also answers on 8443, but the
venue's network blocks that port), CLICKHOUSE_USER and CLICKHOUSE_PASSWORD.

The connection to Cloud drops now and then ("Connection reset by peer"). A statement that changes no data is
sent again, here or there. A write is sent again only to Cloud: every write carries a deduplication token, and
Cloud keeps one of two sends with the same token (tried on 5 December 2026). The local server keeps both, so a
write to it is sent once and the error is raised.
"""
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")
CLOUD = (urllib.parse.urlsplit(URL).hostname or "").endswith(".clickhouse.cloud")

ATTEMPTS = 3  # sends of one statement when the connection drops
DROPPED = (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)  # not a timeout, not a refused connection

# Database for forecasts, proposals, decisions and the action log. The tests
# point this at a scratch database. The series themselves are always in `hack`.
DB = os.environ.get("HACK_DB", "hack")

# Sent only when set: the local server needs none.
AUTH = {k: v for k, v in (("X-ClickHouse-User", os.environ.get("CLICKHOUSE_USER")),
                          ("X-ClickHouse-Key", os.environ.get("CLICKHOUSE_PASSWORD"))) if v}


def writes(sql: str) -> bool:
    """Whether the statement adds rows: any INSERT, with or without a SELECT, comments before it or not."""
    return re.search(r"^\s*insert\b", re.sub(r"--[^\n]*", "", sql), re.IGNORECASE | re.MULTILINE) is not None


def run(sql: str, params: dict | None = None, data: bytes | None = None, timeout_s: int = 30) -> str:
    """Run one statement and return the response text.

    `params` fill the {name:Type} placeholders in the SQL; {db:Identifier} is
    always available. `data` is the body of an INSERT ... FORMAT statement.

    After a dropped connection the statement is sent again, up to ATTEMPTS sends in all, unless it is a write
    to a server that would keep both copies. A refusal is an answer and is never sent again.
    """
    query = {"param_db": DB, **{f"param_{name}": value for name, value in (params or {}).items()}}
    body, write = sql.encode(), writes(sql)
    if data is not None:
        query["query"], body = sql, data
    if write:
        query["insert_deduplication_token"] = secrets.token_hex(16)  # one per call: every send of it is one write
    request = urllib.request.Request(URL + "/?" + urllib.parse.urlencode(query), data=body, method="POST",
                                     headers=AUTH)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return response.read().decode()
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"ClickHouse refused: {' '.join(error.read().decode().split())[:300]}") from None
        except (urllib.error.URLError, *DROPPED) as error:
            dropped = isinstance(getattr(error, "reason", error), DROPPED)
            if not dropped or attempt == ATTEMPTS or (write and not CLOUD):
                raise
            time.sleep(0.3 * attempt)


def rows(sql: str, params: dict | None = None) -> list[dict]:
    """Run a SELECT and return one dict per row."""
    return [json.loads(line) for line in run(sql + " FORMAT JSONEachRow", params).splitlines()]


def insert(table: str, row: dict) -> None:
    """Insert one row into a table of the project's database."""
    run(f"INSERT INTO {{db:Identifier}}.{table} FORMAT JSONEachRow", data=json.dumps(row).encode())
