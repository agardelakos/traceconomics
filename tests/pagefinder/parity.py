"""What the rule-based finder knows and answers, saved for the site's own copy of it to be checked against.

    python -I tests/pagefinder/parity.py --n 600 --out site/src/lib/pagefinder/parity.json
    python -I tests/pagefinder/parity.py --n 12000 --out /tmp/parity.json     # a larger proof, not committed

The site's search box runs the same rules in TypeScript (``site/src/lib/pagefinder/``). This writes
one JSON file with the lexicon as ``rules.py`` loads it, the answers to every evaluation question
and to ``n`` generated ones (``generate.py``), and pairs of words with whether they match. The
TypeScript tests load that lexicon, not the site's present one, so a new word on the site changes
nothing there: the file says what the rules *do*, and is made again only when the rules change.
Standard library only.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import cases, generate, rules  # noqa: E402  (after the path line above, so the script also runs on its own)

SEED = 20261219
# Short searches and odd input the question sets have few of.
EXTRA = (
    "", "?!", "123 456", "Greece", "ΕΛΛΆΔΑ", "ellada", "data", "Εξερεύνηση", "price of bread", "τιμή ρεύματος",
    "rent in Athens", "ενοίκια στην Ελλάδα", "Crete", "families", "families with kids", "poverty", "φτώχεια", "ΑΕΠ",
    "inflation 2031", "inflation 1995", "a joke about bread", "what drove food prices", "coicop", "İstanbul", "naïve café",
)  # fmt: skip


def phrases(ps: list[rules.Phrase]) -> list[list[str]]:
    return [[" ".join(p.words), p.target] for p in ps]


def lexicon(lex: rules.Lexicon) -> dict[str, Any]:
    """The lexicon as plain data: each phrase is its words (already in skeleton form) and its target."""
    out: dict[str, Any] = {"first_year": lex.first_year, "this_year": lex.this_year}
    for name in (
        "prices",
        "products",
        "inequality",
        "groups",
        "settings",
        "glossary",
        "options",
        "pages",
        "topic_pages",
    ):
        out[name] = phrases(getattr(lex, name))
    for name in ("cues", "outside"):
        out[name] = {k: phrases(v) for k, v in getattr(lex, name).items()}
    out["names"] = {" ".join(words): target for words, target in lex.names.items()}
    out["calculator_from"] = lex.calculator_from
    return out


def finder_from(saved: dict[str, Any]) -> rules.Finder:
    """The finder on a saved file's own word list and settings: the opposite of ``lexicon``."""

    def back(rows: list[list[str]]) -> list[rules.Phrase]:
        return [rules.Phrase(tuple(words.split(" ")), target) for words, target in rows]

    data = saved["lexicon"]
    lists = ("prices", "products", "inequality", "groups", "settings", "glossary", "options", "pages", "topic_pages")
    lex = rules.Lexicon(
        first_year=data["first_year"],
        this_year=data["this_year"],
        **{name: back(data[name]) for name in lists},
        cues={k: back(v) for k, v in data["cues"].items()},
        outside={k: back(v) for k, v in data["outside"].items()},
        names={tuple(words.split(" ")): target for words, target in data["names"].items()},
        calculator_from=data["calculator_from"],
    )
    pages = {
        rules.EXPLORE: {"params": saved["explore"]},
        rules.CALCULATOR: {"params": {"from": {"default": saved["calculator_default"]}}},
    }
    return rules.Finder(lex, {"pages": pages})


def build(n: int) -> dict[str, Any]:
    finder = rules.default()
    made, _ = generate.build(max(3000, 3 * n), seed=SEED)
    rng = random.Random(SEED)
    questions = [c.q for c in cases.load()[0]] + list(EXTRA) + rng.sample([e.q for e in made], min(n, len(made)))
    seen = sorted({w for q in questions for w in rules.skeleton(q)})
    known = sorted({w.lstrip("=") for p in finder.lex.groups + finder.lex.prices for w in p.words})
    pairs = [(a, b) for a in known for b in seen if a != b and a[:2] == b[:2]]
    words = [[a, b, rules.same_word(a, b)] for a, b in pairs]
    yes = [w for w in words if w[2]]
    no = rng.sample([w for w in words if not w[2]], min(len(yes), len(words) - len(yes)))
    return {
        "rules_version": rules.VERSION,
        "lexicon": lexicon(finder.lex),
        "explore": finder.explore,
        "calculator_default": finder.calc_default,
        "skeletons": [[q, " ".join(rules.skeleton(q))] for q in questions[:400]],
        "same_word": sorted(yes[:400] + no[:400]),
        "answers": [[q, finder.find(q)] for q in questions],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--n", type=int, default=600, help="how many generated questions")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    data = build(args.n)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"{args.out}: {len(data['answers'])} answers, {len(data['same_word'])} word pairs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
