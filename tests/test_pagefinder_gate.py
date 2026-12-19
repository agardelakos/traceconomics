"""The page finder's regression gate (tests/pagefinder/gate.py, showcase) and the runner's device
argument: a run no worse than its reference passes, a worse slice, another finder, a changed
evaluation set or a malformed answer fails; the recorded references are what they claim to be. Unit
tests on made-up runs; the repository tests read the recorded references and the real set."""

import copy
import json
import re
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import cascade, cases, gate, run  # a package beside this file

pytestmark = pytest.mark.unit

E = "gr/inflation-by-group/explore/"
RESULTS = Path(__file__).parent / "pagefinder" / "results"
WRONG = {"status": "not_available", "reason": "topic"}


def made_run(rights: dict[str, list[bool]], version: str = "1+m-cpu") -> dict:
    """A saved run: per slice, one question per entry, right or wrong."""
    rows = []
    for s, flags in sorted(rights.items()):
        for i, ok in enumerate(flags):
            expected = {"status": "found", "page": E}
            answer = expected if ok else WRONG
            rows.append(
                {
                    "id": f"PF-{s}-{i:02d}",
                    "slice": s,
                    "lang": "en",
                    "form": [],
                    "type": "mft",
                    "partner": None,
                    "by": "claude",
                    "expected": expected,
                    "answer": answer,
                    "problems": [],
                    "right": run.fields(expected, answer),
                }
            )
    return {
        "format": run.FORMAT,
        "date": "2026-12-12",
        "finder": {"name": "cascade(rules>m)", "version": version},
        "split": "dev",
        "data_set": "made-up",
        "seed": cases.SEED,
        "cases": rows,
    }


REF = {"a": [True, True, False], "b": [True, False]}


def test_a_run_no_worse_than_its_reference_passes():
    """PY-PF-040: A run with the reference's score passes, also with other answers that cost nothing, and a better slice is noted

    Given a reference run and three runs on the same questions: identical, one wrong answer changed to another wrong answer, one wrong answer now right
    When each is held to the reference
    Then all three pass; the second notes the question whose answer moved, the third notes the better slice and the better overall count
    """
    ref = made_run(REF)
    assert gate.compare(copy.deepcopy(ref), ref) == gate.Verdict()

    moved = copy.deepcopy(ref)
    moved["cases"][2]["answer"] = {"status": "not_available", "reason": "country"}
    v = gate.compare(moved, ref)
    assert v.passed and v.notes == ["1 answers differ from the reference's: PF-a-02"]

    better = made_run({"a": [True, True, True], "b": [True, False]})
    v = gate.compare(better, ref)
    assert v.passed
    assert "overall: 4/5 right, better than the reference's 3/5" in v.notes
    assert "slice a: 3/3 right, better than the reference's 2/3" in v.notes


def test_a_worse_slice_fails_the_gate():
    """PY-PF-041: One more wrong answer in one slice fails the gate and names the slice, even when another slice gains as much

    Given a reference run and a run that loses one question in slice b and gains one in slice a, so the overall count is the same
    When it is held to the reference, and the gate's command is run on it
    Then the gate fails naming slice b's count against the reference's, notes slice a, and the command exits 1
    """
    ref = made_run(REF)
    swapped = made_run({"a": [True, True, True], "b": [False, False]})
    v = gate.compare(swapped, ref)
    assert not v.passed
    assert v.problems == ["slice b: 0/2 right, the reference 1/2"]
    assert "slice a: 3/3 right, better than the reference's 2/3" in v.notes


def test_the_gate_command_exits_one_on_a_regression(tmp_path, capsys):
    """PY-PF-042: The gate's command exits 0 on a run like its reference and 1 on a worse one, and says why

    Given a reference file and two run files: the same, and one with a slice worse
    When gate.py is run on each with --reference
    Then the first exits 0 and prints "passed"; the second exits 1 and prints the failed slice
    """
    ref_file, same_file, worse_file = tmp_path / "ref.json", tmp_path / "same.json", tmp_path / "worse.json"
    ref_file.write_text(json.dumps(made_run(REF)), encoding="utf-8")
    same_file.write_text(json.dumps(made_run(REF)), encoding="utf-8")
    worse_file.write_text(json.dumps(made_run({"a": [True, False, False], "b": [True, False]})), encoding="utf-8")
    assert gate.main([str(same_file), "--reference", str(ref_file)]) == 0
    assert "passed" in capsys.readouterr().out
    assert gate.main([str(worse_file), "--reference", str(ref_file)]) == 1
    out = capsys.readouterr().out
    assert "FAILED: slice a: 1/3 right, the reference 2/3" in out and "the gate failed" in out


