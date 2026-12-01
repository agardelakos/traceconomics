"""Sums that add their terms in a fixed order, so every machine and every library release gets the same bits.

A matrix product (`@`, `dot`, `einsum`) is handed to the BLAS library numpy was built with, which
picks its kernel for the processor it finds (and splits the work by thread count): an x86 desktop
and an Arm server then add the same terms in different orders, and with fused multiply-adds, so a
sum can differ in its last bit. That is enough to change a value written to ten significant digits
when it sits on a rounding edge, and the project's rule is that the same archive gives the same
files on any machine.

Here every sum is a running sum in a stated order: the rows are added one by one, first to last.
Multiplications are elementwise, one rounding each. Neither depends on the processor, the BLAS
build or the thread count. How the running sum is computed:

- several columns: `numpy.add.reduce` over the first axis of a C-ordered array, which adds whole
  rows into the result one after another (elementwise, so each column on its own is a running sum);
- one column: `numpy.add.accumulate`, defined as the running sum; `add.reduce` would switch to a
  pairwise sum there.

A pandas reduction (`Series.sum`, `DataFrame.sum(axis=1)`, `groupby(...).sum()`) is no better:
pandas chooses its own order of additions and has changed it between releases (3.0 to 3.1 moved the
last bit of row sums over a survey's spending columns). So every sum of floats that feeds a survey
table goes through this module too: `total` (one column, rows first to last), `row_totals` (each
row, its columns left to right) and `group_totals` (each key, its rows in order).

`tests/test_local_fixed_sums.py` checks all of them against plain Python adding term by term.

A term that is exactly zero (a zero factor, both factors finite) is skipped: adding it changes no
bit of a running sum that has another term, so skipping it only saves time.
"""

from __future__ import annotations

import numpy as np

from traceconomics.checks import require


def _finite(a: np.ndarray, what: str) -> np.ndarray:
    a = np.ascontiguousarray(a, dtype=float)
    # A NaN or infinite factor would make "a zero term adds nothing" false, and skipping it wrong.
    require(bool(np.isfinite(a).all()), f"{what}: a value that isn't a finite number")
    return a


def running_sum(terms: np.ndarray) -> np.ndarray:
    """The sum over the first axis, adding the rows one by one in order; zeros for no rows."""
    terms = np.ascontiguousarray(terms, dtype=float)
    if len(terms) == 0:
        return np.zeros(terms.shape[1:])
    rows = terms.reshape(len(terms), -1)
    if rows.shape[1] == 1:
        return np.add.accumulate(terms, axis=0)[-1]
    return np.add.reduce(rows, axis=0).reshape(terms.shape[1:])


class Columns:
    """A rows x J matrix kept as each column's non-zero rows and values, to be summed many times.

    Built once for a survey's spending and reused for every group and every chunk of replicates.
    """

    def __init__(self, x: np.ndarray):
        x = _finite(x, "weighted_sums x")
        require(x.ndim == 2, f"weighted_sums: x has shape {x.shape}")
        self.shape = x.shape
        self.rows = [np.flatnonzero(x[:, j]) for j in range(x.shape[1])]
        self.values = [x[r, j] for j, r in enumerate(self.rows)]


def weighted_sums(x: np.ndarray | Columns, w: np.ndarray) -> np.ndarray:
    """columns of x by columns of w: out[j, r] = the sum over rows h of x[h, j] * w[h, r], rows in order.

    Equal to `x.T @ w` but for the order of additions: here rows first to last, on every machine.
    x is rows x J (or `Columns` of it), w is rows x R (e.g. households x leaves and households x
    replicate weights).
    """
    cols = x if isinstance(x, Columns) else Columns(x)
    w = _finite(w, "weighted_sums w")
    require(w.ndim == 2 and len(w) == cols.shape[0], f"weighted_sums: shapes {cols.shape} and {w.shape}")
    out = np.zeros((cols.shape[1], w.shape[1]))
    weighted = w.any(axis=1)
    for j, (rows, values) in enumerate(zip(cols.rows, cols.values, strict=True)):
        keep = weighted[rows]
        if keep.any():
            out[j] = running_sum(values[keep][:, None] * w[rows[keep]])
    return out


def subset_sums(sums: np.ndarray, subsets: np.ndarray) -> np.ndarray:
    """out[i] = the sum of the rows of `sums` where subsets[i] is true, rows in order.

    `subsets` is S x rows of booleans (or 0/1), e.g. which leaves sit under each code.
    """
    sums = _finite(sums, "subset_sums")
    subsets = np.asarray(subsets).astype(bool)
    require(subsets.ndim == 2 and subsets.shape[1] == len(sums), f"subset_sums: shapes {subsets.shape}, {sums.shape}")
    return np.array([running_sum(sums[s]) for s in subsets]).reshape((len(subsets), *sums.shape[1:]))


def total(values, what: str) -> float:
    """The sum of a column of finite numbers, added first to last; 0.0 for none.

    For a pandas Series or a numpy array alike: the values are taken in their row order.
    """
    v = _finite(np.asarray(values, dtype=float).reshape(-1), what)
    return float(running_sum(v)) if len(v) else 0.0


def row_totals(x, what: str) -> np.ndarray:
    """Each row's sum over its columns, added left to right in the columns' order; zeros for no columns.

    `x` is rows x columns (a DataFrame's values in its column order). The transpose is made C-ordered,
    so `running_sum` adds whole columns one after another: each row on its own is a running sum.
    """
    x = _finite(np.asarray(x, dtype=float), what)
    require(x.ndim == 2, f"{what}: row_totals needs rows x columns, got shape {x.shape}")
    if x.shape[1] == 0:
        return np.zeros(len(x))
    return running_sum(np.ascontiguousarray(x.T))


def group_totals(keys, values, what: str) -> dict:
    """{key: the sum of its values}, each key's values added in row order; keys in order of first appearance.

    Plain Python floats added one at a time, the definition of the order (as `groupby(...).sum()`
    would give, but without leaving the order to pandas).
    """
    v = _finite(np.asarray(values, dtype=float).reshape(-1), what)
    keys = list(keys)
    require(len(keys) == len(v), f"{what}: {len(keys)} keys for {len(v)} values")
    out: dict = {}
    for k, x in zip(keys, v.tolist(), strict=True):
        out[k] = out[k] + x if k in out else x
    return out
