"""The proposal as a card in the terminal: what `hack.decide` prints for a proposal whose forecast was stored
with its quarter-hours. It is the fallback for the approval console, so it shows what the console would: the
band, the two windows, every action in three cases, the critic's verdict, and it asks a person at a terminal.

The forecast is made up: 80 EUR/MWh all day, 20 from 13:00 to 15:00 and 200 from 19:00 to 21:00, Berlin time,
with a band of 15 either side.
"""
from datetime import date, timezone
from zoneinfo import ZoneInfo

import pytest

from hack import battery, card, decide, store

DAY = date(2026, 10, 15)
ACTION = "midday_to_evening"  # charges from 13:00, sells from 19:00
MODEL = battery.load()
HOURLY = {13: 20.0, 14: 20.0, 19: 200.0, 20: 200.0}  # local hour -> EUR/MWh
MEDIAN_MARKS = "▄▀"


def made_up_shown() -> dict:
    """A forecast in the shape tools.get_forecast stores."""
    zone, steps = ZoneInfo(MODEL["battery"]["zone"]), []
    for at in battery.quarter_hours(DAY, MODEL["battery"]):
        median = HOURLY.get(at.replace(tzinfo=timezone.utc).astimezone(zone).hour, 80.0)
        steps.append({"ts": f"{at:%Y-%m-%d %H:%M:%S}", "median": median, "q10": median - 15, "q90": median + 15})
    euros = battery.forecast_values(MODEL, DAY, steps)
    return {"day": f"{DAY:%Y-%m-%d}", "series": "TEST_PRICE", "steps": steps,
            "actions": [{"id": action["id"], "description": action["description"], **euros[action["id"]]}
                        for action in MODEL["action"]]}


def a_proposal(action_id: str = ACTION, shown: dict | None = None) -> str:
    forecast_id = store.save_forecast("TEST_PRICE", "2026-10-14 21:45:00", 96, shown or made_up_shown())
    return store.propose(forecast_id, "TEST_PRICE", "2026-10-14 21:45:00", action_id,
                         "The evening peak is the dearest stretch and midday the cheapest.", [], "proposer")


def printed_for(proposal_id: str, capsys) -> str:
    capsys.readouterr()
    assert decide.main([proposal_id]) == 0
    return capsys.readouterr().out


def test_the_card_names_the_day_the_action_and_its_windows(capsys):
    printed = printed_for(a_proposal(), capsys)
    assert "Thu 15 Oct 2026" in printed and "Europe/Berlin" in printed
    assert "CHARGE 13:00" in printed and "SELL 19:00" in printed
    assert "Charge from 13:00 to 15:00 and sell from 19:00 to 21:00, Berlin time." in printed
    assert "The evening peak is the dearest stretch" in printed  # the planner's reason
    assert "\x1b" not in printed  # no colour when the output is not a terminal


def test_the_chart_puts_the_median_in_its_band_on_the_batterys_clock():
    rows = card.chart(made_up_shown()["steps"], MODEL["battery"]["zone"])
    top, bottom = rows[0], rows[card.ROWS - 1]
    assert top.lstrip().startswith("215") and bottom.lstrip().startswith("5 ")  # EUR/MWh: q90's top, q10's bottom

    def marked(row: str) -> list[int]:
        return [n for n, char in enumerate(row) if char in MEDIAN_MARKS]

    dear, cheap = marked(top), marked(bottom)
    assert len(dear) == len(cheap) == 4  # two hours, one column per half-hour
    assert dear[0] - cheap[0] == 12  # 13:00 to 19:00
    assert any("░" in row for row in rows)  # the band, around the median

    axis = rows[card.ROWS + 1]
    hours = {label: axis.index(label) for label in ("00", "06", "12", "18", "24")}
    assert hours["06"] - hours["00"] == 12 and hours["24"] - hours["00"] == 48
    assert cheap[0] - hours["00"] == 26  # 13:00 is the 27th half-hour of the day


def test_the_windows_are_marked_under_their_hours():
    shown = made_up_shown()
    rows = card.chart(shown["steps"], MODEL["battery"]["zone"])
    marks = card.windows(MODEL, ACTION, shown["steps"])
    start = rows[card.ROWS + 1].index("00")
    assert marks.index(card.CHARGE_MARK) - start == 26 and marks.count(card.CHARGE_MARK) == 4
    assert marks.index(card.SELL_MARK) - start == 38 and marks.count(card.SELL_MARK) == 4
    assert card.windows(MODEL, battery.HOLD, shown["steps"]).strip() == ""