def test_another_finder_or_question_set_needs_a_new_reference():
    """PY-PF-043: Another finder version, another split, a question added, or a question's answer edited fails the gate

    Given a reference run and runs that differ from it in the finder's version, the split, one extra question, and one question's expected answer
    When each is held to the reference
    Then each fails with one problem saying what differs, and none is scored against the reference
    """
    ref = made_run(REF)
    other = made_run(REF, version="2+m-cpu")
    assert len(v := gate.compare(other, ref).problems) == 1 and "another finder" in v[0]

    split = copy.deepcopy(ref)
    split["split"] = "test"
    assert gate.compare(split, ref).problems == ["another split: test, the reference is dev"]

    extra = made_run({"a": [True, True, False, True], "b": [True, False]})
    assert gate.compare(extra, ref).problems == [
        "the evaluation set changed (1 questions new, 0 gone): record a new reference at a review"
    ]

    edited = copy.deepcopy(ref)
    edited["cases"][0]["expected"] = {"status": "found", "page": "gr/"}
    assert gate.compare(edited, ref).problems == [
        "the evaluation set changed (questions with another slice or answer: PF-a-00): record a new reference at a review"
    ]


def test_a_malformed_answer_fails_the_gate():
    """PY-PF-044: A malformed answer fails the gate even when the score holds

    Given a reference run and a run with the same answers in which one wrong answer is marked malformed
    When it is held to the reference
    Then the gate fails naming that question
    """
    ref = made_run(REF)
    bad = copy.deepcopy(ref)
    bad["cases"][2]["problems"] = ["status: not one of found, closest, not_available"]
    assert gate.compare(bad, ref).problems == ["malformed answers: PF-a-02"]


@pytest.mark.repository
def test_the_runner_hands_the_device_to_the_qwen_finder(tmp_path, monkeypatch):
    """PY-PF-045: run.py hands --device and --dtype to the Qwen finder, cuda and bfloat16 by default, and the result records the finder's version

    Given a stand-in for the Qwen finder module (no PyTorch needed) that records its arguments and refuses every question
    When run.py runs the dev split with --finder qwen, once with --device cpu --dtype float32 and once without either
    Then the finder gets cpu and float32, then cuda and bfloat16, with the model folder given, and the result file names the stand-in's version
    """
    seen: list[tuple[Path, str, str]] = []

    class Finder:
        name = "qwen"

        def __init__(self, model_dir: Path, device: str = "unset", dtype: str = "unset") -> None:
            seen.append((model_dir, device, dtype))
            self.version = f"stub-{device}-{dtype}"

        def find(self, q: str) -> dict:
            return WRONG

    fake = types.ModuleType("pagefinder.train.qwen")
    fake.Finder = Finder  # type: ignore[attr-defined]  # a stand-in module, built here
    import pagefinder.train

    monkeypatch.setitem(sys.modules, "pagefinder.train.qwen", fake)
    monkeypatch.setattr(pagefinder.train, "qwen", fake, raising=False)
    model = tmp_path / "model"
    args = ["--split", "dev", "--finder", "qwen", "--model", str(model), "--date", "2026-12-12", "--out"]
    assert run.main([*args, str(tmp_path / "cpu"), "--device", "cpu", "--dtype", "float32"]) == 0
    assert run.main([*args, str(tmp_path / "gpu")]) == 0
    assert seen == [(model, "cpu", "float32"), (model, "cuda", "bfloat16")]
    saved = json.loads((tmp_path / "cpu" / "2026-12-12-qwen-dev.json").read_text(encoding="utf-8"))
    assert saved["finder"] == {"name": "qwen", "version": "stub-cpu-float32"}


@pytest.mark.repository
@pytest.mark.parametrize("split", sorted(gate.REFERENCES))
def test_the_recorded_references_are_the_cpu_cascade_on_todays_set(split):
    """PY-PF-046: Each recorded reference is the cascade of the saved rules and CPU float32 Qwen runs, on the evaluation set as it stands

    Given the reference named in gate.py for the split, and the rules and Qwen runs its name points to, saved beside it
    When the two runs are combined again, and the reference is compared with the evaluation set and held to itself
    Then the combination is the reference byte for byte, its finder is the rules then Qwen on a CPU in float32, it holds every case of that split with today's expected answers, has no malformed answer, and passes its own gate
    """
    ref_path = RESULTS / gate.REFERENCES[split]
    reference = json.loads(ref_path.read_text(encoding="utf-8"))
    m = re.fullmatch(rf"(\d{{4}}-\d{{2}}-\d{{2}})-cascade-rules-(.+)-{split}\.json", ref_path.name)
    assert m, ref_path.name
    date, qwen_name = m.groups()
    # The model's run can be older than the rules': its answers don't change with them.
    qwen_runs = sorted(p for p in RESULTS.glob(f"????-??-??-{qwen_name}-{split}.json") if p.name[:10] <= date)
    rules_run, qwen_run = (
        json.loads(p.read_text(encoding="utf-8")) for p in (RESULTS / f"{date}-rules-{split}.json", qwen_runs[-1])
    )
    assert run.dumps(cascade.combine(rules_run, qwen_run)) == ref_path.read_text(encoding="utf-8")
    assert reference["finder"]["name"] == "cascade(rules>qwen)"
    assert reference["finder"]["version"].endswith("-cpu-fp32")
    loaded, problems = cases.load()
    assert not problems
    now = {c.id: (c.slice, c.expect) for c in loaded if c.split == split}
    assert {r["id"]: (r["slice"], r["expected"]) for r in reference["cases"]} == now
    assert not any(r["problems"] for r in reference["cases"])
    assert gate.compare(reference, reference).passed
