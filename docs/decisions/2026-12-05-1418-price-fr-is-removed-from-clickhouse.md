# PRICE_FR is removed from ClickHouse

France is not used at all: `PRICE_FR` is dropped from `hack.points` on ClickHouse Cloud, and
`scripts/load_prices.py` loads `PRICE_DE_LU` alone unless `PRICE_FR` is named.

Quentin, Saturday 5 December 2026, owner of vertical 1.

Replaces: 2026-12-05-1356-france-is-cut.md
