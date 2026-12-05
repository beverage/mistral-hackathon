# Vertical 4: screen (Ziad)

**Goal.** A page where the battery's operator sees the proposal for tomorrow, how sure the forecast is, whether
the risk checker flagged it, and approves or rejects it with their name.

**Done when** `HACK_DB=hack_console uv run python -m hack.console` serves the page on `http://127.0.0.1:8770`, it
shows a pending proposal, and a person's click on Approve turns it into an executed dry run with the message on
screen.

## Start from

- `hack/decide.py` is the terminal version of this page, in 80 lines. The console does the same five calls and
  nothing more: `store.pending()`, `store.get_proposal(id)`, `store.decide(...)`, `store.execute(id)`,
  `tracing.record_decision(proposal)`. `tracing.trace_url(trace_id)` gives the link to the trace.
- Seam 3 in `README.md` is the data: the day's forecast steps with q10 and q90, the euros of every action in
  three cases, the figures the planner cited, and the checker's review.
- `hack/battery.py`: `load()` and `window(day, opens, battery)` give the UTC quarter-hours of an action's charge
  and discharge windows, to shade on the chart.
- Starlette 1.10 and uvicorn 0.55 are already installed (they come with `mcp`). No new dependency is needed.

## You give

The second surface of the demo. LibreChat is where a question is asked; this page is where the decision is made.
The look is not yours to choose: seam 6 in `README.md`, the folder `brand/`, comes from Vasiliki.

## Files

Yours: `hack/console.py` (new), `hack/console.html` (new, or a folder `hack/console/` if it grows),
`tests/test_console.py` (new). Not yours: `brand/`, `hack/store.py`, `hack/decide.py`, `hack/server.py`,
`hack/tools.py`.
If the page needs something the store does not return, ask vertical 3 for it in the room: no SQL in the console.

## Steps

1. **A made-up proposal.** `uv run python -m hack.console --seed` writes one forecast, one proposal and one review
   in seam 3's shape, with `store.save_forecast`, `store.propose` and `store.review`. It refuses when `HACK_DB` is
   `hack` or unset. Make two: one the checker agrees with, one flagged. *Check:* a test that the seeded proposal
   comes back from `store.get_proposal` as pending with its review.
2. **The server.** Bound to `127.0.0.1`, port `HACK_CONSOLE_PORT` or 8770.

   | Route | Does |
   | --- | --- |
   | `GET /` | The page |
   | `GET /api/proposals` | The pending proposals, each with its forecast's `shown` |
   | `GET /api/proposals/{id}` | One proposal, decided or not |
   | `POST /api/proposals/{id}/decision` | Body `{"decision": "approved" or "rejected", "decided_by", "note"}`. Decides, executes if approved, records the decision on the trace, returns the proposal |

   *Check:* tests with Starlette's test client, in the scratch database: approve gives `executed` and a dry-run
   message; reject gives `rejected` and no row in `action_log`; a second decision is refused with 409; an empty
   `decided_by` is refused with 400. This pull request shows the first deliverable: open it here.
3. **The look, from `brand/`.** Vasiliki chooses the brand and commits it as `brand/` (seam 6). The console serves
   the folder at `/brand/` and takes every colour, the font and the radius from its variables: no colour written
   anywhere else. Until the folder is on `main`, declare the same variable names with placeholder values in the
   page, and delete them when it lands. *Check:* once it has landed, no `--brand-` variable is declared in the
   console's own files; the page with the network off still shows its font.
4. **The page.** For the proposal on screen:
   - the delivery day and the action in words ("charge 13:00 to 15:00, sell 19:00 to 21:00, Berlin time");
   - a chart of the day: the median as a line, q10 to q90 as a band, the two windows shaded;
   - a table of every action with its euros in the median, low and high case, the proposed one marked;
   - the checker's flag and its note, visible without scrolling when the verdict is `concern`;
   - the planner's reason, and a link to the trace;
   - a field for the operator's name, a note, and two buttons. Approve is never the default focus.
   After a decision: who, when, and the dry-run message, in place of the buttons.
5. **States that will happen in the demo:** nothing pending; a flagged proposal; a proposal with no review yet;
   the store unreachable. Each has its own words on screen.
6. **With a real proposal**, once vertical 3's run is on `main`: point the console at a database that holds one
   and fix whatever the made-up one hid.

## Defaults

- One HTML file with inline SVG and plain JavaScript: no build step, no CDN, no node. The venue's network should
  not be able to break the demo, and anyone on the team can change the page at 15:00. A framework is your call,
  as long as what is committed runs from `uv run python -m hack.console` with no install step.
- Times on screen are Europe/Berlin and say so. Money is euros with no decimals; prices are EUR/MWh.
- No sign-in. The page is on loopback, and the name typed into the field is the record of who decided.

## Traps

- **No agent decides.** Your agent builds and tests in a scratch database. It does not click Approve or Reject
  in a browser against `hack`, and it does not call the decision route there. Screenshots of a decision for the
  pitch are made by a person.
- The console is not a tool on the MCP server and adds no route a model can reach: nothing but a person's
  request goes to the decision route.
- A decision is final (`store.decide` refuses a second one). Do not build an undo.
- The low case can be negative while the median is positive: that is exactly the flagged case. Show the sign.
