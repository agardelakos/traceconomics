"""Sums that feed the survey tables add in a stated order, not in the order pandas picks.

pandas chooses its own order of additions for `Series.sum`, `DataFrame.sum(axis=1)` and
`groupby(...).sum()`, and has changed it between releases (3.0 to 3.1 moved the last bit of row sums
over a survey's spending columns, which moved the error bands). Each test here gives a call site
made-up numbers whose sum depends on the order of additions, and checks the result bit for bit
against plain Python adding in the order the code states. A library upgrade that moved one of these
sums fails here, on its own pull request. Made-up numbers only.
"""

from types import SimpleNamespace

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")

from traceconomics.local import silc, v2  # noqa: E402
from traceconomics.local.groups import total_spending  # noqa: E402
from traceconomics.local.mapping import with_parents  # noqa: E402
from traceconomics.sources.elstat.hbs_tables import ALL, Table103  # noqa: E402

pytestmark = pytest.mark.unit


def left_to_right(values):
    """Plain Python floats added one at a time, first to last."""
    out = 0.0
    for v in values:
        out += float(v)
    return out


def euros(rng, shape):
    """Made-up amounts from cents to tens of thousands: their sums depend on the order of additions."""
    return np.round(rng.uniform(0, 1, shape) * 10.0 ** rng.integers(0, 5, shape), 2) + rng.uniform(0, 1e-3, shape)


def as_read(x, codes):
    """Spending columns as the survey reader leaves them: every third in whole euros (`int64`, as
    `pd.to_numeric` reads a column of whole numbers), the rest `float64`. A frame of two dtypes is
    two blocks, and pandas 3.1 no longer adds a row across them left to right."""
    return pd.DataFrame(
        {c: (np.round(x[:, i]).astype("int64") if i % 3 == 0 else x[:, i]) for i, c in enumerate(codes)}
    )


def test_total_spending_adds_a_households_codes_in_sorted_order():
    """PY-SUMORDER-001: A household's total spending adds its finest codes left to right, in sorted code order

    Given 400 made-up households spending on 30 finest codes, some in whole euros, the columns in shuffled order, and two parent codes
    When each household's total spending is taken
    Then it is bit for bit plain Python adding the finest codes in sorted code order (parents left out)
    """
    rng = np.random.default_rng(21)
    codes = [f"01{i:03d}" for i in range(30)]
    leaf = as_read(euros(rng, (400, 30)), codes)
    spending = leaf[list(rng.permutation(codes))].assign(**{"01": 1e9, "00": 2e9})
    got = total_spending(SimpleNamespace(spending=spending))
    assert got.tolist() == [left_to_right(row) for row in leaf[sorted(codes)].to_numpy(float)]
    assert got.index.equals(spending.index)


def test_a_parent_code_adds_its_subclasses_in_sorted_order():
    """PY-SUMORDER-002: A parent code's spending adds its subclasses left to right, in sorted code order

    Given 400 made-up households spending on 27 subclasses of group 011 (three classes of nine), some in whole euros, in shuffled order
    When the parent codes are added to the subclasses
    Then group 011 and division 01 are each bit for bit plain Python adding the 27 subclasses in sorted order
    And class 0112 adds its own nine the same way
    """
    rng = np.random.default_rng(22)
    codes = [f"011{c}{s}" for c in (1, 2, 3) for s in range(1, 10)]
    leaf = as_read(euros(rng, (400, 27)), codes)
    out = with_parents(leaf[list(rng.permutation(codes))])
    expected = [left_to_right(row) for row in leaf[sorted(codes)].to_numpy(float)]
    assert out["011"].tolist() == expected and out["01"].tolist() == expected
    assert out["0112"].tolist() == [left_to_right(row) for row in leaf[codes[9:18]].to_numpy(float)]


def _survey(rng, n=2000):
    return SimpleNamespace(
        year=2015,
        households=pd.DataFrame({"weight": rng.uniform(50, 3000, n)}),
        purchases=pd.DataFrame({"0111": euros(rng, n), "0112": euros(rng, n), "12510": euros(rng, n)}),
    )


def test_the_spending_check_adds_households_first_to_last():
    """PY-SUMORDER-003: The spending check adds weights and weighted spending household by household, first to last

    Given 2,000 made-up households with weights of 50 to 3,000 and spending on three items
    When the survey is compared with a table 1.03, and the share of purchases it lacks is taken
    Then the weighted household count is bit for bit plain Python adding the weights first to last
    And the gap for a listed missing item is the published figure minus plain Python's weighted mean a month
    """
    s = _survey(np.random.default_rng(23))
    w = s.households.weight.to_numpy()
    table = Table103(
        year=2015,
        groups=[ALL],
        households={ALL: 2000.0},
        purchases={"00": {ALL: 500.0}, "0111": {ALL: 20.0}, "12510": {ALL: 9.0}},
    )
    r = v2.compare(s, table, missing={})
    assert r.households_puf == left_to_right(w)
    ours = left_to_right(s.purchases["12510"].to_numpy() * w) / left_to_right(w) / 12
    _, gaps = v2.uncovered(s, table, {"12510": [2015]})
    assert gaps == {"12510": 9.0 - ours}


def test_eu_silc_people_add_up_per_household_in_file_order():
    """PY-SUMORDER-004: EU-SILC's people are added per household in the file's row order

    Given a made-up EU-SILC file: an owner household of 1,200 people and a renting household of 800 (sizes that make the order of additions matter), their rows interleaved, with personal weights of 50 to 3,000
    When the tenure table is made
    Then the owners' people weighted is bit for bit plain Python adding that household's people in file order
    """
    rng = np.random.default_rng(24)
    who = rng.permutation(["1"] * 1200 + ["2"] * 800).tolist()
    weight = rng.uniform(50, 3000, 2000)
    sheets = {
        "D_FILE": pd.DataFrame({"DB030": ["1", "2"], "DB090": ["100", "50"]}),
        "H_FILE": pd.DataFrame({"HB030": ["1", "2"], "HH021": ["1", "3"], "HH060": ["", "400"]}),
        "R_FILE": pd.DataFrame({"RB040": who, "RB050": [repr(float(x)) for x in weight]}),
    }
    t = silc.table(sheets, 2024, "v").set_index("tenure")
    assert t.loc["owner", "people_weighted"] == left_to_right(x for h, x in zip(who, weight, strict=True) if h == "1")
