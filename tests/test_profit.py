"""Expected values are worked out by hand in the comments, not recomputed with the code's own formulas."""

import numpy as np
import pytest

from src.profit import (
    choose_cutoff,
    compare,
    decide,
    drop_review,
    expected_return,
    fit_economics,
    review_limits,
    weights_grade,
    weights_random,
    weights_top_k,
)

INF = float("inf")
NAN = float("nan")


def loans(groups):
    """Build p, default_flag, profit, funded from (count, p, default_flag, profit, funded) rows."""
    counts = [g[0] for g in groups]
    return [np.repeat([g[i] for g in groups], counts) for i in range(1, 5)]


# --- fit_economics ---


def test_g_and_l_are_dollar_weighted():
    # Every band: 200 repaid and 200 defaulted, so exactly at the minimum of 200 and not sparse.
    # Repaid:    $100 loan earns 10, $300 loan earns 50.  g = 60 / 400 = 0.15 (mean of ratios: 0.133)
    # Defaulted: $100 loan loses 40, $300 loan loses 160. l = 200 / 400 = 0.50 (mean of ratios: 0.467)
    # The top band earns and loses half as much: g = 30 / 400 = 0.075, l = 100 / 400 = 0.25.
    groups = []
    for p in [0.1, 0.2, 0.3, 0.4]:
        groups += [(100, p, 0, 10, 100), (100, p, 0, 50, 300), (100, p, 1, -40, 100), (100, p, 1, -160, 300)]
    groups += [
        (100, 0.5, 0, 5, 100),
        (100, 0.5, 0, 25, 300),
        (100, 0.5, 1, -20, 100),
        (100, 0.5, 1, -80, 300),
    ]

    econ = fit_economics(*loans(groups))

    assert econ["p_mid"] == pytest.approx([0.1, 0.2, 0.3, 0.4, 0.5])
    assert econ["g"] == pytest.approx([0.15, 0.15, 0.15, 0.15, 0.075])
    assert econ["l"] == pytest.approx([0.50, 0.50, 0.50, 0.50, 0.25])


def test_sparse_band_uses_all_train():
    # The first band has 199 defaults, one short. Its own values would be g = 0.20, l = 0.30.
    groups = [(201, 0.1, 0, 20, 100), (199, 0.1, 1, -30, 100)]
    for p in [0.2, 0.3, 0.4, 0.5]:
        groups += [(200, p, 0, 10, 100), (200, p, 1, -50, 100)]

    econ = fit_economics(*loans(groups))

    # All-train g = (201*20 + 800*10) / (1001*100) = 12020 / 100100 = 0.12007992
    # All-train l = (199*30 + 800*50) / ( 999*100) = 45970 /  99900 = 0.46016016
    assert econ["g"] == pytest.approx([0.12007992, 0.10, 0.10, 0.10, 0.10])
    assert econ["l"] == pytest.approx([0.46016016, 0.50, 0.50, 0.50, 0.50])


def test_equal_p_values_do_not_break_the_bands():
    # One p for everyone: a single real band, repeated. g = 10/100, l = 50/100. ER = 0.8*0.1 - 0.2*0.5 = -0.02
    econ = fit_economics(*loans([(800, 0.2, 0, 10, 100), (200, 0.2, 1, -50, 100)]))
    assert econ["p_mid"] == pytest.approx([0.2] * 5)
    assert expected_return([0.1, 0.2], econ) == pytest.approx([0.04, -0.02])  # 0.9*0.1 - 0.1*0.5 = 0.04


# --- expected_return ---


def test_expected_return_at_between_and_beyond_midpoints():
    econ = {
        "p_mid": [0.1, 0.2, 0.3, 0.4, 0.5],
        "g": [0.10, 0.12, 0.14, 0.16, 0.18],
        "l": [0.50, 0.50, 0.60, 0.60, 0.70],
    }
    p = [0.20, 0.25, 0.05, 0.60]
    # at 0.20:      0.80*0.12 - 0.20*0.50 = 0.0960 - 0.1000 = -0.004
    # between 0.25: g = 0.13, l = 0.55.  0.75*0.13 - 0.25*0.55 = 0.0975 - 0.1375 = -0.040
    # below 0.05:   0.95*0.10 - 0.05*0.50 = 0.0950 - 0.0250 =  0.070
    # above 0.60:   0.40*0.18 - 0.60*0.70 = 0.0720 - 0.4200 = -0.348
    assert expected_return(p, econ) == pytest.approx([-0.004, -0.040, 0.070, -0.348])


def test_bands_sharing_a_midpoint_are_averaged():
    econ = {"p_mid": [0.1, 0.2, 0.2, 0.3, 0.4], "g": [0.1, 0.1, 0.2, 0.2, 0.2], "l": [0.5] * 5}
    # g at 0.2 = (0.1 + 0.2) / 2 = 0.15.  0.8*0.15 - 0.2*0.5 = 0.02
    assert expected_return([0.2], econ) == pytest.approx([0.02])


# --- choose_cutoff ---


