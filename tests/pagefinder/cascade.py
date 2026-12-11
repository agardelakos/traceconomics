"""A cascade of two finders, scored from their saved runs: the first's answer when it refuses, the second's otherwise.

    python -I tests/pagefinder/cascade.py RULES_RESULT MODEL_RESULT --out CASCADE_RESULT

The rule-based finder is never wrong in the safe direction on the sealed set (it gave no page
where "not available" was right) but misses phrasings; a trained model handles phrasing but may
give a page to a question the site can't answer. The cascade keeps the rules' refusals
(``not_available``) and takes the model's answer for everything else. Both runs must cover the
same questions; nothing is run again, so the cascade costs no extra look at the sealed split
beyond the two runs it combines (it is logged with them). Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import run  # noqa: E402  (after the path line above, so the script also runs on its own)


def combine(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """The cascade's run: per question, ``first``'s refusal if it refused, else ``second``'s answer."""
    by_id = {r["id"]: r for r in second["cases"]}
    if set(by_id) != {r["id"] for r in first["cases"]} or first["split"] != second["split"]:
        raise ValueError("the two runs must answer the same questions")
    rows = []
    for r in first["cases"]:
        pick = r if r["answer"].get("status") == "not_available" else by_id[r["id"]]
        rows.append({**pick, "right": run.fields(r["expected"], pick["answer"])})
    name = f"cascade({first['finder']['name']}>{second['finder']['name']})"
    version = f"{first['finder']['version']}+{second['finder']['version']}"
    return {**second, "finder": {"name": name, "version": version}, "cases": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("first", type=Path)
    ap.add_argument("second", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    result = combine(*(json.loads(p.read_text(encoding="utf-8")) for p in (args.first, args.second)))
    args.out.write_text(run.dumps(result), encoding="utf-8", newline="\n")
    right = sum(r["right"]["all"] for r in result["cases"])
    print(f"{args.out}: {right}/{len(result['cases'])} right")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
