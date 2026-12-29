"""Turn default probabilities into lending decisions, and score those decisions in dollars.

Plain functions on arrays: no database, no files. Every return is a fraction of dollars funded, so
0.05 means $5 earned per $100 lent. Inputs are matched by position; a pandas index is ignored.
"""

import hashlib

import numpy as np
import pandas as pd

MIN_DEFAULTS = 200  # fewer defaults than this and a band's own averages are mostly noise
GRADES = "ABCDEFG"  # LendingClub's own order, safest first


def _numbers(**columns):
    """Return the inputs as float arrays, or raise. A NaN here would silently spoil every sum below."""
    arrays = {name: np.asarray(values, dtype=float) for name, values in columns.items()}
    for name, array in arrays.items():
        if array.ndim != 1 or len(array) == 0:
            raise ValueError(f"{name} must be a non-empty one-dimensional array")
        if not np.isfinite(array).all():
            raise ValueError(f"{name} contains missing or infinite values")
    if len({len(array) for array in arrays.values()}) > 1:
        raise ValueError(f"different lengths: { {name: len(a) for name, a in arrays.items()} }")
    return list(arrays.values())


def _probabilities(p):
    if ((p < 0) | (p > 1)).any():
        raise ValueError("p must lie between 0 and 1")


# --- From probability to expected return ---


def fit_economics(p, default_flag, profit, funded):
    """Measure, in five bands of p, what repaid loans earn (g) and what defaults lose (l) per dollar."""
    p, default_flag, profit, funded = _numbers(p=p, default_flag=default_flag, profit=profit, funded=funded)
    _probabilities(p)
    if not np.isin(default_flag, [0, 1]).all():
        raise ValueError("default_flag must be 0 or 1")
    if (funded <= 0).any():
        raise ValueError("funded must be positive")

    repaid = default_flag == 0
    defaulted = default_flag == 1

    def profit_per_dollar(rows):
        # Sum over sum, not the mean of each loan's ratio: a $30,000 loan should count more than a $1,000 one.
        if not rows.any():
            raise ValueError("need both repaid and defaulted loans to measure g and l")
        return float(profit[rows].sum() / funded[rows].sum())

    g_all = profit_per_dollar(repaid)
    l_all = -profit_per_dollar(defaulted)  # minus, so that a loss is a positive number

    # A loan exactly on an edge joins the lower band, so loans with equal p always share a band.
    edges = np.quantile(p, [0.2, 0.4, 0.6, 0.8])
    band = np.searchsorted(edges, p, side="left")

    econ = {"p_mid": [], "g": [], "l": []}
    for b in range(5):
        in_band = band == b
        if not in_band.any():
            # Many equal p values can swallow a whole band. Repeat the band below, which holds those loans.
            # Band 0 always holds the smallest p, so there is always a band below.
            for values in econ.values():
                values.append(values[-1])
            continue
        enough = (in_band & defaulted).sum() >= MIN_DEFAULTS
        econ["p_mid"].append(float(np.median(p[in_band])))
        econ["g"].append(profit_per_dollar(in_band & repaid) if enough else g_all)
        econ["l"].append(-profit_per_dollar(in_band & defaulted) if enough else l_all)
    return econ


def expected_return(p, econ):
    """ER = (1 - p) * g(p) - p * l(p): the chance of repayment times the gain, less the chance of default
    times the loss."""
    (p,) = _numbers(p=p)
    _probabilities(p)
    p_mid, g, loss = _numbers(p_mid=econ["p_mid"], g=econ["g"], l=econ["l"])

    # Interpolation needs one value per p_mid, so bands that share a p_mid are averaged. This also sorts them.
    bands = pd.DataFrame({"p_mid": p_mid, "g": g, "l": loss}).groupby("p_mid").mean()

    # np.interp holds the end values constant outside the first and last p_mid.
    g_at_p = np.interp(p, bands.index, bands["g"])
    l_at_p = np.interp(p, bands.index, bands["l"])
    return (1 - p) * g_at_p - p * l_at_p


