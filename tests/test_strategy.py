"""Offline checks for the near-certain filter and symbol naming."""

import importlib.util
import pathlib
import sys
import time

SPEC = importlib.util.spec_from_file_location(
    "strategy",
    pathlib.Path(__file__).resolve().parents[1] / "python" / "strategy.py")
strategy = importlib.util.module_from_spec(SPEC)
sys.modules["strategy"] = strategy
SPEC.loader.exec_module(strategy)

NOW = time.time()
ENDS = NOW + 7 * strategy.DAY


def test_near_certain_contract_qualifies():
    assert strategy.eligible(0.95, 0.01, 50000, ENDS, NOW)


def test_coin_flip_contract_is_rejected():
    assert not strategy.eligible(0.50, 0.01, 50000, ENDS, NOW)


def test_wide_spread_is_rejected():
    assert not strategy.eligible(0.95, 0.05, 50000, ENDS, NOW)


def test_contract_ending_inside_race_is_rejected():
    assert not strategy.eligible(0.95, 0.01, 50000,
                                 NOW - strategy.DAY, NOW)


def test_symbol_shape():
    symbol = strategy.symbol_for("will-it-rain-tomorrow", "YES", "123")
    assert symbol == "WILL_IT_RAIN_TOMORROW_YES.POLYMARKET"
    assert len(symbol) <= 64


if __name__ == "__main__":
    test_near_certain_contract_qualifies()
    test_coin_flip_contract_is_rejected()
    test_wide_spread_is_rejected()
    test_contract_ending_inside_race_is_rejected()
    test_symbol_shape()
    print("ok")
