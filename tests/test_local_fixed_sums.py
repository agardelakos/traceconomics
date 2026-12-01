"""Sums in a fixed order (`local.fixed_sums`): the same bits on every machine, checked against plain
Python adding the terms one by one. Made-up numbers only."""

import pytest

np = pytest.importorskip("numpy")

from traceconomics.checks import FormatError  # noqa: E402
from traceconomics.local.fixed_sums import (  # noqa: E402
    group_totals,
    row_totals,
    running_sum,
    subset_sums,
    total,
    weighted_sums,
)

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


def left_to_right(values):
    """Plain Python floats added one at a time, first to last: the order the module promises."""
    out = 0.0
    for v in values:
        out += float(v)
    return out


def awkward(rng, shape):
    """Made-up numbers whose sum depends on the order of additions: wide magnitudes, both signs."""
    return rng.uniform(-1, 1, shape) * 10.0 ** rng.integers(0, 6, shape)


def test_a_total_adds_a_column_first_to_last():
    """PY-FSUM-005: A total adds a column first to last, bit for bit, and is 0.0 for none

    Given 1,000 made-up numbers of wide magnitudes and both signs, as an array and as a pandas Series
    When their total is taken
    Then it is bit for bit what plain Python gives adding them first to last
    And it differs from numpy's pairwise sum on these numbers (so the order is really tested)
    And the terms 1, 1e16 and -1e16 give 0, and no terms give 0.0
    """
    pd = pytest.importorskip("pandas")
    v = awkward(np.random.default_rng(5), 1000)
    assert total(v, "v") == left_to_right(v) == total(pd.Series(v, index=v.argsort()), "v")
    assert total(v, "v") != float(np.add.reduce(v))
    assert total([1.0, 1e16, -1e16], "v") == 0.0 and total([], "v") == 0.0


def test_row_totals_add_each_row_left_to_right():
    """PY-FSUM-006: Row totals add each row's columns left to right, bit for bit

    Given 200 rows of 30 made-up columns of wide magnitudes and both signs, then one column, then none
    When each row's total is taken
    Then every row is bit for bit what plain Python gives adding its columns left to right
    And the columns reversed give other bits in some row (so the order is really tested)
    And a single column gives the column itself, and no columns give zeros
    """
    x = awkward(np.random.default_rng(6), (200, 30))
    got = row_totals(x, "x")
    assert got.tolist() == [left_to_right(row) for row in x]
    assert not np.array_equal(got, row_totals(x[:, ::-1], "x"))
    assert row_totals(x[:, :1], "x").tolist() == x[:, 0].tolist()
    assert row_totals(np.zeros((3, 0)), "x").tolist() == [0.0, 0.0, 0.0]
    assert row_totals(x[:1], "x").tolist() == [left_to_right(x[0])]


def test_group_totals_add_each_keys_values_in_row_order():
    """PY-FSUM-007: Group totals add each key's values in row order, keys in order of first appearance

    Given 600 made-up values of wide magnitudes and both signs, under three keys interleaved at random
    When the totals per key are taken
    Then each key's total is bit for bit plain Python adding its values in row order
    And the keys come in the order they first appear
    And as many keys as values are required
    """
    rng = np.random.default_rng(7)
    v = awkward(rng, 600)
    keys = rng.choice(["b", "a", "c"], 600).tolist()
    got = group_totals(keys, v, "v")
    assert list(got) == list(dict.fromkeys(keys))
    for k in got:
        assert got[k] == left_to_right(x for kk, x in zip(keys, v, strict=True) if kk == k)
    with pytest.raises(FormatError, match="2 keys for 3 values"):
        group_totals(["a", "b"], [1.0, 2.0, 3.0], "v")


@pytest.mark.parametrize("bad", [np.nan, np.inf])
def test_totals_refuse_a_value_that_is_not_a_finite_number(bad):
    """PY-FSUM-008: Totals, row totals and group totals refuse a value that isn't a finite number

    Given made-up values with one NaN or infinite value
    When a total, the row totals or the group totals are taken
    Then each raises a FormatError naming the input, rather than skipping the value as pandas' sum would
    """
    v = np.array([1.0, bad, 2.0])
    with pytest.raises(FormatError, match="the v"):
        total(v, "the v")
    with pytest.raises(FormatError, match="the x"):
        row_totals(v.reshape(1, 3), "the x")
    with pytest.raises(FormatError, match="the g"):
        group_totals(["a", "a", "b"], v, "the g")
