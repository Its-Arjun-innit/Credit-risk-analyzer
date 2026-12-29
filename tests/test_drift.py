import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from src.drift import FLOOR, level, outcome_table, psi, psi_table
from src.features import FEATURES


def test_identical_samples_give_zero():
    x = pd.Series(np.random.default_rng(0).normal(size=5000))
    x[:50] = np.nan
    assert psi(x, x) == pytest.approx(0)
    assert psi(["a", "b", None], ["a", "b", None]) == pytest.approx(0)


def test_two_bins_by_hand():
    # Expected shares 0.5 and 0.5, actual shares 0.8 and 0.2:
    # (0.8 - 0.5) * ln(0.8 / 0.5) + (0.2 - 0.5) * ln(0.2 / 0.5)
    #   = 0.3 * 0.470004 + (-0.3) * (-0.916291) = 0.141001 + 0.274887 = 0.415888
    assert psi(["a"] * 5 + ["b"] * 5, ["a"] * 8 + ["b"] * 2) == pytest.approx(0.415888, abs=1e-6)
    # The same shares as numbers: every decile of the 0s and 1s is 0, 0.5 or 1, and the extra bins stay empty.
    assert psi([0.0] * 5 + [1.0] * 5, [0.0] * 8 + [1.0] * 2) == pytest.approx(0.415888, abs=1e-6)


def test_a_clear_shift_is_a_warning():
    x = np.random.default_rng(1).normal(size=5000)
    assert level(psi(x, x + 1)) == "warning"
    assert level(psi(x, np.random.default_rng(2).normal(size=5000))) == "stable"


def test_levels_at_the_limits():
    assert [level(v) for v in (0.0999, 0.1, 0.2, 0.2001)] == ["stable", "watch", "watch", "warning"]


# One new bin takes 20% of the loans and the other bins shrink in proportion:
# (0.2 - FLOOR) * ln(0.2 / FLOOR) + (0.8 - 1) * ln(0.8)
NEW_BIN = (0.2 - FLOOR) * math.log(0.2 / FLOOR) + (0.8 - 1) * math.log(0.8)


def test_missing_values_have_their_own_bin():
    x = np.arange(100.0)
    assert psi(x, np.r_[np.repeat(x, 4), [np.nan] * 100]) == pytest.approx(NEW_BIN)
    assert psi(["a"] * 10, ["a"] * 8 + [None] * 2) == pytest.approx(NEW_BIN)


def test_unseen_level_has_its_own_bin():
    assert psi(["a"] * 10, ["a"] * 8 + ["new"] * 2) == pytest.approx(NEW_BIN)
    # Unseen and missing are different bins, so 10% of each is not the same as 20% of one.
    assert psi(["a"] * 10, ["a"] * 8 + ["new", None]) != pytest.approx(NEW_BIN)


def test_repeated_edges_and_empty_bins_stay_finite():
    zeros = np.r_[np.zeros(85), np.ones(10), np.full(5, 3.0)]  # eight of the nine deciles are 0
    assert psi(zeros, zeros) == pytest.approx(0)
    assert 0.2 < psi(zeros, np.full(100, 3.0)) < math.inf  # the bin that held the zeros is now empty
    assert 0.2 < psi(np.arange(100.0), np.full(10, 1e9)) < math.inf  # beyond the training range
    with pytest.raises(ValueError):
        psi(zeros, [])


class DtiModel:
    """A stand-in for a fitted pipeline: the probability of default is dti / 100."""

    def predict_proba(self, X):
        return np.column_stack([1 - X["dti"] / 100, X["dti"] / 100])


def test_tables_by_quarter():
    # g = 0.2 and l = 0.4 everywhere, so ER = 0.2 * (1 - p) - 0.4 * p = 0.2 - 0.6p.
    M = {"pipeline": DtiModel(), "calibrator": {"a": 1.0, "b": 0.0},
         "economics": {"p_mid": [0.1] * 5, "g": [0.2] * 5, "l": [0.4] * 5}}  # fmt: skip
    bundle = {"models": {"xgb": M}, "policy": {"model": "xgb"}}
    loans = pd.DataFrame(1.0, index=range(4), columns=FEATURES)
    loans[["home_ownership", "purpose"]] = "a"
    loans["dti"] = [10.0, 30.0, 20.0, 20.0]
    train = loans.copy()
    # 2015 dates on purpose: a later year goes through the same functions.
    loans["issue_d"] = [date(2015, 1, 1), date(2015, 3, 1), date(2015, 4, 1), date(2015, 4, 1)]
    loans["default_flag"] = [0, 1, 0, 0]
    loans["funded_amnt"] = [3000.0, 1000.0, 1000.0, 1000.0]
    loans["actual_profit"] = [600.0, -400.0, 100.0, 200.0]

    table = psi_table(train, loans, bundle)
    assert table["feature"].tolist() == [*FEATURES, "xgb_probability"] * 2
    assert table["quarter"].unique().tolist() == ["2015Q1", "2015Q2"]
    shifted = table[table["psi"] > 1e-9]
    assert set(shifted["feature"]) == {"dti", "xgb_probability"}

    first, second = outcome_table(loans, bundle).to_dict("records")
    # Q1: p = 0.1 and 0.3, ER = 0.14 and 0.02, weighted 3:1 by dollars = 0.11. Actual (600 - 400) / 4000 = 0.05.
    assert first == pytest.approx({
        "quarter": "2015Q1", "loans": 2, "predicted_default_rate": 0.2, "actual_default_rate": 0.5,
        "predicted_return": 0.11, "actual_return": 0.05})  # fmt: skip
    assert (second["quarter"], second["actual_return"]) == ("2015Q2", pytest.approx(0.15))
