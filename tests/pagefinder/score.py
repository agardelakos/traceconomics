"""Score a page finder's saved run (``run.py``): accuracy with intervals, per slice, test type, language and writer.

    python -I tests/pagefinder/score.py results/2026-12-01-rules-dev.json [--json]
    python -I tests/pagefinder/score.py RESULT --against OTHER          # two finders, question by question

- **Accuracy** is the share of cases whose whole answer is right (status, page, settings with groups
  as a set, reason). Each rate carries a 95% **Wilson score interval**: the usual "± 2 standard
  errors" gives impossible ranges (above 100%) at high accuracy or on a small slice; Wilson's never
  leaves 0–100% and is honest on a few dozen cases.
- **Pairs.** An invariance pair (the same question in other words) is *consistent* when both get the
  same answer, right or wrong; a directional pair when the answers differ. A finder can be
  consistently wrong, so consistency is reported beside accuracy, not instead of it.
- **Where it goes wrong:** which field was wrong, and a table of expected against given status.
- **Two finders on the same questions** (``--against``): only the questions exactly one of them gets
  right carry information. **McNemar's test** asks whether that split could be chance (Dietterich,
  *Neural Computation* 10(7), 1998: for algorithms run once, "the only test with acceptable type I
  error"), here always in its exact form: under "no difference", each such question is a fair coin,
  so the p-value is a two-sided binomial tail. The usual chi-square shortcut is for many such
  questions; we have tens.

Standard library only.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import schema  # noqa: E402  (after the path line above, so the script also runs on its own)

Z95 = 1.959963984540054  # the normal quantile for a two-sided 95% interval


def wilson(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """The Wilson score interval for k successes in n trials."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    # At 0 or n successes one end is exactly 0 or 1; rounding must not leave it a hair inside.
    return (0.0 if k == 0 else max(0.0, centre - half), 1.0 if k == n else min(1.0, centre + half))


def rate(k: int, n: int) -> dict[str, Any]:
    lo, hi = wilson(k, n)
    return {"right": k, "n": n, "rate": k / n if n else None, "low": lo, "high": hi}


def score(result: dict[str, Any]) -> dict[str, Any]:
    """Every number the report shows, from one saved run."""
    rows: list[dict[str, Any]] = result["cases"]
    by_id = {r["id"]: r for r in rows}
    out: dict[str, Any] = {
        "finder": result["finder"],
        "split": result["split"],
        "date": result["date"],
        "data_set": result["data_set"],
        "overall": rate(sum(r["right"]["all"] for r in rows), len(rows)),
        "malformed": sorted(r["id"] for r in rows if r["problems"]),
    }
    for dim in ("slice", "type", "lang", "by"):
        groups: dict[str, list[bool]] = defaultdict(list)
        for r in rows:
            groups[r[dim]].append(r["right"]["all"])
        out[dim] = {k: rate(sum(v), len(v)) for k, v in sorted(groups.items())}
    forms: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        for f in r["form"] or ["plain"]:
            forms[f].append(r["right"]["all"])
    out["form"] = {k: rate(sum(v), len(v)) for k, v in sorted(forms.items())}

    pairs: dict[str, list[bool]] = {"inv": [], "dir": []}
    for r in rows:
        p = by_id.get(r["partner"] or "")
        if p is None or r["id"] > p["id"]:
            continue  # each pair once, by its lower ID; a partner outside this split is skipped
        alike = schema.same(r["answer"], p["answer"])
        pairs[r["type"]].append(alike if r["type"] == "inv" else not alike)
    out["pairs"] = {
        "inv_consistent": rate(sum(pairs["inv"]), len(pairs["inv"])),
        "dir_differ": rate(sum(pairs["dir"]), len(pairs["dir"])),
    }
    wrong = [r for r in rows if not r["right"]["all"]]
    out["wrong_field"] = dict(
        sorted(
            Counter(next(f for f in ("status", "page", "params", "reason") if not r["right"][f]) for r in wrong).items()
        )
    )
    out["status_table"] = {
        exp: {
            got: n
            for (e, got), n in sorted(
                Counter((r["expected"]["status"], r["answer"].get("status")) for r in rows).items()
            )
            if e == exp
        }
        for exp in schema.STATUSES
    }
    return out


