"""The page finder's evaluation set: questions written by hand, each with its one right answer.

    python -I tests/pagefinder/cases.py --check     # validate every case; counts per slice and split

One TOML file per slice in ``cases/``: ``slice = "…"`` and a ``[[case]]`` table per question::

    [[case]]
    id = "PF-0001"                 # never reused; retired IDs are listed in cases/retired.toml
    q = "inflation for pensioners"
    lang = "en"                    # en, el, greeklish, mixed
    form = ["fragment"]            # optional: fragment, typo, no_accents, informal
    type = "mft"                   # CheckList: mft (minimum functionality), inv (invariance), dir (directional)
    partner = "PF-0002"            # inv and dir only: the case it is paired with
    by = "claude"                  # claude, owner-edited
    expect = { status = "found", page = "gr/inflation-by-group/explore/", params = { groups = ["pensioners/pensioners"] } }

Each case's split (``dev`` for tuning, ``test`` sealed) is not written by anyone: it is derived from
the case's ID with ``SEED``, committed before the first case and the first rule, so no one can pick
which questions are sealed. A pair always lands on one side (its lower ID decides), so a sealed
question never has its twin in the tuning set. About a third of the cases are ``dev``.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import schema  # noqa: E402  (after the path line above, so the script also runs on its own)

SEED = "pagefinder-2026-12-01"  # fixed before any case or rule was written; never change it
ID = re.compile(r"^PF-\d{4}$")
LANGS = ("en", "el", "greeklish", "mixed")
FORMS = ("fragment", "typo", "no_accents", "informal")
TYPES = ("mft", "inv", "dir")
WRITERS = ("claude", "owner-edited")
FIELDS = {"id", "q", "lang", "form", "type", "partner", "by", "expect", "note"}


@dataclass
class Case:
    id: str
    q: str
    lang: str
    type: str
    by: str
    expect: schema.Answer
    slice: str
    file: str
    form: list[str] = field(default_factory=list)
    partner: str | None = None
    note: str = ""

    @property
    def split(self) -> str:
        return split_of(min(self.id, self.partner) if self.partner else self.id)


def split_of(key: str) -> str:
    """``dev`` for about a third of the keys, ``test`` for the rest, fixed by SEED."""
    h = int.from_bytes(hashlib.sha256(f"{SEED}:{key}".encode()).digest()[:8], "big")
    return "dev" if h % 3 == 0 else "test"


def load(root: Path = HERE / "cases") -> tuple[list[Case], list[str]]:
    """Every case in ``root``, and the problems found while reading them."""
    cases: list[Case] = []
    problems: list[str] = []
    for f in sorted(root.glob("*.toml")):
        if f.name == "retired.toml":
            continue
        data = tomllib.loads(f.read_text(encoding="utf-8"))
        slice_ = data.get("slice")
        if not isinstance(slice_, str) or f.stem != slice_:
            problems.append(f"{f.name}: slice must be set and equal the file's name")
            continue
        for raw in data.get("case", []):
            extra = set(raw) - FIELDS
            missing = {"id", "q", "lang", "type", "by", "expect"} - set(raw)
            where = f"{f.name} {raw.get('id', '?')}"
            if extra or missing:
                problems.append(f"{where}: unknown fields {sorted(extra)}, missing {sorted(missing)}")
                continue
            cases.append(
                Case(
                    id=raw["id"],
                    q=raw["q"],
                    lang=raw["lang"],
                    type=raw["type"],
                    by=raw["by"],
                    expect=raw["expect"],
                    slice=slice_,
                    file=f.name,
                    form=list(raw.get("form", [])),
                    partner=raw.get("partner"),
                    note=raw.get("note", ""),
                )
            )
    return cases, problems


def retired(root: Path = HERE / "cases") -> set[str]:
    f = root / "retired.toml"
    return set(tomllib.loads(f.read_text(encoding="utf-8")).get("ids", [])) if f.is_file() else set()


def validate(cases: list[Case], catalog: dict, gone: set[str]) -> list[str]:
    """Every problem in the set: IDs, fields, pairs, and answers the catalog can't give."""
    pages: dict[str, dict] = catalog["pages"]
    out: list[str] = []
    by_id: dict[str, Case] = {}
    for c in cases:
        where = f"{c.file} {c.id}"
        if not ID.match(c.id):
            out.append(f"{where}: ID is not PF-NNNN")
        if c.id in by_id:
            out.append(f"{where}: ID used again (first in {by_id[c.id].file})")
        if c.id in gone:
            out.append(f"{where}: ID is retired")
        by_id[c.id] = c
        if not c.q.strip():
            out.append(f"{where}: empty question")
        if c.lang not in LANGS:
            out.append(f"{where}: lang {c.lang!r} not in {LANGS}")
        if bad := [f for f in c.form if f not in FORMS]:
            out.append(f"{where}: form {bad} not in {FORMS}")
        if c.type not in TYPES:
            out.append(f"{where}: type {c.type!r} not in {TYPES}")
        if c.by not in WRITERS:
            out.append(f"{where}: by {c.by!r} not in {WRITERS}")
        if (c.type == "mft") != (c.partner is None):
            out.append(f"{where}: inv and dir cases need a partner, mft cases none")
        out += [f"{where}: {p}" for p in schema.check(c.expect, set(pages))]
        out += [f"{where}: {p}" for p in check_params(c.expect, pages)]
    seen_q: dict[str, str] = {}
    for c in cases:
        key = " ".join(c.q.lower().split())
        if key in seen_q:
            out.append(f"{c.file} {c.id}: same question as {seen_q[key]}")
        seen_q.setdefault(key, c.id)
        if c.partner is None:
            continue
        p = by_id.get(c.partner)
        if p is None:
            out.append(f"{c.file} {c.id}: partner {c.partner} doesn't exist")
            continue
        if p.partner != c.id or p.type != c.type:
            out.append(f"{c.file} {c.id}: partner {p.id} must point back, with the same type")
        alike = schema.same(c.expect, p.expect)
        if c.type == "inv" and not alike:
            out.append(f"{c.file} {c.id}: an invariance pair expects the same answer as {p.id}")
        if c.type == "dir" and alike:
            out.append(f"{c.file} {c.id}: a directional pair expects a different answer from {p.id}")
    return out


