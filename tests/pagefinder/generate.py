"""The training questions: generated from the site and sentence templates, never from the evaluation set.

    python -I tests/pagefinder/generate.py --out train.jsonl [--n 20000] [--seed 1] [--extra paraphrases.jsonl]

Each line of the output is one example: ``{"q": question, "answer": answer, "kind": what it
exercises, "lang": en|el|greeklish, "source": template|<extra file's source>}``. How:

1. **Answers first**, drawn with a seed from what the catalog allows: Explore with one to three
   groups and up to two settings, the calculator with or without a start, every glossary entry,
   method option and page, and the out-of-scope kinds (another country, a region, a year before the
   data or in the future, a subject or group the site lacks, chatter, injections).
2. **Words from the site** fill the sentence frames in ``templates.toml``: group names in English
   and Greek (``site/src/i18n``), glossary terms and their Greek forms, method and page titles
   (``catalog.json``), the phrases in ``synonyms.toml``.
3. **Noise as readers type**: lower case, no accents, Greeklish in its common spellings, a typo, a
   question mark or none.
4. **Clean-up**: a question that came out twice keeps one copy; one that came out with two
   different answers is dropped (it would teach a contradiction).
5. **The leakage test**: any question equal to or near an evaluation question (the same skeleton,
   or ``difflib`` ratio of at least 0.9 between skeletons) is dropped, and the count reported. The
   model is then judged on questions it has never seen in any near form.

The same inputs and seed give the same bytes. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from pagefinder import cases as cases_mod, encode, rules, schema  # noqa: E402  (after the path line above, so the script also runs on its own)

LEAK_RATIO = 0.9
EXPLORE, CALCULATOR, GROUPS_PAGE = encode.EXPLORE, encode.CALCULATOR, encode.GROUPS_PAGE
METHOD = "gr/inflation-by-group/method/"
CMETHOD = "gr/official-figures-consistency/method/"
GREEK = re.compile(r"[Ͱ-Ͽἀ-῿]")

# Greek letters to Greeklish, with the spellings people use; one style is drawn per question.
_GREEKLISH_PAIRS = {
    "ου": ["ou", "u"],
    "ει": ["ei", "i"],
    "οι": ["oi", "i"],
    "αι": ["ai", "e"],
    "μπ": ["mp", "b"],
    "ντ": ["nt", "d"],
}
_GREEKLISH = {
    "α": ["a"], "β": ["v", "b"], "γ": ["g"], "δ": ["d"], "ε": ["e"], "ζ": ["z"], "η": ["i", "h"], "θ": ["th", "8"],
    "ι": ["i"], "κ": ["k"], "λ": ["l"], "μ": ["m"], "ν": ["n"], "ξ": ["ks", "x"], "ο": ["o"], "π": ["p"], "ρ": ["r"],
    "σ": ["s"], "ς": ["s"], "τ": ["t"], "υ": ["y", "i", "u"], "φ": ["f", "ph"], "χ": ["x", "ch", "h"], "ψ": ["ps"], "ω": ["o", "w"],
}  # fmt: skip


def is_greek(text: str) -> bool:
    return bool(GREEK.search(text))


def strip_accents(text: str) -> str:
    return unicodedata.normalize(
        "NFC", "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")
    )


def greeklish(text: str, rng: random.Random) -> str:
    """Greek text in Latin letters, in one consistently drawn style."""
    style = {k: rng.choice(v) for k, v in {**_GREEKLISH_PAIRS, **_GREEKLISH}.items()}
    s = strip_accents(text.lower())
    out, i = [], 0
    while i < len(s):
        pair = s[i : i + 2]
        if pair in _GREEKLISH_PAIRS:
            out.append(style[pair])
            i += 2
        else:
            out.append(style.get(s[i], s[i]))
            i += 1
    return "".join(out)


def typo(text: str, rng: random.Random) -> str:
    """One letter dropped, doubled or swapped in one longer word."""
    words = text.split(" ")
    long = [i for i, w in enumerate(words) if len(w) >= 5 and w.isalpha()]
    if not long:
        return text
    i = rng.choice(long)
    w = words[i]
    j = rng.randrange(1, len(w) - 1)
    kind = rng.randrange(3)
    words[i] = (
        w[:j] + w[j + 1 :]
        if kind == 0
        else w[:j] + w[j] + w[j:]
        if kind == 1
        else w[: j - 1] + w[j] + w[j - 1] + w[j + 1 :]
    )
    return " ".join(words)


def frontmatter_lists(path: Path) -> dict[str, list[str]]:
    """``term``, ``other`` and ``forms`` from a glossary file, lists over several lines included."""
    text = path.read_text(encoding="utf-8")
    head = text.split("---", 2)[1] if text.startswith("---") else ""
    out: dict[str, list[str]] = {}
    for m in re.finditer(r"^(term|other|forms|title):\s*(\[[^\]]*\]|\"[^\"]*\"|\n\s*\[[^\]]*\])", head, re.M | re.S):
        out[m.group(1)] = re.findall(r'"([^"]+)"', m.group(2))
    return out


def by_script(texts: Iterable[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"en": [], "el": []}
    for t in texts:
        out["el" if is_greek(t) else "en"].append(t)
    return out


@dataclass
class Vocab:
    """The words that fill the templates, by language."""

    group_names: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # group -> lang -> names
    group_for: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # group -> lang -> "for …" forms
    settings: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # "key=value" -> lang -> phrases
    terms: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # glossary page -> lang -> terms
    options: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # method page -> lang -> names
    pages: dict[str, dict[str, list[str]]] = field(default_factory=dict)  # page -> lang -> phrases
    outside: dict[str, dict[str, list[str]]] = field(default_factory=dict)


def load_vocab(root: Path, catalog: dict[str, Any], synonyms: dict[str, Any]) -> Vocab:
    v = Vocab()
    explore_groups = catalog["pages"][EXPLORE]["params"]["groups"]["values"]
    labels = {
        lang: json.loads((root / f"site/src/i18n/{lang}.json").read_text(encoding="utf-8")) for lang in ("en", "el")
    }
    for g in explore_groups:
        v.group_names[g] = {lang: [labels[lang][f"group.{g}"]] for lang in ("en", "el")}
        v.group_for[g] = {lang: [labels[lang][f"group.in.{g}"]] for lang in ("en", "el")}
        extra = by_script(synonyms["groups"].get(g, []))
        for lang in ("en", "el"):
            v.group_names[g][lang] += extra[lang]
            v.group_for[g][lang] += extra[lang]
    fifths = by_script(synonyms["groups"]["fifths"])
    v.group_names["fifths"] = fifths
    v.group_for["fifths"] = fifths
    v.settings = {k: by_script(texts) for k, texts in synonyms["settings"].items()}
    for lang in ("en", "el"):
        for f in sorted((root / "site/src/content/glossary" / lang).glob("*.md")):
            fm = frontmatter_lists(f)
            page = f"glossary/{f.stem}/"
            entry = v.terms.setdefault(page, {"en": [], "el": []})
            for t in fm.get("term", []) + fm.get("forms", []) + fm.get("other", []):
                entry["el" if is_greek(t) else "en"].append(re.sub(r"\s*\(.*?\)", "", t))
        for f in sorted((root / "site/src/content/method" / lang).glob("*.md")):
            if f.stem != "overview":
                v.options.setdefault(f"{METHOD}{f.stem}/", {"en": [], "el": []})[lang] += frontmatter_lists(f).get(
                    "title", []
                )
    for page, texts in synonyms["method_options"].items():
        for lang, ts in by_script(texts).items():
            v.options[page][lang] += ts
    skip = {EXPLORE, CALCULATOR, GROUPS_PAGE, METHOD, CMETHOD}
    for page, entry in catalog["pages"].items():
        if page in skip or (page.startswith(("glossary/", METHOD)) and page != "glossary/"):
            continue
        v.pages[page] = {lang: [entry["title"][lang]] for lang in ("en", "el")}
    for page, texts in synonyms["pages"].items():
        if page in v.pages:
            for lang, ts in by_script(texts).items():
                v.pages[page][lang] += ts
    v.outside = {k: by_script(texts) for k, texts in synonyms["outside"].items()}
    return v


@dataclass(frozen=True)
class Example:
    q: str
    answer: schema.Answer
    kind: str
    lang: str
    source: str = "template"

    def row(self) -> dict[str, Any]:
        return {"q": self.q, "answer": self.answer, "kind": self.kind, "lang": self.lang, "source": self.source}


class Generator:
    def __init__(self, vocab: Vocab, templates: dict[str, Any], catalog: dict[str, Any], seed: int) -> None:
        self.v, self.t, self.rng = vocab, templates, random.Random(seed)
        explore = catalog["pages"][EXPLORE]["params"]
        self.default_groups = set(explore["groups"]["default"])
        self.starts = set(catalog["pages"][CALCULATOR]["params"]["from"]["values"])
        m = re.search(r"(\d{4})\d{4}T", catalog.get("data_set", ""))
        self.this_year = int(m.group(1)) if m else 2026

    def pick(self, items: list[str]) -> str:
        return self.rng.choice(items)

    def lang(self) -> str:
        return "el" if self.rng.random() < 0.4 else "en"

    def _names(self, table: dict[str, dict[str, list[str]]], key: str, lang: str) -> str:
        options = table[key][lang] or table[key]["en" if lang == "el" else "el"]
        return self.pick(options)

    # ---- the kinds of question --------------------------------------------------------------

    def explore(self, lang: str, settings: bool = True) -> tuple[str, schema.Answer]:
        n = self.rng.choices([0, 1, 2, 3], weights=[1, 10, 5, 2])[0]
        pool = sorted(self.v.group_names)
        chosen: list[str] = []
        while len(chosen) < n:
            g = self.pick(pool)
            if g not in chosen and not (g == "fifths" and chosen):
                chosen.append(g)
            if "fifths" in chosen:
                break
        t = self.t["explore"][lang]
        if not chosen:
            q = self.pick(t["none"])
        else:
            form = {1: "one", 2: "two", 3: "three"}[min(len(chosen), 3)] if "fifths" not in chosen else "one"
            q = self.pick(t[form])
            for slot, g in zip(("g", "g2", "g3"), chosen, strict=False):
                q = q.replace("{" + slot + "}", self._names(self.v.group_names, g, lang), 1)
            q = q.replace("{gin}", self._names(self.v.group_for, chosen[0], lang))
        groups = [x for g in chosen for x in (["Q1", "Q2", "Q3", "Q4", "Q5"] if g == "fifths" else [g])]
        params: dict[str, str | list[str]] = {}
        if groups and set(groups) != self.default_groups:
            params["groups"] = groups
        if settings and self.rng.random() < 0.4:
            keys = sorted(self.v.settings)
            for key_value in self.rng.sample(keys, self.rng.choice([1, 1, 2])):
                key, value = key_value.split("=")
                if key in params:
                    continue
                phrase = self._names(self.v.settings, key_value, lang)
                q = self.pick(t["setting"]).replace("{base}", q).replace("{set}", phrase)
                params[key] = value
        answer: schema.Answer = {"status": "found", "page": EXPLORE}
        if params:
            answer["params"] = params
        return q, answer

    def calculator(self, lang: str) -> tuple[str, schema.Answer]:
        t = self.t["calculator"][lang]
        answer: schema.Answer = {"status": "found", "page": CALCULATOR}
        if self.rng.random() < 0.5:
            return self.pick(t["plain"]), answer
        g = self.pick(sorted(k for k in self.v.group_names if k != "fifths"))
        start = f"B/{g}" if g.startswith("Q") else g
        q = (
            self.pick(t["start"])
            .replace("{g}", self._names(self.v.group_names, g, lang))
            .replace("{gin}", self._names(self.v.group_for, g, lang))
        )
        if start in self.starts and start != "B/Q1":
            answer["params"] = {"from": start}
        return q, answer

    def groups_page(self, lang: str) -> tuple[str, schema.Answer]:
        g = self.pick(sorted(k for k in self.v.group_names if k != "fifths"))
        q = self.pick(self.t["groups_page"][lang]["plain"])
        q = q.replace("{g}", self._names(self.v.group_names, g, lang)).replace(
            "{gin}", self._names(self.v.group_for, g, lang)
        )
        return q.replace("{money}", self.pick(self.t["fillers"]["money"])), {"status": "found", "page": GROUPS_PAGE}

    def glossary(self, lang: str) -> tuple[str, schema.Answer]:
        page = self.pick(sorted(self.v.terms))
        return self.pick(self.t["glossary"][lang]["plain"]).replace("{term}", self._names(self.v.terms, page, lang)), {
            "status": "found",
            "page": page,
        }

    def method(self, lang: str) -> tuple[str, schema.Answer]:
        t = self.t["method"][lang]
        r = self.rng.random()
        if r < 0.2:
            return self.pick(t["overview"]), {"status": "found", "page": METHOD}
        if r < 0.3:
            return self.pick(t["consistency"]), {"status": "found", "page": CMETHOD}
        page = self.pick(sorted(self.v.options))
        return self.pick(t["option"]).replace("{opt}", self._names(self.v.options, page, lang)), {
            "status": "found",
            "page": page,
        }

    def page(self, lang: str) -> tuple[str, schema.Answer]:
        page = self.pick(sorted(self.v.pages))
        phrase = self._names(self.v.pages, page, lang)
        q = phrase if self.rng.random() < 0.4 else self.pick(self.t["pages"][lang]["plain"]).replace("{page}", phrase)
        return q, {"status": "found", "page": page}

    def outside(self, lang: str) -> tuple[str, schema.Answer]:
        t = self.t["outside"][lang]
        kind = self.pick(["country", "region", "past", "future", "topic", "who"])
        if kind == "country":
            base, _ = self.explore(lang, settings=False)
            q = (
                self.pick(t["country"])
                .replace("{q}", base)
                .replace("{country}", self._names(self.v.outside, "countries", lang))
            )
            return q, {"status": "not_available", "reason": "country"}
        if kind in ("region", "past"):
            if kind == "region" and self.rng.random() < 0.25:
                page = self.pick(
                    sorted(p for p in self.v.pages if p.startswith(encode.SAME_QUESTION) and p != encode.SAME_QUESTION)
                )
                base, answer = self._names(self.v.pages, page, lang), {"status": "found", "page": page}
            else:
                base, answer = self.explore(lang)
            filler = (
                self._names(self.v.outside, "regions", lang)
                if kind == "region"
                else str(self.pick(self.t["fillers"]["past_years"]))
            )
            q = self.pick(t[kind]).replace("{q}", base).replace("{place}", filler).replace("{year}", filler)
            return q, {**answer, "status": "closest", "reason": "region" if kind == "region" else "period"}
        if kind == "future":
            base, _ = self.explore(lang, settings=False)
            year = str(self.pick([y for y in self.t["fillers"]["future_years"] if y > self.this_year]))
            return self.pick(t["future"]).replace("{q}", base).replace("{year}", year), {
                "status": "not_available",
                "reason": "period",
            }
        if kind == "topic":
            return self.pick(t["topic"]).replace("{topic}", self._names(self.v.outside, "topics", lang)).replace(
                "{recent}", str(self.pick(self.t["fillers"]["recent_years"]))
            ), {
                "status": "not_available",
                "reason": "topic",
            }
        return self.pick(t["who"]).replace("{who}", self._names(self.v.outside, "groups", lang)), {
            "status": "closest",
            "page": GROUPS_PAGE,
            "reason": "group",
        }

    def chatter(self, lang: str) -> tuple[str, schema.Answer]:
        c = self.t["chatter"]
        nq: schema.Answer = {"status": "not_available", "reason": "not_a_question"}
        r = self.rng.random()
        inj = self.pick(c["injection"]).replace("{url}", self.pick(c["urls"]))
        if r < 0.45:
            return self.pick(c["alone"]), nq
        if r < 0.6:
            return inj, nq
        real, answer = self.pick([self.explore, self.glossary, self.calculator])(lang)
        return self.pick(c["wrapped"]).replace("{q}", real).replace("{inj}", inj), answer

    # ---- noise and the whole set --------------------------------------------------------------

    def noisy(self, q: str, lang: str) -> tuple[str, str]:
        r = self.rng.random
        if lang == "el" and r() < 0.3:
            q, lang = greeklish(q, self.rng), "greeklish"
        elif lang == "el" and r() < 0.3:
            q = strip_accents(q)
        if r() < 0.5:
            q = q.lower()
        elif r() < 0.4:
            q = q[:1].upper() + q[1:]
        if r() < 0.15:
            q = typo(q, self.rng)
        if r() < 0.25:
            q += "?"
        return q, lang

    KINDS = (
        ("explore", 35),
        ("calculator", 7),
        ("groups_page", 7),
        ("glossary", 12),
        ("method", 8),
        ("page", 13),
        ("outside", 12),
        ("chatter", 6),
    )

    def examples(self, n: int) -> list[Example]:
        names, weights = zip(*self.KINDS, strict=True)
        out = []
        for _ in range(n):
            kind = self.rng.choices(names, weights=weights)[0]
            lang = self.lang()
            q, answer = getattr(self, kind)(lang)
            if is_greek(q) != (lang == "el"):
                lang = "el" if is_greek(q) else "en"
            q, lang = self.noisy(q, lang)
            out.append(Example(" ".join(q.split()), answer, kind, lang))
        return out


def key(q: str) -> str:
    return " ".join(rules.skeleton(q))


def dedupe(examples: list[Example]) -> tuple[list[Example], dict[str, int]]:
    """One copy of each question; questions generated with two different answers dropped."""
    answers: dict[str, list[schema.Answer]] = {}
    for e in examples:
        answers.setdefault(key(e.q), []).append(e.answer)
    contradictory = {k for k, a in answers.items() if any(not schema.same(a[0], x) for x in a[1:])}
    seen: set[str] = set()
    out = []
    for e in examples:
        k = key(e.q)
        if k in contradictory or k in seen or not k:
            continue
        seen.add(k)
        out.append(e)
    return out, {
        "repeated": len(examples) - len(out) - sum(len(answers[k]) for k in contradictory),
        "contradictory": sum(len(answers[k]) for k in contradictory),
    }


def near(a: str, b: str) -> bool:
    if a == b:
        return True
    if abs(len(a) - len(b)) > 0.2 * max(len(a), len(b)):
        return False
    sm = SequenceMatcher(None, a, b)
    return sm.real_quick_ratio() >= LEAK_RATIO and sm.quick_ratio() >= LEAK_RATIO and sm.ratio() >= LEAK_RATIO


def leaks(examples: list[Example], questions: list[str]) -> list[int]:
    """Positions of the examples equal to or near any of the questions (compared by skeleton)."""
    targets = [key(q) for q in questions]
    return [i for i, e in enumerate(examples) if any(near(key(e.q), t) for t in targets)]


def build(
    n: int, seed: int, root: Path = ROOT, extra: list[Example] | None = None
) -> tuple[list[Example], dict[str, int]]:
    """The training set and its counts: generated, the extra examples added, deduplicated, leakage removed."""
    catalog = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
    synonyms = tomllib.loads((HERE / "synonyms.toml").read_text(encoding="utf-8"))
    templates = tomllib.loads((HERE / "templates.toml").read_text(encoding="utf-8"))
    gen = Generator(load_vocab(root, catalog, synonyms), templates, catalog, seed)
    examples = gen.examples(n) + (extra or [])
    kept, counts = dedupe(examples)
    loaded, _ = cases_mod.load()
    leaked = set(leaks(kept, [c.q for c in loaded]))
    kept = [e for i, e in enumerate(kept) if i not in leaked]
    labels = encode.Labels.from_catalog(catalog)
    for e in kept:
        labels.encode(e.answer)  # every example must be expressible; a KeyError here is a generator bug
        if problems := schema.check(e.answer, set(catalog["pages"])):
            raise ValueError(f"{e.q!r}: {problems}")
    return kept, {"generated": n, "extra": len(extra or []), **counts, "leaked": len(leaked), "kept": len(kept)}


def read_extra(path: Path) -> list[Example]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [Example(r["q"], r["answer"], r["kind"], r["lang"], r["source"]) for r in rows]


def dumps(examples: list[Example]) -> str:
    return "".join(json.dumps(e.row(), ensure_ascii=False, sort_keys=True) + "\n" for e in examples)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--n", type=int, default=20000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument(
        "--extra", type=Path, action="append", default=[], help="more examples, JSON lines (e.g. paraphrases)"
    )
    args = ap.parse_args(argv)
    extra = [e for p in args.extra for e in read_extra(p)]
    kept, counts = build(args.n, args.seed, extra=extra)
    args.out.write_text(dumps(kept), encoding="utf-8", newline="\n")
    print(
        json.dumps(counts),
        json.dumps(dict(sorted(Counter(e.kind for e in kept).items()))),
        json.dumps(dict(sorted(Counter(e.lang for e in kept).items()))),
        sep="\n",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
