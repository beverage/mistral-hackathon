"""The one way this project talks to ClickHouse: SQL over HTTP to port 8125, or to ClickHouse Cloud.

For Cloud, set in .env: CLICKHOUSE_URL (https://<host>:8443), CLICKHOUSE_USER and CLICKHOUSE_PASSWORD.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("CLICKHOUSE_URL", "http://127.0.0.1:8125")

# Database for forecasts, proposals, decisions and the action log. The tests
# point this at a scratch database. The series themselves are always in `hack`.
DB = os.environ.get("HACK_DB", "hack")

# Sent only when set: the local server needs none.
AUTH = {k: v for k, v in (("X-ClickHouse-User", os.environ.get("CLICKHOUSE_USER")),
                          ("X-ClickHouse-Key", os.environ.get("CLICKHOUSE_PASSWORD"))) if v}


def run(sql: str, params: dict | None = None, data: bytes | None = None, timeout_s: int = 30) -> str:
    """Run one statement and return the response text.

    `params` fill the {name:Type} placeholders in the SQL; {db:Identifier} is
    always available. `data` is the body of an INSERT ... FORMAT statement.
    """
    query = {"param_db": DB, **{f"param_{name}": value for name, value in (params or {}).items()}}
    body = sql.encode()
    if data is not None:
        query["query"], body = sql, data
    request = urllib.request.Request(URL + "/?" + urllib.parse.urlencode(query), data=body, method="POST",
                                     headers=AUTH)
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"ClickHouse refused: {' '.join(error.read().decode().split())[:300]}") from None


def rows(sql: str, params: dict | None = None) -> list[dict]:
    """Run a SELECT and return one dict per row."""
    return [json.loads(line) for line in run(sql + " FORMAT JSONEachRow", params).splitlines()]


def insert(table: str, row: dict) -> None:
    """Insert one row into a table of the project's database."""
    run(f"INSERT INTO {{db:Identifier}}.{table} FORMAT JSONEachRow", data=json.dumps(row).encode())