# --- From a score to a decision ---
# The score is any number where higher is better. The app uses the chance of repayment, 1 - p.


def choose_cutoff(score, profit):
    """Return the cutoff with the highest total actual profit when approving score >= cutoff.

    Approving everyone returns the lowest score. Approving nobody earns exactly 0 and returns infinity.
    If two cutoffs earn the same, the higher one wins: fewer loans for the same money is less risk.
    """
    score, profit = _numbers(score=score, profit=profit)

    # One row per distinct score, so tied loans move together. Running total from the best score downwards.
    profit_at_score = pd.Series(profit).groupby(score).sum().sort_index(ascending=False)
    # Rounded to cents, so floating-point dust cannot decide a tie.
    total_profit = profit_at_score.cumsum().round(2)

    if total_profit.max() <= 0:
        return float("inf")
    return float(total_profit.idxmax())  # idxmax takes the first maximum, which is the highest score


def review_limits(score, cutoff, share=0.10):
    """Return (lo, hi), both inclusive: the score range of the `share` of loans ranked nearest the cutoff.

    If the cutoff is close to either end, the window slides inwards so that it still covers `share`.
    Loans tied with a limit are reviewed too, so heavy ties can push the count above `share`.
    """
    (score,) = _numbers(score=score)
    if np.isnan(cutoff):
        raise ValueError("cutoff is missing")
    n_review = round(share * len(score))
    if not 1 <= n_review <= len(score):
        raise ValueError(f"share={share} of {len(score)} loans is not a usable review band")

    ranked = np.sort(score)
    at_cutoff = np.searchsorted(ranked, cutoff)  # number of loans below the cutoff
    start = at_cutoff - n_review // 2  # half the window below the cutoff, half above
    start = min(max(start, 0), len(score) - n_review)
    return float(ranked[start]), float(ranked[start + n_review - 1])


def decide(score, cutoff, lo, hi):
    """Label each loan. Review is checked first because the band straddles the cutoff."""
    (score,) = _numbers(score=score)
    if np.isnan([cutoff, lo, hi]).any() or lo > hi:
        raise ValueError(f"bad limits: cutoff={cutoff}, lo={lo}, hi={hi}")
    in_review = (score >= lo) & (score <= hi)
    return np.where(in_review, "review", np.where(score >= cutoff, "approve", "reject"))


# --- Rules to compare: each gives every loan a weight from 0 to 1, and the weights sum to K ---


def _whole_places(k, n):
    """K as a whole number of loans. The only place K is rounded, so every rule gets the same K.

    70% of N is rarely whole. It goes to the nearest loan (an exact half goes to the even number).
    Rounding down instead would lose a loan whenever 0.7 * N lands on 62.99999 rather than 63.
    """
    if not 0 <= k <= n:  # also catches NaN
        raise ValueError(f"k={k} must lie between 0 and the number of loans, {n}")
    return round(k)


def _id_hash(loan_id):
    """The same number for an id on every run and machine. Python's hash() is salted for text."""
    return int.from_bytes(hashlib.sha256(str(loan_id).encode()).digest()[:8], "big")


def weights_top_k(score, ids, k):
    """Weight 1 for the K highest scores. Ties go to the smallest hash of the id.

    The hash is arbitrary but repeatable. Row order or the raw id would favour older or newer loans.
    """
    (score,) = _numbers(score=score)
    ids = pd.Series(ids)
    if len(ids) != len(score) or ids.isna().any() or ids.duplicated().any():
        raise ValueError("ids must be unique, present, and one per score")
    places = _whole_places(k, len(score))

    hashes = np.array([_id_hash(i) for i in ids.tolist()], dtype=np.uint64)
    best_first = np.lexsort((hashes, -score))  # lexsort sorts by its last key first: score, then hash
    weights = np.zeros(len(score))
    weights[best_first[:places]] = 1.0
    return weights