def mcnemar(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Two runs on the same questions: how many only ``a`` gets right, only ``b``, and the exact two-sided p-value."""
    ra = {r["id"]: r["right"]["all"] for r in a["cases"]}
    rb = {r["id"]: r["right"]["all"] for r in b["cases"]}
    if set(ra) != set(rb):
        raise ValueError("the two runs answered different questions")
    only_a = sorted(i for i in ra if ra[i] and not rb[i])
    only_b = sorted(i for i in ra if rb[i] and not ra[i])
    n, k = len(only_a) + len(only_b), min(len(only_a), len(only_b))
    p = min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2**n) if n else 1.0
    return {"only_a": only_a, "only_b": only_b, "p": p}


def pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f}%"


def report(s: dict[str, Any]) -> str:
    """The scores as Markdown."""
    o = s["overall"]
    lines = [
        f"# {s['finder']['name']} {s['finder']['version']} on {s['split']} ({s['date']}, data {s['data_set']})",
        "",
        f"**{o['right']}/{o['n']} right: {pct(o['rate'])}** (95% interval {pct(o['low'])}–{pct(o['high'])})",
    ]
    for dim, title in (
        ("slice", "Slice"),
        ("type", "Test type"),
        ("lang", "Language"),
        ("form", "Form"),
        ("by", "Writer"),
    ):
        lines += ["", f"| {title} | Right | Rate | 95% interval |", "|---|---:|---:|---|"]
        for k, v in s[dim].items():
            lines.append(f"| {k} | {v['right']}/{v['n']} | {pct(v['rate'])} | {pct(v['low'])}–{pct(v['high'])} |")
    inv, dr = s["pairs"]["inv_consistent"], s["pairs"]["dir_differ"]
    lines += [
        "",
        f"Invariance pairs answered alike: {inv['right']}/{inv['n']} ({pct(inv['rate'])}). "
        f"Directional pairs answered differently: {dr['right']}/{dr['n']} ({pct(dr['rate'])}).",
        "",
        "First wrong field of each wrong answer: "
        + (", ".join(f"{k} {v}" for k, v in s["wrong_field"].items()) or "none")
        + ".",
        "",
        "| Expected \\ given | " + " | ".join(schema.STATUSES) + " |",
        "|---|" + "---:|" * len(schema.STATUSES),
    ]
    for exp, row in s["status_table"].items():
        lines.append(f"| {exp} | " + " | ".join(str(row.get(g, 0)) for g in schema.STATUSES) + " |")
    if s["malformed"]:
        lines += ["", "Malformed answers: " + ", ".join(s["malformed"])]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("result", type=Path)
    ap.add_argument("--json", action="store_true", help="the numbers as JSON instead of Markdown")
    ap.add_argument("--against", type=Path, help="another run on the same questions: McNemar's exact test")
    args = ap.parse_args(argv)
    result = json.loads(args.result.read_text(encoding="utf-8"))
    if args.against:
        other = json.loads(args.against.read_text(encoding="utf-8"))
        m = mcnemar(result, other)
        name = lambda r: f"{r['finder']['name']} {r['finder']['version']}"  # noqa: E731  (a one-line label)
        print(f"Only {name(result)} right: {len(m['only_a'])} ({', '.join(m['only_a']) or 'none'})")
        print(f"Only {name(other)} right: {len(m['only_b'])} ({', '.join(m['only_b']) or 'none'})")
        print(f"McNemar's exact test, two-sided: p = {m['p']:.4f}")
        return 0
    s = score(result)
    print(json.dumps(s, indent=1, sort_keys=True) if args.json else report(s), end="" if not args.json else "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