def test_every_action_is_listed_with_three_cases_and_the_proposed_one_is_marked(capsys):
    shown = made_up_shown()
    printed = printed_for(a_proposal(shown=shown), capsys)
    lines = {line.split()[1] if line.startswith("▸") else line.split()[0]: line
             for line in printed.splitlines() if line.strip() and line.split()[-1].lstrip("-").startswith("€")}
    assert list(lines) == [action["id"] for action in MODEL["action"]]  # the whole list, in file order
    assert [action_id for action_id, line in lines.items() if line.startswith("▸")] == [ACTION]
    best = next(action for action in shown["actions"] if action["id"] == ACTION)
    assert lines[ACTION].split()[-3:] == [card.euros(best[case]) for case in ("low", "median", "high")]
    assert lines[battery.HOLD].split()[-3:] == ["€0", "€0", "€0"]

    # and when each one charges and sells, on the battery's clock
    assert lines[ACTION].split()[2:4] == ["13:00-15:00", "19:00-21:00"]
    assert lines["night_to_morning"].split()[1:3] == ["03:00-05:00", "08:00-10:00"]
    assert lines["midday_to_late_evening"].split()[1:3] == ["13:00-15:00", "21:00-23:00"]
    assert ":" not in lines[battery.HOLD]  # hold has no window
    header = next(line for line in printed.splitlines() if line.split()[:1] == ["ACTION"])
    assert header.split() == ["ACTION", "CHARGE", "SELL", "LOW", "MEDIAN", "HIGH"]
    assert header.index("CHARGE") == lines[ACTION].index("13:00-15:00")  # the times sit under their headings
    assert header.index("SELL") == lines[ACTION].index("19:00-21:00")


def test_a_window_is_written_from_when_it_opens_to_when_it_closes():
    assert card.clock(MODEL, "13:00") == "13:00-15:00" and card.clock(MODEL, "22:00") == "22:00-00:00"


def test_a_loss_shows_its_sign():
    assert card.euros(-309.6) == "-€310" and card.euros(1661.4) == "€1,661" and card.euros(-0.2) == "€0"


def test_the_critics_verdict_is_on_the_card_in_all_three_states(capsys):
    proposal_id = a_proposal()
    assert "no review yet" in printed_for(proposal_id, capsys)
    store.review(proposal_id, "risk_checker", "concern", "Loses money if the evening comes in low.")
    flagged = printed_for(proposal_id, capsys)
    assert "flagged" in flagged and "Loses money if the evening comes in low." in flagged
    passed = a_proposal()
    store.review(passed, "risk_checker", "agree", "The low case still earns.")
    assert "passes" in printed_for(passed, capsys)


def test_colour_is_added_only_when_asked_and_comes_from_the_brand():
    proposal = store.get_proposal(a_proposal())
    shown = store.get_forecast(proposal["forecast_id"])["shown"]
    assert "\x1b[" in card.render(proposal, shown, colour=True)
    assert "\x1b[" not in card.render(proposal, shown, colour=False)
    assert set(card.palette()) >= {"accent", "good", "warn", "bad", "text", "muted", "bg"}


# --- the question, asked of a person at a terminal -------------------------------

@pytest.fixture
def at_a_terminal(monkeypatch):
    """Answers typed at the prompt, in order. Outside this fixture the tests are not at a terminal."""
    answers = []
    monkeypatch.setattr(decide, "at_terminal", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    return answers


def test_typing_approve_at_the_card_records_it_and_runs_the_dry_run(at_a_terminal, capsys):
    proposal_id = a_proposal()
    at_a_terminal.append("approve")
    assert decide.main([proposal_id, "--by", "test-person"]) == 0
    after = store.get_proposal(proposal_id)
    assert after["status"] == "executed" and after["decision"]["decided_by"] == "test-person"
    assert "DRY RUN" in capsys.readouterr().out


def test_typing_reject_records_it_and_logs_nothing(at_a_terminal):
    proposal_id = a_proposal()
    at_a_terminal.append("Reject")
    assert decide.main([proposal_id, "--by", "test-person"]) == 0
    after = store.get_proposal(proposal_id)
    assert after["status"] == "rejected" and after["execution"] is None


@pytest.mark.parametrize("answer", ["", "y", "a", "yes"])
def test_anything_but_the_whole_word_leaves_it_pending(at_a_terminal, answer):
    proposal_id = a_proposal()
    at_a_terminal.append(answer)
    assert decide.main([proposal_id]) == 0
    assert store.get_proposal(proposal_id)["status"] == "pending"


def test_nothing_is_asked_away_from_a_terminal_or_of_a_decided_proposal(monkeypatch, at_a_terminal):
    def never(prompt=""):
        raise AssertionError("asked for a decision")

    decided = a_proposal()
    at_a_terminal.append("reject")
    decide.main([decided, "--by", "test-person"])
    monkeypatch.setattr("builtins.input", never)
    assert decide.main([decided]) == 0  # already decided: shown, not asked again

    monkeypatch.setattr(decide, "at_terminal", lambda: False)
    pending = a_proposal()
    assert decide.main([pending]) == 0
    assert decide.main([pending, "approve"]) == 2  # as before: a decision needs a terminal
    assert store.get_proposal(pending)["status"] == "pending"
