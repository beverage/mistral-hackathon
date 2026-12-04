"""The backtest's arithmetic and the guard on the held-back period.

No model call and no held-back reading: the cut-off times are worked out from
the time the download ends, which is in data/history/pegelonline/KAUB_W.txt.
"""
import importlib.util
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from hack import backtest

ROOT = Path(__file__).resolve().parent.parent


def test_cut_off_times_follow_the_local_clock_across_the_clock_change():
    # German clocks go back on 25 October 2026: 05:00 local is 03:00 UTC the day before and 04:00 UTC that day.
    found = backtest.cut_offs(date(2026, 10, 24), datetime(2026, 11, 1))
    first_of_day = {day: utc for day, utc in reversed(found)}
    assert first_of_day[date(2026, 10, 24)] == datetime(2026, 10, 24, 3, 0)
    assert first_of_day[date(2026, 10, 25)] == datetime(2026, 10, 25, 4, 0)
    assert [utc.hour for day, utc in found if day == date(2026, 10, 26)] == [4, 10, 16, 22]


def test_the_held_back_window_of_the_3_december_download_is_the_one_in_prereg():
    assert backtest.FIRST_RUN_LAST == datetime(2026, 12, 3, 21, 30)  # 22:30 local
    found = backtest.cut_offs(backtest.HELD_BACK_FIRST, backtest.FIRST_RUN_LAST)
    assert len(found) == 185
    assert found[0] == (date(2026, 10, 16), datetime(2026, 10, 16, 3, 0))
    assert found[-1] == (date(2026, 12, 1), datetime(2026, 12, 1, 4, 0))
    assert len({day for day, _ in found}) == 47  # one 05:00 cut-off per day
    assert found[-1][1] + timedelta(hours=64) <= datetime(2026, 12, 3, 21, 30)


def test_the_held_back_run_takes_every_reading_loaded_unless_the_first_run_is_asked_for(monkeypatch, capsys):
    asked = []
    monkeypatch.setattr(backtest, "prereg", lambda: ("in force", "abc1234"))
    monkeypatch.setattr(backtest, "readings", lambda series, first, last: asked.append(last) or {})
    for flags in (["--held-back"], ["--held-back", "--first-run"]):
        monkeypatch.setattr(sys, "argv", ["backtest", *flags])
        assert backtest.main() == 1  # no readings: it stops before any forecast
    assert asked == [datetime(2100, 1, 1), backtest.FIRST_RUN_LAST]
    assert "not in the database" in capsys.readouterr().err


def test_pinball_loss_of_a_single_number_is_half_its_absolute_error():
    for outcome, guess in ((10.0, 4.0), (4.0, 10.0), (7.0, 7.0)):
        mean = sum(backtest.pinball(outcome, guess, level) for _, level in backtest.LEVELS) / len(backtest.LEVELS)
        assert mean == pytest.approx(abs(outcome - guess) / 2)


def test_one_cut_off_time_is_scored_against_what_was_read_later():
    origin = datetime(2026, 9, 1, 3, 0)
    values = {origin + timedelta(hours=h): 100.0 + 2 * h for h in (-24, 0, *backtest.HORIZONS_H)}  # 2 cm an hour
    steps = [{"step": s, "median": 110.0, "q10": 105.0, "q90": 115.0, "q01": 0.0, "q99": 500.0}
             for s in range(1, backtest.STEPS + 1)]
    found = backtest.compare(values, origin, steps)
    assert found[6] == {"persistence": 12.0, "drift": 0.0, "timestral": 2.0, "in80": True, "in98": True,
                        "pinball": pytest.approx((0.1 * 7 + 0.5 * 2 + 0.1 * 3) / 3)}  # 112 read; 105, 110, 115 forecast
    assert found[48]["timestral"] == 86.0 and not found[48]["in80"] and found[48]["in98"]

    del values[origin + timedelta(hours=24)]  # a missing reading drops that one comparison, not the cut-off time
    assert sorted(backtest.compare(values, origin, steps)) == [6, 12, 36, 48, 60]


def test_the_interval_is_repeatable_and_decides_the_verdict():
    by_day = [[-1.0 - day % 3, -0.5] for day in range(30)] + [[]]  # a day with nothing to compare is allowed
    low, high = backtest.interval(by_day, "seed")
    assert (low, high) == backtest.interval(by_day, "seed")
    assert low < high < 0 and backtest.verdict(low, high) == "beats"
    assert backtest.verdict(-1.0, 1.0) == "no clear difference"
    assert backtest.verdict(0.1, 2.0) == "loses"


def test_the_backtest_refuses_the_held_back_run_while_the_preregistration_is_a_draft(monkeypatch, capsys):
    def no_readings(*args):
        raise AssertionError("the held-back run went past the guard")

    monkeypatch.setattr(backtest, "readings", no_readings)
    monkeypatch.setattr(sys, "argv", ["backtest", "--held-back"])
    for state in (("DRAFT, not in force", "abc1234"), ("in force", "abc1234, with uncommitted changes"),
                  ("in force", "not committed")):
        monkeypatch.setattr(backtest, "prereg", lambda state=state: state)
        assert backtest.main() == 2
        assert "REFUSED" in capsys.readouterr().err


def test_the_loader_takes_held_back_readings_only_under_a_committed_preregistration(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("load_series", ROOT / "scripts" / "load_series.py")
    loader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loader)
    monkeypatch.setattr(loader, "ROOT", tmp_path)
    prereg = tmp_path / "PREREG.md"

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=test", "-c", "user.email=test@example.com",
                        *args], check=True, capture_output=True)

    with pytest.raises(SystemExit, match="not in force"):  # no file at all
        loader.prereg_commit()
    prereg.write_text("# Pre-registration\n\nStatus: DRAFT, not in force\n")
    with pytest.raises(SystemExit, match="not in force"):
        loader.prereg_commit()
    prereg.write_text("# Pre-registration\n\nStatus: in force\n")
    git("init", "-q")
    with pytest.raises(SystemExit, match="not committed"):  # in force, but only on disk
        loader.prereg_commit()
    git("add", "PREREG.md")
    git("commit", "-q", "-m", "prereg")
    assert loader.prereg_commit()
    prereg.write_text("# Pre-registration\n\nStatus: in force\n\nA later edit.\n")
    with pytest.raises(SystemExit, match="not committed"):  # changed after the commit
        loader.prereg_commit()
