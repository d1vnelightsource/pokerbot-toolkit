"""Interval estimates used in every report. All are 95% intervals.

In the arena one observation is a PAIR of matches: the same deals played twice with the
seats swapped. The two results are related, so counting them separately would be wrong.
"""
from math import sqrt


def t_factor(freedom):
    """Student's t instead of 1.96: small samples need wider intervals. Good from 3 upwards."""
    z, v = 1.959964, max(freedom, 1)
    return (z + (z**3 + z) / (4 * v) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * v**2)
            + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * v**3))


# Looking at results several times and stopping when they please us raises the error rate.
# With at most four looks, intervals this much wider keep it at 5% overall (Pocock's rule).
FOUR_LOOKS = 2.361 / 1.960


def mean_interval(values, wider=1.0):
    """(mean, low, high) for the mean of independent values."""
    n = len(values)
    mean = sum(values) / n
    if n < 2:
        return mean, float("-inf"), float("inf")
    spread = sqrt(sum((v - mean) ** 2 for v in values) / (n - 1))
    half = wider * t_factor(n - 1) * spread / sqrt(n)
    return mean, mean - half, mean + half


def win_interval(scores, wider=1.0):
    """(win rate, low, high) from one score per pair of matches, each between 0 and 1.

    Adds two imaginary pairs, one won and one lost, before computing the interval. In
    simulations this was the only method tried that held at least 95% of the time in every
    case, including win rates near 100% (see tests/test_arena.py).
    """
    _, low, high = mean_interval([*scores, 0.0, 1.0], wider)
    return sum(scores) / len(scores), max(0.0, low), min(1.0, high)


def wilson(wins, n, z=1.96):
    """Interval for a proportion of independent events, such as failures per match."""
    if n == 0:
        return 0.0, 1.0
    p = wins / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (centre - half) / denom), min(1.0, (centre + half) / denom)
