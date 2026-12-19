"""The page finder's results as the wiki shows them: Markdown made from the saved runs, never typed.

    python -I tests/pagefinder/tables.py finders|slices|ml-tests|ml-sections     # a table
    python -I tests/pagefinder/tables.py questions-dev|questions-test|ml-score   # one figure

The wiki's page (``wiki/Page-finder-evaluation.md``) takes each through a generated block
(``<!-- gen: pagefinder NAME -->``, ``tests/catalog/wiki_blocks.py``), so a new reference, a new run
listed here or a changed score in ``ml_test_score.toml`` fails the wiki's test until the page is
written again.

- ``finders``: every finder on the test split, with its 95% Wilson interval, the two safety slices
  and McNemar's exact test against the rules (``score.py``).
- ``slices``: the gate's references, slice by slice, on both splits.
- ``ml-tests``, ``ml-sections``, ``ml-score``: the ML Test Score. The score is the lowest of the four
  sections' sums.

The same files give the same bytes. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import gate, score  # noqa: E402  (after the path line above, so the script also runs on its own)

RESULTS = HERE / "results"
ML_TESTS = HERE / "ml_test_score.toml"
BASELINE = "2026-12-19-rules-test.json"
# Every finder's run on the test split, in the table's order: what the table calls it, its saved run.
# The trained Qwen model as the showcase runs it (a CPU, float32).
FINDERS = [
    ("Rules, no model", BASELINE),
    ("**Cascade: the rules' refusals, then Qwen** (the one checked)", gate.REFERENCES["test"]),
    ("Qwen3-0.6B, trained (LoRA)", "2026-12-12-qwen-cpu-fp32-test.json"),
    ("Cascade: the rules' refusals, then mmBERT", "2026-12-19-cascade-rules-mmbert-test.json"),
    ("Qwen3.6-35B, not trained for this, told the answer rules", "2026-12-02-llm-test.json"),
    ("mmBERT-small, trained", "2026-12-02-mmbert-test.json"),
]
# The safety floor: where giving a page is the wrong thing to do.
SAFETY = {"out-of-scope": "Out of scope", "not-a-question": "Not a question"}
POINTS = (0, 0.5, 1)
TESTS_PER_SECTION = 7


def load(name: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((RESULTS / name).read_text(encoding="utf-8"))
    return result


def table(header: list[str], align: str, rows: list[list[str]]) -> str:
    """A Markdown table padded as Prettier pads it, so the formatter never changes a generated block.

    ``align`` has one letter per column: ``l`` or ``r``."""
    widths = [max(3, *(len(r[i]) for r in [header, *rows])) for i in range(len(header))]
    pad = {"l": str.ljust, "r": str.rjust}
    rule = ["-" * (w - 1) + ":" if a == "r" else "-" * w for w, a in zip(widths, align, strict=True)]
    body = [[pad[a](c, w) for c, w, a in zip(r, widths, align, strict=True)] for r in [header, *rows]]
    return "\n".join("| " + " | ".join(r) + " |" for r in [body[0], rule, *body[1:]])


def _share(r: dict[str, Any]) -> str:
    return f"{r['right']}/{r['n']}"


def finders() -> str:
    """Every finder on the test split."""
    rules = load(BASELINE)
    rows = []
    for label, name in FINDERS:
        run = load(name)
        s = score.score(run)
        o = s["overall"]
        if name == BASELINE:
            against, p = "–", "–"
        else:
            m = score.mcnemar(run, rules)
            against, p = f"{len(m['only_a'])} / {len(m['only_b'])}", f"{m['p']:.2f}"
        cells = [
            label,
            f"{_share(o)} ({score.pct(o['rate'])})",
            f"{score.pct(o['low'])}–{score.pct(o['high'])}",
            *(_share(s["slice"][k]) for k in SAFETY),
            against,
            p,
        ]
        rows.append(cells)
    header = ["Finder", "Right", "95% interval", *SAFETY.values(), "Only it right / only the rules", "p"]
    return table(header, "lrlrrrr", rows)


def slices() -> str:
    """What the gate holds a run to: the references' right answers per slice, on both splits."""
    scored = {split: score.score(load(name)) for split, name in gate.REFERENCES.items()}
    rows = [
        [name, *(_share(s["slice"][name]) if name in s["slice"] else "–" for s in scored.values())]
        for name in sorted({k for s in scored.values() for k in s["slice"]})
    ]
    rows.append(["**Overall**", *(_share(s["overall"]) for s in scored.values())])
    return table(["Slice", *scored], "l" + "r" * len(scored), rows)


def ml_sections(path: Path = ML_TESTS) -> list[dict[str, Any]]:
    """The ML Test Score's sections, each with its ``sum``; refused if a test is missing or misscored."""
    sections: list[dict[str, Any]] = tomllib.loads(path.read_text(encoding="utf-8"))["section"]
    for s in sections:
        if len(s["tests"]) != TESTS_PER_SECTION:
            raise ValueError(f"{s['name']}: {len(s['tests'])} tests, the rubric has {TESTS_PER_SECTION}")
        for t in s["tests"]:
            if t["points"] not in POINTS or not t["why"].strip():
                raise ValueError(f"{s['name']}, {t['name']}: 0, 0.5 or 1 point, with its reason")
        s["sum"] = sum(t["points"] for t in s["tests"])
    return sections


def ml_table() -> str:
    """Every test of the rubric, its points and why."""
    rows = [[s["name"], t["name"], f"{t['points']:g}", t["why"]] for s in ml_sections() for t in s["tests"]]
    return table(["Section", "Test", "Points", "Why"], "llrl", rows)


def ml_sums() -> str:
    """The four sections' sums."""
    rows = [[s["name"], f"{s['sum']:g} of {TESTS_PER_SECTION}"] for s in ml_sections()]
    return table(["Section", "Points"], "lr", rows)


def ml_score(path: Path = ML_TESTS) -> str:
    """The ML Test Score: the lowest section's sum."""
    return f"{min(s['sum'] for s in ml_sections(path)):g}"


def questions(split: str) -> str:
    """How many questions a split has, from its reference."""
    return str(len(load(gate.REFERENCES[split])["cases"]))


TABLES: dict[str, Callable[[], str]] = {
    "finders": finders,
    "slices": slices,
    "ml-tests": ml_table,
    "ml-sections": ml_sums,
    "ml-score": ml_score,
    "questions-dev": lambda: questions("dev"),
    "questions-test": lambda: questions("test"),
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("table", choices=list(TABLES))
    print(TABLES[ap.parse_args(argv).table]())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
