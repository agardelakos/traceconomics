"""The page finder's results as the wiki shows them (tests/pagefinder/tables.py, showcase): the ML
Test Score's arithmetic and refusals on made-up scores, and the finders' table on the saved runs."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import score, tables  # a package beside this file

pytestmark = pytest.mark.unit


def made_scores(path: Path, points: dict[str, list[float]], why: str = "because") -> Path:
    """A score file with one section per entry, its tests worth the points given."""
    lines = []
    for name, values in points.items():
        tests = ", ".join(f'{{ name = "t{i}", points = {v}, why = "{why}" }}' for i, v in enumerate(values))
        lines.append(f'[[section]]\nname = "{name}"\ntests = [{tests}]\n')
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


def test_the_ml_test_score_is_the_lowest_section(tmp_path):
    """PY-PF-051: The ML Test Score is the lowest section's sum, not the average or the total

    Given a section worth 7 points and one worth 1.5
    When the score is computed
    Then each section has its own sum
    And the score is 1.5
    """
    path = made_scores(tmp_path / "s.toml", {"A": [1] * 7, "B": [1, 0.5, 0, 0, 0, 0, 0]})
    assert [s["sum"] for s in tables.ml_sections(path)] == [7, 1.5]
    assert tables.ml_score(path) == "1.5"


@pytest.mark.parametrize(
    ("values", "why", "problem"),
    [([1] * 6, "because", "6 tests"), ([2] + [0] * 6, "because", "0, 0.5 or 1"), ([0] * 7, " ", "with its reason")],
)
def test_a_wrong_ml_score_file_is_refused(tmp_path, values, why, problem):
    """PY-PF-052: A missing test, points the rubric doesn't have, or a score without a reason is refused

    Given a section with a test missing, one worth 2 points, or tests without a reason
    When the scores are read
    Then they are refused and the message says what is wrong
    """
    with pytest.raises(ValueError, match=problem):
        tables.ml_sections(made_scores(tmp_path / "s.toml", {"A": values}, why))


def test_a_table_is_padded_as_prettier_pads_it():
    """PY-PF-053: A generated table is padded to its widest cell, numbers to the right

    Given a header and rows of different lengths
    When the table is written
    Then every line has the same width, and the right-aligned column is marked and padded on the left
    """
    assert tables.table(["Name", "n"], "lr", [["a", "10"], ["longer", "7"]]).splitlines() == [
        "| Name   |   n |",
        "| ------ | --: |",
        "| a      |  10 |",
        "| longer |   7 |",
    ]


@pytest.mark.repository
def test_every_listed_finder_answered_the_same_test_questions():
    """PY-PF-054: The finders' table compares like with like: every run is on today's test split

    Given the saved runs the wiki's table lists
    When their questions and expected answers are read
    Then every run is on the test split, with the same questions and the same expected answers as the baseline
    And the table has one row per run, with that run's own count of right answers
    """
    expected = {r["id"]: r["expected"] for r in tables.load(tables.BASELINE)["cases"]}
    rows = tables.finders().splitlines()[2:]
    assert len(rows) == len(tables.FINDERS)
    for (label, name), row in zip(tables.FINDERS, rows, strict=True):
        run = json.loads((tables.RESULTS / name).read_text(encoding="utf-8"))
        assert run["split"] == "test", name
        assert {r["id"]: r["expected"] for r in run["cases"]} == expected, name
        o = score.score(run)["overall"]
        assert label in row and f"{o['right']}/{o['n']}" in row