def check_params(answer: schema.Answer, pages: dict[str, dict]) -> list[str]:
    """Settings must exist on the page, with allowed values, and never at their default (a default is absent)."""
    params = answer.get("params") or {}
    page = answer.get("page")
    allowed: dict[str, dict] = pages.get(page, {}).get("params", {}) if page else {}
    out: list[str] = []
    for key, value in params.items():
        spec = allowed.get(key)
        if spec is None:
            out.append(f"setting {key} doesn't exist on {page}")
            continue
        values = value if isinstance(value, list) else [value]
        if bad := [v for v in values if v not in spec["values"]]:
            out.append(f"{key}: {bad} not among {spec['values']}")
        if isinstance(value, list):
            if len(value) > spec.get("max", len(value)):
                out.append(f"{key}: more than {spec['max']}")
            if len(set(value)) != len(value):
                out.append(f"{key}: a value twice")
        elif value == spec["default"]:
            out.append(f"{key}={value} is the default: leave it out")
    return out


def counts(cases: list[Case]) -> str:
    """A table of cases per slice and split, then per language, type and writer."""
    by = Counter((c.slice, c.split) for c in cases)
    lines = [f"{'slice':<22} {'dev':>4} {'test':>5} {'all':>5}"]
    for s in sorted({c.slice for c in cases}):
        d, t = by[(s, "dev")], by[(s, "test")]
        lines.append(f"{s:<22} {d:>4} {t:>5} {d + t:>5}")
    d, t = sum(c.split == "dev" for c in cases), sum(c.split == "test" for c in cases)
    lines.append(f"{'all':<22} {d:>4} {t:>5} {d + t:>5}")
    for name, key in (("lang", "lang"), ("type", "type"), ("by", "by")):
        lines.append(
            f"{name}: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(getattr(c, key) for c in cases).items()))
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="validate the set and print its counts")
    ap.add_argument("--catalog", type=Path, default=HERE / "catalog.json")
    args = ap.parse_args(argv)
    cases, problems = load()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    problems += validate(cases, catalog, retired())
    print(counts(cases))
    if problems:
        print(f"\n{len(problems)} problem(s):", *problems, sep="\n  ", file=sys.stderr)
        return 1
    print(f"\n{len(cases)} cases, no problems")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