@pytest.mark.parametrize(
    "er, profit, cutoff",
    [
        # Running totals 100, 80, 130, -70: best is 130, reached at 0.01.
        ([0.05, 0.03, 0.01, -0.02], [100, -20, 50, -200], 0.01),
        # The two loans at 0.03 net -50 together. Splitting them would wrongly pick 0.03 for a total of 60.
        ([0.05, 0.03, 0.03], [10, 50, -100], 0.05),
        # 0.05 and 0.03 both total 10: take the one with fewer loans.
        ([0.05, 0.03], [10, 0], 0.05),
        # Every loan earns: approve everyone, so the cutoff is the lowest ER.
        ([0.05, 0.03, -0.01], [10, 20, 30], -0.01),
        # Every loan loses: approve nobody.
        ([0.05, 0.03], [-10, -20], INF),
        # The best total is 0, the same as approving nobody.
        ([0.05, 0.03], [0, -20], INF),
    ],
)
def test_choose_cutoff(er, profit, cutoff):
    assert choose_cutoff(er, profit) == cutoff
    assert choose_cutoff(er[::-1], profit[::-1]) == cutoff


# --- review_limits and decide ---


@pytest.mark.parametrize(
    "cutoff, lo, hi",
    [
        (0.40, 0.35, 0.44),  # five below the cutoff, then the cutoff loan and four above
        (0.00, 0.00, 0.09),  # approve everyone: the window slides up
        (INF, 0.90, 0.99),  # approve nobody: the window slides down
    ],
)
def test_review_covers_ten_percent(cutoff, lo, hi):
    er = np.arange(100) / 100  # 0.00, 0.01, ... 0.99
    np.random.default_rng(0).shuffle(er)
    limits = review_limits(er, cutoff)
    assert limits == (lo, hi)
    assert (decide(er, cutoff, *limits) == "review").sum() == 10


def test_decide():
    labels = decide([0.09, 0.06, 0.05, 0.04, 0.01], cutoff=0.05, lo=0.04, hi=0.06)
    assert labels.tolist() == ["approve", "review", "review", "review", "reject"]
    # A loan exactly at the cutoff is approved, as in choose_cutoff (band moved away to show it).
    assert decide([0.05], cutoff=0.05, lo=0.10, hi=0.20).tolist() == ["approve"]


# --- weights ---


def test_top_k_breaks_ties_by_id_hash():
    # `printf 1 | sha256sum` and so on: 1 -> 6b86..., 2 -> d473..., 3 -> 4e07..., 4 -> 4b22...
    # Smallest first: 4, 3, 1, 2. Id 5 has the best score, so it goes in before any tie is considered.
    score = [0.1, 0.1, 0.1, 0.1, 0.9]
    assert weights_top_k(score, [1, 2, 3, 4, 5], 3).tolist() == [0, 0, 1, 1, 1]
    assert weights_top_k(score, [4, 3, 2, 1, 5], 3).tolist() == [1, 1, 0, 0, 1]  # same ids, new order


def test_grade_splits_the_marginal_grade():
    # K = 4: two A loans take 2 places, no B loans, and the four C loans share the other 2: 2/4 = 0.5.
    grade = ["C", "A", "C", "D", "A", "C", "C"]
    assert weights_grade(grade, 4).tolist() == [0.5, 1, 0.5, 0, 1, 0.5, 0.5]


GRADE_10 = list("ABBCCCDEFG")
SCORE_10 = [0.5, 0.1, 0.1, 0.9, 0.3, 0.3, 0.3, 0.2, 0.8, 0.7]


@pytest.mark.parametrize("k, places", [(0, 0), (1, 1), (4, 4), (0.7 * 9, 6), (6.7, 7), (10, 10)])
def test_every_rule_fills_the_same_k(k, places):  # 0.7 * 9 = 6.3 -> 6
    assert weights_top_k(SCORE_10, range(10), k).sum() == places
    assert weights_grade(GRADE_10, k).sum() == pytest.approx(places)
    assert weights_random(10, k).sum() == pytest.approx(places)


def test_all_rules_tie_when_everyone_is_funded():
    profit = [10, -20, 30, -40, 50, 60, -70, 80, -90, 100]  # sums to 110
    funded = [100] * 10
    weights = {
        "xgb": weights_top_k(SCORE_10, range(10), 10),
        "grade": weights_grade(GRADE_10, 10),
        "random": weights_random(10, 10),
    }
    table = compare(weights, profit, funded)
    assert table["profit"].tolist() == [110, 110, 110]
    assert table["profit_per_100"].tolist() == [11, 11, 11]
    assert (table[["diff", "diff_low", "diff_high"]] == 0).all().all()


# --- compare ---


