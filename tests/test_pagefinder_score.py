"""The page finder's runner and scorer (tests/pagefinder/run.py, score.py, showcase): which fields of
an answer are right, Wilson intervals checked by hand, pair consistency, the status table, and a
run that is the same bytes twice. On hand-made cases and a stand-in finder, never the real set."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import cases, run, score  # a package beside this file

pytestmark = pytest.mark.unit

E = "gr/inflation-by-group/explore/"


def test_fields_name_what_is_wrong():
    """PY-PF-022: An answer is checked field by field: an exact match, a wrong page, a wrong setting, a wrong refusal

    Given an expected answer and given answers that match exactly (groups in another order), name another page, another setting, or refuse for another reason
    When their fields are compared
    Then the exact one is right in every field and each other is wrong in the field that differs
    """
    exp = {"status": "found", "page": E, "params": {"groups": ["Q1", "Q5"]}}
    assert all(run.fields(exp, {"status": "found", "page": E, "params": {"groups": ["Q5", "Q1"]}}).values())
    f = run.fields(exp, {"status": "found", "page": "gr/"})
    assert (f["status"], f["page"], f["params"], f["all"]) == (True, False, False, False)
    f = run.fields(exp, {"status": "found", "page": E, "params": {"groups": ["Q1", "Q5"], "m": "index"}})
    assert (f["page"], f["params"], f["all"]) == (True, False, False)
    f = run.fields({"status": "not_available", "reason": "topic"}, {"status": "not_available", "reason": "country"})
    assert (f["status"], f["reason"], f["all"]) == (True, False, False)


def test_wilson_interval_matches_a_hand_calculation():
    """PY-PF-023: The Wilson interval equals a hand calculation and never leaves 0–100%

    Given 8 right of 10, 0 of 10, 10 of 10, and no cases
    When their 95% intervals are computed
    Then 8/10 gives 49.0%–94.3% (worked by hand from the formula), the others stay within 0–1, and no cases give 0–1
    """
    lo, hi = score.wilson(8, 10)
    assert (round(lo, 4), round(hi, 4)) == (0.4902, 0.9433)
    lo, hi = score.wilson(0, 10)
    assert lo == 0.0 and round(hi, 4) == 0.2775
    lo, hi = score.wilson(10, 10)
    assert hi == 1.0 and round(lo, 4) == 0.7225
    assert score.wilson(0, 0) == (0.0, 1.0)


def row(id_, *, right=True, type_="mft", partner=None, answer=None, expected=None, slice_="s", lang="en"):
    expected = expected or {"status": "found", "page": E}
    answer = answer or (expected if right else {"status": "not_available", "reason": "topic"})
    return {
        "id": id_,
        "slice": slice_,
        "lang": lang,
        "form": [],
        "type": type_,
        "partner": partner,
        "by": "claude",
        "expected": expected,
        "answer": answer,
        "problems": [],
        "right": run.fields(expected, answer),
    }


def test_score_counts_pairs_slices_and_statuses():
    """PY-PF-024: The score splits accuracy by slice and language, counts consistent pairs apart from right ones, and tabulates statuses

    Given hand-made results: an invariance pair answered alike but both wrong, one answered differently, a directional pair answered alike, and right and wrong single cases in two slices
    When they are scored
    Then the consistent-but-wrong pair counts as consistent, the directional pair as not differing, each slice and language has its own rate, and the status table and first wrong field add up
    """
    bad = {"status": "found", "page": "gr/"}
    rows = [
        row("PF-0001", right=False, type_="inv", partner="PF-0002", answer=bad),
        row("PF-0002", right=False, type_="inv", partner="PF-0001", answer=bad),
        row("PF-0003", type_="inv", partner="PF-0004"),
        row("PF-0004", right=False, type_="inv", partner="PF-0003"),
        row("PF-0005", type_="dir", partner="PF-0006"),
        row(
            "PF-0006",
            type_="dir",
            partner="PF-0005",
            expected={"status": "found", "page": E, "params": {"groups": ["Q1"]}},
            answer={"status": "found", "page": E},
        ),
        row("PF-0007", slice_="t", lang="el"),
        row("PF-0008", right=False, slice_="t", lang="el", expected={"status": "not_available", "reason": "country"}),
    ]
    s = score.score(
        {"cases": rows, "finder": {"name": "x", "version": "1"}, "split": "dev", "date": "d", "data_set": "x"}
    )
    assert (s["overall"]["right"], s["overall"]["n"]) == (3, 8)
    assert s["pairs"]["inv_consistent"]["right"] == 1 and s["pairs"]["inv_consistent"]["n"] == 2
    assert s["pairs"]["dir_differ"] == score.rate(0, 1)
    assert s["slice"]["t"]["n"] == 2 and s["lang"]["el"]["right"] == 1
    assert s["status_table"] == {
        "found": {"found": 6, "not_available": 1},
        "closest": {},
        "not_available": {"not_available": 1},
    }
    assert s["wrong_field"] == {"page": 2, "params": 1, "reason": 1, "status": 1}
    assert "3/8 right" in score.report(s)


def test_a_run_is_the_same_bytes_twice():
    """PY-PF-025: Running a finder over one split twice gives the same bytes, with only that split's cases, in ID order

    Given made-up cases on both splits and a stand-in finder
    When the dev split is run twice
    Then both results are identical, hold only dev cases in ID order, and record the finder, the data set and the seed
    """
    made = [
        cases.Case(
            id=f"PF-{i:04d}",
            q=f"question {i}",
            lang="en",
            type="mft",
            by="claude",
            expect={"status": "found", "page": E},
            slice="s",
            file="s.toml",
        )
        for i in range(30, 0, -1)
    ]

    def finder(q: str) -> dict:
        """A stand-in finder: right only for questions ending in 3."""
        return {"status": "found", "page": E} if q.endswith("3") else {"status": "not_available", "reason": "topic"}

    a = run.dumps(run.run(finder, {"name": "stub", "version": "1"}, made, "dev", "2026-12-01", "made-up"))
    b = run.dumps(run.run(finder, {"name": "stub", "version": "1"}, made, "dev", "2026-12-01", "made-up"))
    assert a == b
    result = run.run(finder, {"name": "stub", "version": "1"}, made, "dev", "2026-12-01", "made-up")
    ids = [r["id"] for r in result["cases"]]
    assert ids == sorted(ids) and all(cases.split_of(i) == "dev" for i in ids) and ids
    assert result["seed"] == cases.SEED and result["finder"]["name"] == "stub"


def test_the_sealed_split_needs_a_reason(capsys):
    """PY-PF-026: A run on the test split is refused unless it names the review gate it is for

    Given the runner asked for the test split with no --why
    When it starts
    Then it stops before running any finder, saying the split is sealed
    """
    with pytest.raises(SystemExit):
        run.main(["--split", "test"])
    assert "sealed" in capsys.readouterr().err


def test_mcnemar_matches_a_hand_calculation():
    """PY-PF-038: McNemar's exact test counts the questions only one finder gets right and gives the binomial p-value

    Given two made-up runs on the same ten-plus questions: one right where the other is wrong on 9 questions, the reverse on 1, both right elsewhere
    When they are compared
    Then the counts are 9 and 1 and p = 2 × (1 + 10) / 1024 = 0.0215 (worked by hand); identical runs give p = 1; different questions are refused
    """
    a = {"cases": [row(f"PF-{i:04d}", right=i > 1) for i in range(1, 15)]}
    b = {"cases": [row(f"PF-{i:04d}", right=i <= 1 or i > 10) for i in range(1, 15)]}
    m = score.mcnemar(a, b)
    assert (len(m["only_a"]), len(m["only_b"])) == (9, 1)
    assert round(m["p"], 4) == 0.0215
    assert score.mcnemar(a, a)["p"] == 1.0
    with pytest.raises(ValueError):
        score.mcnemar(a, {"cases": a["cases"][:-1]})


def test_cascade_keeps_the_first_finders_refusals_only():
    """PY-PF-039: The cascade takes the first finder's answer when it refuses and the second's otherwise, rescored

    Given two made-up runs: the first refuses a question the second gives a page for (rightly refused), and answers another the second answers differently
    When they are combined
    Then the refusal is kept, the second's answer is taken for the other, each rescored, and the cascade is named after both
    """
    from pagefinder import cascade

    na = {"status": "not_available", "reason": "topic"}
    first = {
        "split": "dev",
        "finder": {"name": "rules", "version": "1"},
        "cases": [row("PF-0001", expected=na), row("PF-0002", answer={"status": "found", "page": "gr/"})],
    }
    second = {
        "split": "dev",
        "finder": {"name": "m", "version": "2"},
        "cases": [row("PF-0001", answer={"status": "found", "page": E}, expected=na), row("PF-0002")],
    }
    c = cascade.combine(first, second)
    assert [r["answer"] for r in c["cases"]] == [na, {"status": "found", "page": E}]
    assert all(r["right"]["all"] for r in c["cases"])
    assert c["finder"] == {"name": "cascade(rules>m)", "version": "1+2"}
