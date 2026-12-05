"""The day-ahead prices: reading Energy-Charts' answer and counting what is wrong with a series
(scripts/pull_prices.py), and the line between the development period and the held-back one
(scripts/load_prices.py). No network and no table: the answers are made up here."""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pull = script("pull_prices")
load = script("load_prices")

T0 = int(datetime(2025, 9, 30, 22, 0, tzinfo=timezone.utc).timestamp())  # the first 15-minute reading
STEP = 900


def answer(stamps, prices, unit="EUR / MWh"):
    """An answer shaped like the API's."""
    return json.dumps({"license_info": "CC BY 4.0", "unix_seconds": stamps, "price": prices, "unit": unit,
                       "deprecated": False}).encode()


def test_the_answer_is_read_as_pairs_and_a_null_or_negative_price_is_kept():
    body = answer([T0, T0 + STEP, T0 + 2 * STEP], [61.84, None, -0.01])
    assert pull.parse(body) == [(T0, 61.84), (T0 + STEP, None), (T0 + 2 * STEP, -0.01)]


def test_an_answer_with_uneven_arrays_or_another_unit_is_refused():
    with pytest.raises(ValueError, match="2 times and 1 prices"):
        pull.parse(answer([T0, T0 + STEP], [61.84]))
    with pytest.raises(ValueError, match="unit"):
        pull.parse(answer([T0], [6.184], unit="ct / kWh"))


def test_a_clean_series_has_no_gap_on_the_day_the_clocks_change():
    # 25 October 2026 has 25 hours in Paris: 100 readings, and still 900 s apart, because the times are UTC.
    start = int(datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc).timestamp())
    rows = [(start + i * STEP, 50.0) for i in range(100)]
    assert pull.check(rows) == {"readings": 100, "first (UTC)": "2026-10-24 22:00", "last (UTC)": "2026-10-25 22:45",
                                "gaps": 0, "missing": 0, "duplicates": 0, "nulls": 0}


def test_the_check_counts_gaps_missing_readings_duplicates_and_nulls():
    rows = [
        (T0, 10.0),
        (T0 + 1 * STEP, 10.0),
        # T0 + 2 steps was never sent: a gap of one reading
        (T0 + 3 * STEP, 10.0),
        (T0 + 4 * STEP, None),  # two times sent with no price: a gap of two readings
        (T0 + 5 * STEP, None),
        (T0 + 6 * STEP, -5.0),
        (T0 + 6 * STEP, -5.0),  # the same time twice
        (T0 + 7 * STEP, 10.0),
        (T0 + 11 * STEP, 10.0),  # an hourly step: three readings missing
    ]
    expected = {"readings": 7, "first (UTC)": "2025-09-30 22:00", "last (UTC)": "2025-10-01 00:45",
                "gaps": 3, "missing": 6, "duplicates": 1, "nulls": 2}
    assert pull.check(rows) == expected
    assert pull.check(rows[::-1]) == expected  # the order the rows arrive in does not matter


def test_a_series_with_no_priced_reading_is_checked_without_an_error_and_the_table_has_a_line_per_series():
    empty = pull.check([(T0, None)])
    assert empty["readings"] == 0 and empty["nulls"] == 1 and empty["first (UTC)"] == "-"
    lines = pull.table({"PRICE_FR": pull.check([(T0, 1.0)]), "PRICE_DE_LU": empty}).splitlines()
    assert lines[0] == "| series | readings | first (UTC) | last (UTC) | gaps | missing | duplicates | nulls |"
    assert lines[2] == "| PRICE_FR | 1 | 2025-09-30 22:00 | 2025-09-30 22:00 | 0 | 0 | 0 | 0 |"
    assert len(lines) == 4


def test_readings_after_15_october_are_left_out_unless_held_back():
    assert load.DEV_END == int(datetime(2026, 10, 15, 21, 45, tzinfo=timezone.utc).timestamp())
    rows = [(load.DEV_END - STEP, 30.0), (load.DEV_END, -12.5), (load.DEV_END + STEP, 99.0)]
    assert load.period(rows, held_back=False) == rows[:2]
    assert load.period(rows, held_back=True) == rows


def test_lines_for_the_table_are_in_utc_and_a_row_with_no_price_has_none():
    rows = [(load.DEV_END - STEP, None), (load.DEV_END, -12.5)]
    assert load.tsv("PRICE_FR", rows) == ["PRICE_FR\t2026-10-15 21:45:00\t-12.5"]


def test_held_back_is_refused_until_the_prices_pre_registration_is_in_force_and_committed(tmp_path, monkeypatch):
    monkeypatch.setattr(load, "ROOT", tmp_path)
    assert load.PREREG_FILE == "PREREG-PRICES.md"
    with pytest.raises(SystemExit, match="REFUSED: PREREG-PRICES.md is not in force"):
        load.prereg_commit()
    (tmp_path / load.PREREG_FILE).write_text("# Pre-registration\n\nStatus: draft\n")
    with pytest.raises(SystemExit, match="not in force"):
        load.prereg_commit()
    (tmp_path / load.PREREG_FILE).write_text("# Pre-registration\n\nStatus: in force\n")
    with pytest.raises(SystemExit, match="not committed"):  # tmp_path is not in any commit
        load.prereg_commit()
