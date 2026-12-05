# Where things are

What runs on a laptop, what is remote, and which of them a command talks to. Checked on Saturday 5 December
2026 at 14:21, from Alex's laptop at the venue. `docs/architecture.md` says how the parts fit and `README.md`
how to start them; this page says only where each part is.

**In one line:** Timestral makes the forecast on a laptop. ClickHouse Cloud holds the prices, the stored
forecasts, the proposals and the approvals. Mistral proposes. Everything else is on your own laptop.

## The parts

| Part | Where | Address | Whose |
| --- | --- | --- | --- |
| Timestral, the forecast model | Laptop, Docker | `127.0.0.1:8091` | Each laptop has its own |
| ClickHouse with `aiForecast` | Laptop, Docker | `127.0.0.1:8125` | Each laptop has its own |
| ClickHouse Cloud | Remote, AWS `eu-west-1` | `https`, port 443 | One for the team |
| Langfuse | Laptop, Docker | `localhost:3000` | Each laptop has its own; hosted if time allows |
| Langfuse's own ClickHouse | Laptop, Docker | `127.0.0.1:8123` | Not ours: our code never talks to it |
| LibreChat | Laptop, Docker | `localhost:3080` | Each laptop has its own |
| Our MCP server (`hack/server.py`) | Laptop, started by hand | `127.0.0.1:8765` | Each laptop has its own |
| Our code (`hack/`) | Laptop | | The agent, the approval, the backtests |
| Mistral Large 4 | Remote, Mistral's API | | One key per person, in the shell |

That is three ClickHouse servers. Two matter: the one on the laptop that can forecast, and the one in the cloud
that the team shares.

## Which ClickHouse a command talks to

`hack/clickhouse.py` has one address, and uses it for everything: reading prices, making or reading forecasts,
storing proposals and decisions.

- **`CLICKHOUSE_URL` not set:** the laptop's ClickHouse on 8125. Nothing leaves the machine but the call to
  Mistral.
- **`CLICKHOUSE_URL`, `CLICKHOUSE_USER` and `CLICKHOUSE_PASSWORD` set:** ClickHouse Cloud, for everything. It
  is not added beside the laptop's server: it takes its place.
- **`HACK_DB`** moves the proposal tables to another database on that server. Prices and stored forecasts are
  always read from `hack`.

To see which one a shell is pointed at, without printing an address:

```bash
uv run python -c "from hack import clickhouse as c; print('laptop' if '127.0.0.1' in c.URL else 'remote', '| database', c.DB, '| ClickHouse', c.run('SELECT version()').strip())"
```

At 14:21 the laptop answered 26.8.55.16 and the cloud 26.6.1.2455.

## What the cloud server can and cannot do

- **It can** hold the series and the stored forecasts, score them in SQL, and keep proposals, reviews, decisions
  and the action log. One whole run went through it at 13:47: a stored forecast, a proposal, Alex's approval in
  a terminal, the dry run. A query takes 0.11 to 0.14 s from the venue; the laptop's takes 0.006 s.
- **It cannot forecast.** It has no `aiForecast` and no other forecast function. A day whose forecast is stored
  works; any other day fails with ClickHouse's "unknown function".
- **Stored days:** `PRICE_DE_LU`, delivery days 13 November 2025 to 15 October 2026, in two arms (`prices_only`
  and `with_weather`). They were made on a laptop and loaded with
  `uv run python -m hack.price_forecast --load-local <folder>`.
- **"Tomorrow" in the chat is 16 October 2026**, the day after the newest price, and that day is not stored.
  Read from `hack/server.py`, not tried. `HACK_ASOF` moves the server's clock.
- **Port 443 only.** 8443 and 9440 time out from the venue, whatever the note at the top of
  `hack/clickhouse.py` says. The address is `https://<service>.<region>.aws.clickhouse.cloud`: the public name,
  not the private one with `.vpce` in it. Alex has it.

What it holds changes by the minute while five people work. To look:

```bash
uv run python -c "from hack import clickhouse as c; print(c.run(\"SELECT database, name, total_rows FROM system.tables WHERE database LIKE 'hack%' ORDER BY database, name\"))"
```

## One run, part by part

| Step | Where it happens |
| --- | --- |
| Read the prices and the day's forecast | The ClickHouse the shell is pointed at |
| Make a forecast that is not stored yet | The laptop only: Timestral, through the laptop's ClickHouse |
| Propose an action, write the review's note | Mistral's API |
| Store the forecast shown, the proposal and the review | The ClickHouse the shell is pointed at |
| Approve or reject (`hack.decide`) | A person, in a real terminal; stored in the same ClickHouse |
| The trace and its scores | Langfuse, on the laptop that ran the agent |

## Where the variables are

- **A shell or `.env`.** `hack/__init__.py` reads `.env` from the primary checkout for every `python -m hack...`,
  in worktrees too. A variable already set in the shell wins.
- **The Claude desktop app's environment** reaches agent sessions started in it, and nothing else. Its Terminal
  panel and the `!` box do not get those variables: a command typed there talks to the laptop's ClickHouse
  unless that shell exports the three itself.
- **The Langfuse login** for `localhost:3000` is in `vendor/agentic-data-stack/.env`, as
  `LANGFUSE_INIT_USER_EMAIL` and `LANGFUSE_INIT_USER_PASSWORD`. `README.md`, "Secrets", has the rest.

## What has bitten

- **Tests follow the same variables.** With the three set, `uv run pytest` creates and drops a database named
  `hack_test_<pid>` on the shared server, and the test on real prices fails there for want of a forecast
  function. A run that is killed leaves its database behind. To keep tests on the laptop:

  ```bash
  env -u CLICKHOUSE_URL -u CLICKHOUSE_USER -u CLICKHOUSE_PASSWORD uv run pytest
  ```

- **`hack` on the cloud server is everyone's.** A practice run of the agent there adds to the one list a person
  approves from. Set `HACK_DB=hack_<name>` for practice and leave `hack` for the demo.
- **A dropped connection can hide a decision that was stored.** `hack/clickhouse.py` opens a new connection for
  every statement and does not try again. At 13:54 an approval ended in a traceback after the decision and the
  dry run were already in the tables. Before deciding a second time, look: `uv run python -m hack.decide <id>`.
- **`hack.decide` wants a real terminal.** It refuses in the `!` box and from an agent, on purpose.
- **The stored forecast's label.** A run on the cloud server records the model as `timestral-209m`; the rows
  it read are `timestral-209m-local`. Not fixed.
- **The login is an administrator's.** It can drop databases. Five people hold it.

## Langfuse: local now, hosted if time allows

Each laptop has its own Langfuse today, so a trace is seen only on the laptop that made it. Alex (5 December,
14:20): it moves to a hosted project if time allows. Where our code sends traces is three lines in `.env`:
`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (`README.md`, "Tracing"). The project for the
judges is vertical 5's. Not done, and not tried: LibreChat's own traces are set in the stack's `.env`, apart
from ours.
