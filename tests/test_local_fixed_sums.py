"""Sums in a fixed order (`local.fixed_sums`): the same bits on every machine, checked against plain
Python adding the terms one by one. Made-up numbers only."""

import pytest

np = pytest.importorskip("numpy")

from traceconomics.checks import FormatError  # noqa: E402
from traceconomics.local.fixed_sums import running_sum, subset_sums, weighted_sums  # noqa: E402

pytestmark = pytest.mark.unit


def one_by_one(x, w):
    """x.T @ w in plain Python: per cell, the non-zero terms added first row to last."""
    out = [[0.0] * w.shape[1] for _ in range(x.shape[1])]
    for j in range(x.shape[1]):
        for r in range(w.shape[1]):
            total = None
            for h in range(x.shape[0]):
                if x[h, j] != 0 and w[h].any():
                    term = float(x[h, j]) * float(w[h, r])
                    total = term if total is None else total + term
            out[j][r] = 0.0 if total is None else total
    return np.array(out)


def test_weighted_sums_equal_plain_python_bit_for_bit():
    """PY-FSUM-001: weighted sums equal plain Python adding the terms one by one, to the last bit

    Given 300 rows of made-up spending (most cells zero) and weights for 1, 2, 3 and 7 replicates
    And some rows whose weights are all zero, and some cells whose weight alone is zero
    When the weighted sums are taken
    Then every cell is bit for bit what plain Python gives adding the non-zero terms first row to last
    And it agrees with a matrix product to rounding, and differs from it in some last bit on these numbers
    """
    rng = np.random.default_rng(11)
    x = rng.gamma(1.0, 250.0, (300, 12)) * (rng.random((300, 12)) < 0.3)
    for replicates in (1, 2, 3, 7):
        w = rng.uniform(10, 900, (300, replicates))
        w[rng.random(300) < 0.2] = 0.0
        w[rng.random((300, replicates)) < 0.1] = 0.0
        got = weighted_sums(x, w)
        assert np.array_equal(got, one_by_one(x, w))
        assert np.allclose(got, x.T @ w, rtol=1e-13, atol=0)
    big = rng.uniform(1, 2, (5000, 40)), rng.uniform(1, 2, (5000, 30))
    assert not np.array_equal(weighted_sums(*big), big[0].T @ big[1])


def test_a_running_sum_adds_first_to_last():
    """PY-FSUM-002: A running sum adds its rows first to last, and gives zeros for none

    Given the terms 1, 1e16 and -1e16, in that order (1 is lost when added to 1e16)
    When their running sum is taken
    Then it is 0, not the 1 another order of additions gives
    And the sum of no rows is zeros of the right shape
    """
    assert running_sum(np.array([1.0, 1e16, -1e16])) == 0.0
    assert running_sum(np.array([[1.0, 1.0], [1e16, 1e16], [-1e16, -1e16]])).tolist() == [0.0, 0.0]
    assert running_sum(np.zeros((0, 3))).tolist() == [0.0, 0.0, 0.0]


def test_subset_sums_add_each_subset_in_row_order():
    """PY-FSUM-003: Subset sums add each subset's rows in row order, and an empty subset gives zeros

    Given four rows of sums over two replicates, and subsets {0, 1}, {1, 2, 3}, {3} and none
    When the subset sums are taken
    Then each is the running sum of its rows, in row order, and the empty one is zeros
    """
    sums = np.array([[0.1, 1e16], [0.2, 1.0], [0.3, -1e16], [0.4, 0.5]])
    subsets = np.array([[1, 1, 0, 0], [0, 1, 1, 1], [0, 0, 0, 1], [0, 0, 0, 0]])
    got = subset_sums(sums, subsets)
    assert got[0].tolist() == [0.1 + 0.2, 1e16 + 1.0]
    assert got[1].tolist() == [(0.2 + 0.3) + 0.4, (1.0 + -1e16) + 0.5]
    assert got[2].tolist() == [0.4, 0.5] and got[3].tolist() == [0.0, 0.0]


@pytest.mark.parametrize("bad", [np.nan, np.inf])
def test_a_value_that_is_not_a_finite_number_is_refused(bad):
    """PY-FSUM-004: A value that isn't a finite number is refused, not summed

    Given made-up spending with one NaN or infinite cell (where skipping a zero term would no longer be exact)
    When the weighted sums are taken
    Then a FormatError names the input
    """
    x = np.ones((3, 2))
    x[1, 1] = bad
    with pytest.raises(FormatError, match="weighted_sums x"):
        weighted_sums(x, np.ones((3, 1)))
