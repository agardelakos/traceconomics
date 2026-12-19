"""Run a page finder over one split of the evaluation set and save every answer.

    python -I tests/pagefinder/run.py --split dev                          # tune on this, as often as needed
    python -I tests/pagefinder/run.py --split test --why "G1 review"       # sealed: every run is logged

Trained finders (``--finder mmbert --model DIR``) run inside the training container
(``train/run.sh``), with ``--out`` pointing at a writable folder. The Qwen finder also runs on a
CPU (``--finder qwen --model DIR --device cpu``) with the packages in ``cpu/requirements.txt``.

Writes ``results/<date>-<finder>-<split>.json``: the finder's name and version, the catalog's data
set, and per case its expected answer, the finder's answer and which fields were right. A ``test``
run also appends a line to ``results/test-log.jsonl`` (date, finder, version, why): the sealed
split is looked at only at a review gate, and every look stays on record. Scoring is ``score.py``.

The same finder, cases and date give the same bytes. Standard library only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import cases as cases_mod, schema  # noqa: E402  (after the path line above, so the script also runs on its own)

RESULTS = HERE / "results"
FORMAT = "pagefinder-result-1"


def fields(expected: schema.Answer, answer: schema.Answer) -> dict[str, bool]:
    """Which parts of the answer are right: status, page, settings (groups as a set), reason, and all of them."""
    exp_params = expected.get("params") or {}
    got_params = answer.get("params") or {}
    return {
        "status": answer.get("status") == expected.get("status"),
        "page": answer.get("page") == expected.get("page"),
        "params": schema.same({"status": "found", "params": exp_params}, {"status": "found", "params": got_params}),
        "reason": answer.get("reason") == expected.get("reason"),
        "all": schema.same(expected, answer),
    }


def run(
    find: Callable[[str], schema.Answer],
    finder: dict[str, str],
    cases: list[cases_mod.Case],
    split: str,
    date: str,
    data_set: str,
) -> dict[str, Any]:
    """Every case of the split, answered, in ID order."""
    rows = []
    for c in sorted((c for c in cases if c.split == split), key=lambda c: c.id):
        answer = find(c.q)
        problems = schema.check(answer)
        rows.append(
            {
                "id": c.id,
                "slice": c.slice,
                "lang": c.lang,
                "form": c.form,
                "type": c.type,
                "partner": c.partner,
                "by": c.by,
                "expected": c.expect,
                "answer": answer,
                "problems": problems,
                "right": fields(c.expect, answer),
            }
        )
    return {
        "format": FORMAT,
        "date": date,
        "finder": finder,
        "split": split,
        "data_set": data_set,
        "seed": cases_mod.SEED,
        "cases": rows,
    }


def dumps(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--split", choices=("dev", "test"), required=True)
    ap.add_argument("--finder", choices=("rules", "mmbert", "qwen", "llm"), default="rules")
    ap.add_argument(
        "--model", type=Path, help="a trained model's folder (trained finders; inside the training container)"
    )
    ap.add_argument("--device", default="cuda", help="where a trained Qwen finder runs: cuda (default) or cpu")
    ap.add_argument(
        "--dtype",
        choices=("bfloat16", "float32"),
        default="bfloat16",
        help="the trained Qwen finder's arithmetic: bfloat16 (as trained, default) or float32",
    )
    ap.add_argument("--why", help="required for the test split: the review gate this run is for")
    ap.add_argument("--date", default=dt.datetime.now(dt.UTC).date().isoformat())
    ap.add_argument("--out", type=Path, default=RESULTS)
    args = ap.parse_args(argv)
    if args.split == "test" and not (args.why or "").strip():
        ap.error("the test split is sealed: say which review gate this run is for with --why")

    if args.finder == "rules":
        from pagefinder import rules

        finder = rules.default()
    elif args.finder == "llm":
        from pagefinder import llm

        finder = llm.Finder(json.loads((HERE / "catalog.json").read_text(encoding="utf-8")))
    else:
        if args.model is None:
            ap.error(f"--finder {args.finder} needs --model")
        # These need torch: the training container, or (Qwen) the CPU packages.
        if args.finder == "mmbert":
            from pagefinder.train import mmbert

            finder = mmbert.Finder(args.model)
        else:
            from pagefinder.train import qwen

            finder = qwen.Finder(args.model, device=args.device, dtype=args.dtype)
    catalog = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
    loaded, problems = cases_mod.load()
    problems += cases_mod.validate(loaded, catalog, cases_mod.retired())
    if problems:
        print("the evaluation set has problems; run cases.py --check", file=sys.stderr)
        return 1
    result = run(
        finder.find,
        {"name": finder.name, "version": finder.version},
        loaded,
        args.split,
        args.date,
        catalog["data_set"],
    )
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"{args.date}-{finder.name}-{args.split}.json"
    out.write_text(dumps(result), encoding="utf-8", newline="\n")
    if args.split == "test":
        line = {"date": args.date, "finder": finder.name, "version": finder.version, "file": out.name, "why": args.why}
        with (args.out / "test-log.jsonl").open("a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    right = sum(r["right"]["all"] for r in result["cases"])
    print(f"{out}: {right}/{len(result['cases'])} right")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
