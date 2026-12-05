# Design, top down

Written once the idea is chosen (`docs/decisions/`), before the code. Read and fill them in order: each page
rests on the one before it. About one page each. Replace every line in angle brackets.

| Page | Answers |
| --- | --- |
| `01-needs.md` | Who decides what, and when |
| `02-problem.md` | What it costs today, and how we will know we did better |
| `03-functional-spec.md` | What the system does, seen from the person using it |
| `04-technical-spec.md` | How: data, tables, forecasts, agents, traces |
| `05-modules.md` | The modules, in the order they are built, and who takes each |

The judging (out of 100) each page should serve: forecast and prescription quality 25, multi-agent design 25,
observability and evaluation 20, ClickHouse at scale 15, decision and impact 15.

## Diagrams

Each page carries its diagrams as Mermaid blocks, which GitHub draws. Replace every `TODO` in them, keep them
small (ten boxes at most), and check one renders by opening the page on GitHub or in https://mermaid.live.

| Page | Diagram | Kind |
| --- | --- | --- |
| `01-needs.md` | Context: the person, the system, the outside world | flowchart |
| `02-problem.md` | The series around the costly event; development and held-back periods | xychart, gantt |
| `03-functional-spec.md` | The flow as the person lives it; the life of a proposal | sequence, state |
| `04-technical-spec.md` | Architecture; tables and their keys; agents and hand-offs | flowchart, ER, flowchart |
| `05-modules.md` | Module dependencies; the plan to 16:00 | flowchart, gantt |