def weights_grade(grade, k):
    """Fill K places from grade A downwards. The grade that does not fit shares what is left equally.

    Fractions give that grade its average result, instead of depending on which of its loans we pick.
    """
    grade = np.asarray(grade, dtype=object)
    if not pd.Series(grade).isin(list(GRADES)).all():
        raise ValueError("grade must be a letter from A to G for every loan")
    left = _whole_places(k, len(grade))

    weights = np.zeros(len(grade))
    for letter in GRADES:
        in_grade = grade == letter
        filled = min(left, in_grade.sum())
        if filled > 0:
            weights[in_grade] = filled / in_grade.sum()
            left -= filled
    return weights


def weights_random(n, k):
    """The average result of picking K of n loans at random: every loan gets weight K / n."""
    return np.full(n, _whole_places(k, n) / n)


# --- Scoring the rules ---


def drop_review(weights, decision):
    """Second figure: loans sent to review are not funded, so they earn 0 and lend $0.

    Apply it to the rule that owns the review band, then call `compare` as usual. That rule then
    funds fewer than K loans, which makes this a pessimistic figure for it.
    """
    decision = np.asarray(decision)
    if len(decision) != len(weights):
        raise ValueError("weights and decision have different lengths")
    return np.where(decision == "review", 0.0, weights)


def compare(weights, profit, funded, reference="xgb"):
    """One row per rule: loans, profit, dollars funded, profit per $100, and the gap to the reference.

    `diff` is reference minus rule, so a positive number means the reference earned more.
    `diff_low` and `diff_high` are its 95% interval. An interval that includes 0 shows no clear winner.
    `profit_per_100` is NaN for a rule that funds nothing, because no dollars were lent.
    `diff_per_100`, with its own interval, is the fairer comparison: at equal loan counts, a rule can raise
    total profit just by picking bigger loans.
    """
    profit, funded = _numbers(profit=profit, funded=funded)
    if reference not in weights:
        raise ValueError(f"reference {reference!r} is not one of {list(weights)}")
    n = len(profit)
    if n < 2:
        raise ValueError("need at least two loans for an interval")
    if (funded <= 0).any():
        raise ValueError("funded must be positive")

    def per_100(w):
        """Profit per $100, and how much each loan pushes it up or down (the usual linear approximation)."""
        lent = (w * funded).sum()
        if lent <= 0:
            return np.nan, np.full(n, np.nan)
        rate = (w * profit).sum() / lent
        return 100 * rate, 100 * w * (profit - rate * funded) / lent

    rows = {}
    for name, w in weights.items():
        w, w_ref, _ = _numbers(rule_weights=w, reference_weights=weights[reference], profit=profit)
        if ((w < 0) | (w > 1)).any():
            raise ValueError(f"weights for {name!r} must lie between 0 and 1")

        rule_profit = (w * profit).sum()
        rule_funded = (w * funded).sum()

        # Compare loan by loan. Loans both rules treat alike give d = 0, so they add no noise to the gap.
        d = (w_ref - w) * profit
        # The standard error of a sum of n values is sqrt(n) * sd. ddof=1 is the usual sample sd.
        margin = 1.96 * np.sqrt(n) * d.std(ddof=1)

        (rate_ref, push_ref), (rate, push) = per_100(w_ref), per_100(w)
        margin_100 = 1.96 * np.sqrt(n) * (push_ref - push).std(ddof=1)
        rows[name] = {
            "loans": w.sum(),
            "profit": rule_profit,
            "funded": rule_funded,
            "profit_per_100": rate,
            "diff_per_100": rate_ref - rate,
            "diff_per_100_low": rate_ref - rate - margin_100,
            "diff_per_100_high": rate_ref - rate + margin_100,
            "diff": d.sum(),
            "diff_low": d.sum() - margin,
            "diff_high": d.sum() + margin,
        }
    return pd.DataFrame.from_dict(rows, orient="index")
