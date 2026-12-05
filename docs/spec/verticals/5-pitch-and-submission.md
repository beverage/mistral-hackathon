# Vertical 5: pitch and submission (Vasiliki)

**Goal.** By 17:00 the judges have a repository they can read, a video that shows the loop end to end, a link to
our traces, and a pitch whose every number comes from a committed table.

**Done when** the three things are submitted (repository, video, Langfuse link) and a teammate who was not in the
room can follow the demo script from the README alone.

## Start from

- The rubric, out of 100: forecast and prescription quality 25, multi-agent design 25, observability and
  evaluation 20, ClickHouse at scale 15, decision and impact 15. Two things are pass or fail: one backtest on
  unseen data, and nothing executes without a person's approval.
- `AGENTS.md` has the idea in one paragraph; `docs/decisions/` has each decision with its time; `GLOSSARY.md` has
  the three words to use: zone, action, policy. `docs/prep-log.md` lists what existed before 10:30 (tag
  `pre-event`): the pitch says what was brought.
- `PREREG-PRICES.md` (pull request 8), section 7: what we already knew about the held-back days. It goes in the
  pitch as it is. Saying it first is worth more than being asked.
- The pitch submitted for the idea lock-in. Alex has the text: paste it into `docs/pitch.md` as the first draft.

## You give

`README.md` for a judge, `docs/pitch.md`, `docs/demo-script.md`, `docs/sources.md`, the video, the slide of
misses, and the Langfuse link. And seam 6 in `README.md`: the look, in `brand/`, which the console and the chat
take from you.

## Files

Yours: `README.md`, `docs/pitch.md` (new), `docs/demo-script.md` (new), `docs/sources.md` (new), `brand/` (new).
Not yours: everything under `hack/`, `config/`, `sql/` and `scripts/`, and the tables in `docs/*.txt`, which
verticals 1 and 2 print.

## Steps

1. **Registration and the pack.** A person's: the team is registered, and you have read the submission rules for
   the video's length and format, what "Langfuse link" means to the judges, and whether the repository must be
   public. Write the answers at the top of `docs/demo-script.md`. *Check:* the confirmation, seen by a person.
2. **The outline**, `docs/pitch.md`, one line per beat: the operator and the decision they make every day before
   noon; what it costs to get it wrong; forecast, three cases per action, one proposal, a flag, a person's
   approval; the table of four policies; the misses; what we do not claim. Numbers are `TODO` until seam 5's
   files exist.
3. **The brand, early: the console and the chat take it from you.** Choose the look for the deck, then commit it
   as `brand/`: `brand/tokens.css` with the twelve variables seam 6 names, one to a line; `brand/logo.svg`; and
   the font as files in `brand/fonts/`, with its licence noted in `docs/sources.md`. One theme. Merge it on its
   own and tell Ziad in the room. *Check:* `grep -c -- '--brand-' brand/tokens.css` gives 12; the console shows
   your colours.
4. **Sources for the battery's assumed figures**, `docs/sources.md`: two hours of storage (5 MW for 10 MWh), 90%
   round-trip efficiency, one cycle a day, and that a battery of this size bids in the day-ahead auction without
   moving the price. Each with a published source, its page, and the figure as the source states it. Where the
   source disagrees with `config/battery.toml`, tell vertical 2: do not edit the file.
5. **The Langfuse project for the judges.** A person's: create the cloud project and put its three values
   (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`) in `.env` on the laptop that runs the demo,
   by hand. They are never pasted into chat, a file in git, or an agent's prompt. *Check:* one agent run from
   vertical 3 shows up in the cloud project.
6. **The demo script**, `docs/demo-script.md`, timed to the second, with the exact words typed and clicked:
   the question in LibreChat; the proposal appearing in the console with its band and its three cases; a flagged
   proposal; a person approving and the dry-run message; the trace with both agents, the scores and the cost; the
   table. One rehearsal with a stopwatch before recording.
7. **The README for a judge**: what it is in three sentences, the picture of the loop, how to run it, the two
   tables, the misses, what was brought, what is not claimed. The commands that are there now stay, lower down.
8. **The slide of misses**: the days the agent's action lost money or earned less than the naive one, with their
   cost, from `docs/backtest-prices-held-back.txt`. 3 and 4 December by name, whatever happened on them.
9. **The video and the submission**, a person's. Record after the held-back run; submit with time to spare.

## Defaults

- The demo runs on Alex's laptop, where the stacks are. The video is the fallback if the live demo fails.
- A share link to one good trace as well as the project link, if the pack allows it.
- The deck and the video's title cards use the same colours, font and logo as `brand/` (seam 6 in `README.md`),
  so that the deck, the console and the chat look like one product.
- **Open, Alex's:** whether the repository goes public, and when.

## Traps

- **No number without a file.** A figure in the pitch, the README or the video is copied from
  `docs/forecast-prices-*.txt` or `docs/backtest-prices-*.txt`. Development-day figures are labelled as such: they
  check the harness and are not the result.
- 994 EUR/MWh on 3 December is a held-back price. It may be said (it is why the idea was chosen, and section 7
  says so), but not as something the system found.
- "Automated trading", "the agent trades" and "executes": no. The model proposes, a person approves, and what
  runs is a dry run. That is one of the two pass-or-fail lines.
- Not "plan", "strategy" or "scenario" for the same thing in two places: the glossary's words.
