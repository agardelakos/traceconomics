"""Do two machines give the same answers? Compare two folders of saved runs (``run.py``, ``cascade.py``), file by file.

    python -I tests/pagefinder/same.py X86_RESULTS ARM_RESULTS

The showcase runs the page finder on an x86 and an Arm runner. Both must write the same files
(matched by name, the leading run date left out) and each pair must be the same bytes once the run
date inside is set aside: the date is when the run happened, not what it answered, and two runners
can start on either side of midnight. Everything else counts, down to the last character of every
answer, because "the same model gives the same answer on every machine" is the claim under test;
a score that holds while answers move would hide exactly that. A difference names the questions
whose answers differ. The test-split log (``test-log.jsonl``) is not a run and is left out.

Exit 0 when every pair is the same, 1 otherwise. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import run  # noqa: E402  (after the path line above, so the script also runs on its own)

DATED = re.compile(r"^\d{4}-\d{2}-\d{2}-")


def runs(folder: Path) -> dict[str, Path]:
    """The folder's saved runs, by name without the run date."""
    return {DATED.sub("", p.name): p for p in sorted(folder.glob("*.json"))}


def undated(result: dict[str, Any]) -> str:
    """The run as ``run.py`` writes it, with the run date set aside."""
    return run.dumps({k: v for k, v in result.items() if k != "date"})


def compare(a: Path, b: Path) -> list[str]:
    """Every difference between the two folders' runs; empty when they are the same."""
    ra, rb = runs(a), runs(b)
    problems = [f"only in {a.name}: {n}" for n in sorted(ra.keys() - rb.keys())]
    problems += [f"only in {b.name}: {n}" for n in sorted(rb.keys() - ra.keys())]
    if not ra and not rb:
        problems.append("no runs in either folder")
    for name in sorted(ra.keys() & rb.keys()):
        x, y = (json.loads(p.read_text(encoding="utf-8")) for p in (ra[name], rb[name]))
        if undated(x) == undated(y):
            continue
        by_id = {r["id"]: r["answer"] for r in y.get("cases", [])}
        moved = sorted(r["id"] for r in x.get("cases", []) if by_id.get(r["id"]) != r["answer"])
        problems.append(
            f"{name}: differs" + (f"; answers differ for {', '.join(moved)}" if moved else " (not in the answers)")
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("a", type=Path)
    ap.add_argument("b", type=Path)
    args = ap.parse_args(argv)
    problems = compare(args.a, args.b)
    names = sorted(runs(args.a).keys() & runs(args.b).keys())
    print(f"{args.a} against {args.b}: {len(names)} runs in both")
    for line in problems:
        print(f"  FAILED: {line}")
    print("  the same, answer for answer" if not problems else "  they differ")
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
