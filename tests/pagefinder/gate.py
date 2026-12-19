"""The showcase's regression gate: a run of the page finder must score no worse than its recorded reference.

    python -I tests/pagefinder/gate.py RESULT                 # the reference for RESULT's split (REFERENCES)
    python -I tests/pagefinder/gate.py RESULT --reference REF

The reference is a saved run (``run.py``, ``cascade.py``) of the same finder, recorded once on a
CPU and reviewed: the cascade of the rule-based finder and the trained Qwen model, on PyTorch's
CPU build, in float32. Not in bf16, the format it was trained in: on a question where two pages
are nearly tied, bf16's rounding lets the processor decide (an x86 and an Arm CPU gave different
pages for one test question), while float32 gave the same answers on every CPU tried. A reference
that depends on the processor could not hold a run to it strictly. The showcase workflow runs the cascade again every week and on every change to this
folder; a run passes when

- it is the same finder at the same version (a new model or new rules need a new reference,
  recorded and reviewed, never an automatic one: otherwise a regression would be written in as the
  new normal),
- it answers the same questions (a changed evaluation set needs a new reference too),
- no answer is malformed,
- and overall, and in every slice, it gets at least as many questions right as the reference.

The bar is "no worse", not "the same answers": a better slice passes and says so (record a new
reference at the next review). Answers that differ from the reference's without costing a slice
are listed but pass: the same code on another processor can round differently, and whether it
does is the x86/Arm comparison's question, not this gate's.

Counts, not rates: both runs answer the same questions, so one more wrong answer anywhere is a
regression, whatever the intervals say. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import schema  # noqa: E402  (after the path line above, so the script also runs on its own)

# The recorded reference for each split, in results/: the cascade (rules, then Qwen on a CPU in
# float32) as run on the maintainer's desktop. Each is "<date>-cascade-rules-<qwen run>-<split>.json",
# built from "<date>-rules-<split>.json" and the latest "<qwen run>-<split>.json" up to that date,
# beside it: new rules are combined with the model's saved answers, which they don't change.
REFERENCES = {
    "dev": "2026-12-19-cascade-rules-qwen-cpu-fp32-dev.json",
    "test": "2026-12-19-cascade-rules-qwen-cpu-fp32-test.json",
}


@dataclass
class Verdict:
    """What the gate found: ``problems`` fail it; ``notes`` are printed and pass."""

    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.problems


def _right(rows: list[dict[str, Any]], key: str | None) -> Counter[str]:
    """Right answers per value of ``key`` (all rows under "overall" when ``key`` is None)."""
    return Counter("overall" if key is None else r[key] for r in rows if r["right"]["all"])


def _sizes(rows: list[dict[str, Any]]) -> Counter[str]:
    return Counter(r["slice"] for r in rows)


def compare(result: dict[str, Any], reference: dict[str, Any]) -> Verdict:
    """The run against its reference, as the module docstring describes."""
    v = Verdict()
    if result["finder"] != reference["finder"]:
        v.problems.append(
            f"another finder: {result['finder']['name']} {result['finder']['version']}, the reference is "
            f"{reference['finder']['name']} {reference['finder']['version']}: record a new reference at a review"
        )
        return v
    if result["split"] != reference["split"]:
        v.problems.append(f"another split: {result['split']}, the reference is {reference['split']}")
        return v
    rows, ref_rows = result["cases"], reference["cases"]
    ids, ref_ids = {r["id"] for r in rows}, {r["id"] for r in ref_rows}
    if ids != ref_ids:
        v.problems.append(
            f"the evaluation set changed ({len(ids - ref_ids)} questions new, {len(ref_ids - ids)} gone): "
            "record a new reference at a review"
        )
        return v
    ref_by_id = {r["id"]: r for r in ref_rows}
    edited = sorted(
        r["id"]
        for r in rows
        if (r["slice"], r["expected"]) != (ref_by_id[r["id"]]["slice"], ref_by_id[r["id"]]["expected"])
    )
    if edited:
        v.problems.append(
            f"the evaluation set changed (questions with another slice or answer: {', '.join(edited)}): "
            "record a new reference at a review"
        )
        return v
    malformed = sorted(r["id"] for r in rows if r["problems"])
    if malformed:
        v.problems.append(f"malformed answers: {', '.join(malformed)}")

    got, want = _right(rows, None)["overall"], _right(ref_rows, None)["overall"]
    sizes = _sizes(rows)
    by_slice, ref_by_slice = _right(rows, "slice"), _right(ref_rows, "slice")
    for name, n, now, then in [("overall", len(rows), got, want)] + [
        (f"slice {s}", sizes[s], by_slice[s], ref_by_slice[s]) for s in sorted(sizes)
    ]:
        if now < then:
            v.problems.append(f"{name}: {now}/{n} right, the reference {then}/{n}")
        elif now > then:
            v.notes.append(f"{name}: {now}/{n} right, better than the reference's {then}/{n}")

    moved = sorted(r["id"] for r in rows if not schema.same(r["answer"], ref_by_id[r["id"]]["answer"]))
    if moved:
        v.notes.append(f"{len(moved)} answers differ from the reference's: {', '.join(moved)}")
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("result", type=Path)
    ap.add_argument("--reference", type=Path, help="default: the recorded reference for the result's split")
    args = ap.parse_args(argv)
    result = json.loads(args.result.read_text(encoding="utf-8"))
    ref_path = args.reference or HERE / "results" / REFERENCES[result["split"]]
    reference = json.loads(ref_path.read_text(encoding="utf-8"))
    v = compare(result, reference)
    right = sum(r["right"]["all"] for r in result["cases"])
    print(f"{args.result.name} against {ref_path.name}: {right}/{len(result['cases'])} right")
    for line in v.notes:
        print(f"  note: {line}")
    for line in v.problems:
        print(f"  FAILED: {line}")
    print("  passed" if v.passed else "  the gate failed")
    return 0 if v.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
