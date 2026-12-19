"""The page finder's comparison of two machines' runs (tests/pagefinder/same.py, showcase): the same
answers on other dates pass; a moved answer, a difference outside the answers, or a missing run
fails. On made-up runs."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import run, same  # a package beside this file

pytestmark = pytest.mark.unit

E = "gr/inflation-by-group/explore/"


def made_run(date: str, answers: list[dict]) -> dict:
    expected = {"status": "found", "page": E}
    return {
        "format": run.FORMAT,
        "date": date,
        "finder": {"name": "qwen", "version": "m-cpu"},
        "split": "dev",
        "data_set": "made-up",
        "seed": "s",
        "cases": [
            {"id": f"PF-{i:04d}", "slice": "s", "expected": expected, "answer": a, "right": run.fields(expected, a)}
            for i, a in enumerate(answers)
        ],
    }


ANSWERS = [{"status": "found", "page": E}, {"status": "not_available", "reason": "topic"}]


def save(folder: Path, name: str, result: dict) -> None:
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(run.dumps(result), encoding="utf-8", newline="\n")


def test_the_same_answers_on_other_dates_are_the_same(tmp_path, capsys):
    """PY-PF-047: Two folders whose runs differ only in the run date are the same, and the command exits 0

    Given an x86 folder with a run dated 2026-12-12 and an Arm folder with the same run dated 2026-12-13, plus a test log in one of them
    When the folders are compared, and same.py is run on them
    Then no difference is found, the log is left out, and the command exits 0 saying they are the same
    """
    x86, arm = tmp_path / "x86", tmp_path / "arm"
    save(x86, "2026-12-12-qwen-dev.json", made_run("2026-12-12", ANSWERS))
    save(arm, "2026-12-13-qwen-dev.json", made_run("2026-12-13", ANSWERS))
    (x86 / "test-log.jsonl").write_text("{}\n", encoding="utf-8")
    assert same.compare(x86, arm) == []
    assert same.main([str(x86), str(arm)]) == 0
    assert "the same, answer for answer" in capsys.readouterr().out


def test_a_moved_answer_fails_the_comparison(tmp_path, capsys):
    """PY-PF-048: One answer that differs between the machines fails the comparison and is named, even with the same score

    Given two folders with the same run, except that one wrong answer gives another refusal reason on Arm (so both score alike)
    When the folders are compared, and same.py is run on them
    Then the difference names the run and that question, and the command exits 1
    """
    x86, arm = tmp_path / "x86", tmp_path / "arm"
    save(x86, "2026-12-12-qwen-dev.json", made_run("2026-12-12", ANSWERS))
    save(
        arm,
        "2026-12-12-qwen-dev.json",
        made_run("2026-12-12", [ANSWERS[0], {"status": "not_available", "reason": "country"}]),
    )
    assert same.compare(x86, arm) == ["qwen-dev.json: differs; answers differ for PF-0001"]
    assert same.main([str(x86), str(arm)]) == 1
    assert "FAILED: qwen-dev.json" in capsys.readouterr().out


def test_a_missing_run_or_a_difference_outside_the_answers_fails(tmp_path):
    """PY-PF-049: A run only one machine wrote, a difference outside the answers, or two empty folders fail the comparison

    Given folders where Arm lacks the cascade's run, the qwen runs differ only in the finder's version, and a pair of empty folders
    When each pair of folders is compared
    Then the missing run, the differing run (said to differ outside the answers) and the empty folders are each reported
    """
    x86, arm = tmp_path / "x86", tmp_path / "arm"
    save(x86, "2026-12-12-qwen-dev.json", made_run("2026-12-12", ANSWERS))
    save(x86, "cascade-dev.json", made_run("2026-12-12", ANSWERS))
    other = copy.deepcopy(made_run("2026-12-12", ANSWERS))
    other["finder"]["version"] = "m-cpu-2"
    save(arm, "2026-12-12-qwen-dev.json", other)
    assert same.compare(x86, arm) == [
        "only in x86: cascade-dev.json",
        "qwen-dev.json: differs (not in the answers)",
    ]
    (tmp_path / "e1").mkdir()
    (tmp_path / "e2").mkdir()
    assert same.compare(tmp_path / "e1", tmp_path / "e2") == ["no runs in either folder"]