def test_compare_by_hand():
    profit = [10, -20, 30, 40]
    funded = [100, 200, 300, 400]
    table = compare({"xgb": [1, 0, 1, 0], "grade": [1, 1, 0, 0]}, profit, funded)

    # xgb: profit 10 + 30 = 40 on 400 funded = 10 per $100.
    assert table.loc["xgb"].tolist() == pytest.approx([2, 40, 400, 10, 0, 0, 0, 0, 0, 0])
    # grade: profit 10 - 20 = -10 on 300 funded = -3.33333333 per $100.
    # d = (1-1)*10, (0-1)*-20, (1-0)*30, (0-0)*40 = 0, 20, 30, 0. Sum 50, mean 12.5.
    # Squared deviations 156.25 + 56.25 + 306.25 + 156.25 = 675. 675 / 3 = 225, so sd = 15.
    # Margin = 1.96 * sqrt(4) * 15 = 58.8. Interval 50 - 58.8 = -8.8 to 50 + 58.8 = 108.8.
    # Per $100: 10 - -3.33333333 = 13.33333333. Each loan's push is 100 * w * (profit - rate * funded) / lent.
    # xgb: 10 - 0.1*100 = 0 and 30 - 0.1*300 = 0, so no push at all.
    # grade: 100 * (10 + 3.33333333) / 300 = 4.44444444 and 100 * (-20 + 6.66666667) / 300 = -4.44444444.
    # Squares 19.75308642 * 2 = 39.50617284. Over 3 = 13.16872428, so sd = 3.62887369.
    # Margin = 1.96 * 2 * 3.62887369 = 14.22518486.
    expected = [2, -10, 300, -3.33333333, 13.33333333, -0.89185153, 27.55851819, 50, -8.8, 108.8]
    assert table.loc["grade"].tolist() == pytest.approx(expected)


def test_drop_review_makes_review_loans_earn_zero():
    w = drop_review([1, 1, 0.5, 0], ["approve", "review", "review", "reject"])
    assert w.tolist() == [1, 0, 0, 0]
    table = compare({"xgb": w}, [10, 20, 30, 40], [100, 100, 100, 100])
    assert table.loc["xgb", ["profit", "funded"]].tolist() == [10, 100]


# --- row order and bad input ---


def test_row_order_does_not_matter():
    rng = np.random.default_rng(1)
    n = 3000
    p = rng.uniform(0.1, 0.9, n).round(2)  # rounded, so there are plenty of ties
    default_flag = (rng.uniform(size=n) < p).astype(int)
    funded = rng.integers(1, 30, n) * 1000.0
    profit = np.where(default_flag == 1, -0.4, 0.3) * funded
    ids = np.arange(n)
    grade = rng.choice(list("ABCDEFG"), n)

    def run(rows):
        econ = fit_economics(p[rows], default_flag[rows], profit[rows], funded[rows])
        er = expected_return(p[rows], econ).round(12)
        cutoff = choose_cutoff(er, profit[rows])
        weights = {"xgb": weights_top_k(er, ids[rows], 1000), "grade": weights_grade(grade[rows], 1000)}
        table = compare(weights, profit[rows], funded[rows])
        return [*econ["g"], *econ["l"], cutoff, *review_limits(er, cutoff), *table.to_numpy().ravel()]

    assert run(rng.permutation(n)) == pytest.approx(run(ids))


@pytest.mark.parametrize(
    "call",
    [
        lambda: fit_economics([0.1, 0.2], [0, 1], [NAN, -5], [100, 100]),
        lambda: fit_economics([0.1, 0.2], [0, None], [5, -5], [100, 100]),
        lambda: expected_return([NAN], {"p_mid": [0.1], "g": [0.1], "l": [0.5]}),
        lambda: expected_return([0.1], {"p_mid": [0.1], "g": [NAN], "l": [0.5]}),
        lambda: choose_cutoff([0.1, NAN], [1, 2]),
        lambda: choose_cutoff([0.1, 0.2], [1, NAN]),
        lambda: review_limits([NAN] * 10, 0.1),
        lambda: decide([0.1], NAN, 0.0, 0.2),
        lambda: weights_top_k([NAN, 1], [1, 2], 1),
        lambda: weights_top_k([0.5, 1], [1, None], 1),
        lambda: weights_grade(["A", None], 1),
        lambda: weights_random(10, NAN),
        lambda: compare({"xgb": [1, NAN]}, [1, 2], [100, 100]),
        lambda: compare({"xgb": [1, 1]}, [1, NAN], [100, 100]),
    ],
)
def test_missing_values_raise(call):
    with pytest.raises(ValueError):
        call()


def test_other_bad_input_raises():
    with pytest.raises(ValueError, match="different lengths"):
        choose_cutoff([0.1, 0.2], [1])
    with pytest.raises(ValueError, match="between 0 and 1"):
        expected_return([12.5], {"p_mid": [0.1], "g": [0.1], "l": [0.5]})  # a percent, not a fraction
    with pytest.raises(ValueError, match="unique"):
        weights_top_k([0.1, 0.2], [7, 7], 1)
    with pytest.raises(ValueError, match="k=3"):
        weights_random(2, 3)
    with pytest.raises(ValueError, match="reference"):
        compare({"lr": [1, 1]}, [1, 2], [100, 100])
