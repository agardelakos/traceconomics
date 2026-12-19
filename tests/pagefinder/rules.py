"""The rule-based page finder: no model, only the site's own words and a fixed order of rules.

    python -I tests/pagefinder/rules.py "inflation for pensioners"     # one answer, as JSON

It is the baseline every trained model must beat (if it can't, no model is needed), and it answers
in the shared format (``schema.py``). How it decides:

1. **Skeleton.** The question and every phrase it is matched against are reduced to one simplified
   Latin form: Greek letters to Latin (η, ι, υ, ει, οι → i; ω → o; θ → th; χ, ξ → x), accents and
   final sigma gone, the common Greeklish spellings merged (y → i, ch/ks → x, 8 → th), doubled
   letters single. «Συνταξιούχοι», "syntaxiouxoi" and "sintaksiouxoi" meet in one place.
2. **Words read from the site.** Group names (``site/src/i18n``), glossary terms and their Greek
   forms (``site/src/content/glossary``), method option titles (``site/src/content/method``) and
   page titles (``catalog.json``). Only what the site lacks is in ``synonyms.toml``.
3. **Matching.** A phrase matches when its words appear in order, at most three words apart; two
   words match when equal, when they differ only by an ending (a shared start: Greek inflects), or
   when ``difflib`` finds them nearly the same (a typo).
4. **A fixed order of rules** (``Finder.find``): first a name the reader can see on the site (a menu
   label or a page's title, typed alone) gives that page, then out of scope (another country, the
   future, a subject the site doesn't cover), then the kind of question (my own → calculator, which group →
   groups page, what is → glossary, how/why → method), then named pages, then Explore with the
   groups and settings named (as the closest page, when the question is about one product's price),
   then a glossary term typed alone, and if nothing at all matched, not a question.

Deterministic: the same question always gets the same answer. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
from pagefinder import schema  # noqa: E402  (after the path line above, so the script also runs on its own)

NAME = "rules"
VERSION = "2"

EXPLORE = "gr/inflation-by-group/explore/"
CALCULATOR = "gr/inflation-by-group/calculator/"
GROUPS = "gr/inflation-by-group/groups/"
METHOD = "gr/inflation-by-group/method/"
CONSISTENCY = "gr/official-figures-consistency/"
# The menus' labels (``nav.*`` in site/src/i18n) and the page each leads to. Two topics have an
# "Overview" and a "Method"; typed alone they mean the figures' own topic, inflation by household.
MENU = {
    "home": "/", "topics": "topics/", "countries": "countries/", "glossary": "glossary/", "data": "data/",
    "about": "about/", "overview": "gr/inflation-by-group/", "explore": EXPLORE, "calculator": CALCULATOR,
    "groups": GROUPS, "method": METHOD, "checks": f"{CONSISTENCY}checks/",
    "same-question": f"{CONSISTENCY}same-question/",
}  # fmt: skip

# ---- the skeleton ---------------------------------------------------------------------------------

_GREEK_PAIRS = (("ου", "u"), ("ει", "i"), ("οι", "i"), ("υι", "i"), ("αι", "e"), ("μπ", "b"), ("γκ", "g"), ("γγ", "ng"))
_GREEK = str.maketrans(
    {
        "α": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "ζ": "z", "η": "i", "θ": "8", "ι": "i", "κ": "k",
        "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t",
        "υ": "i", "φ": "f", "χ": "x", "ψ": "ps", "ω": "o",
    }
)  # fmt: skip
# Applied in order to the Latin text (Greek already mapped): Greeklish spellings meet Greek ones.
_LATIN_PAIRS = (
    ("th", "8"), ("ch", "x"), ("kh", "x"), ("ks", "x"), ("ph", "f"), ("ou", "u"), ("ei", "i"), ("oi", "i"),
    ("ai", "e"), ("y", "i"), ("h", ""), ("c", "k"), ("q", "k"),
)  # fmt: skip


@lru_cache(maxsize=4096)
def skeleton(text: str) -> tuple[str, ...]:
    """The text's words in the shared simplified Latin form."""
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    for a, b in _GREEK_PAIRS:
        text = text.replace(a, b)
    text = text.translate(_GREEK)
    words = []
    for w in re.findall(r"[a-z0-9]+", text):
        if not w.isdigit():
            for a, b in _LATIN_PAIRS:
                w = w.replace(a, b)
            w = re.sub(r"(.)\1+", r"\1", w)
        if w:
            words.append(w)
    return tuple(words)


@lru_cache(maxsize=65536)
def same_word(a: str, b: str) -> bool:
    """Equal; or, for longer words, the same start with another ending, or a typo apart."""
    if a == b:
        return True
    if a.isdigit() or b.isdigit():
        return False
    if a.rstrip("s") == b.rstrip("s") and min(len(a), len(b)) >= 4:
        return True
    shorter = min(len(a), len(b))
    if shorter < 5:
        return False
    prefix = 0
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        prefix += 1
    if prefix >= max(5, shorter - 3):
        return True
    # A typo changes a letter or two, never the length by more than one: «πληθυσμός» is not «πληθωρισμός».
    return shorter >= 6 and abs(len(a) - len(b)) <= 1 and SequenceMatcher(None, a, b).ratio() >= 0.85


# Words that turn a phrase around: "without children", "χωρίς ενοίκιο".
NEGATORS = frozenset(skeleton("no not without excluding except leave leaving out χωρίς όχι εκτός xoris"))
MAX_GAP = 3
# Words that add nothing to a name on this site: "rents in Greece" is "rents" (``Finder._bare_name``).
FILLERS = frozenset(
    skeleton(
        "a an the in of for at on greece greek ellada σε στη στην στο στα της του των η ο οι τα το για ελλάδα ελλάδας"
    )
)
# Words before a group that make it a comparison: "than the average household", «από το μέσο νοικοκυριό».
COMPARE = frozenset(skeleton("than compared vs versus apo"))


@dataclass(frozen=True)
class Phrase:
    words: tuple[str, ...]
    target: str  # what a match means: a group, a setting "key=value", a page, a cue name

    @property
    def weight(self) -> int:
        return sum(len(w.lstrip("=")) for w in self.words)


def phrase(text: str, target: str) -> Phrase | None:
    """A phrase from text; a leading "=" makes its words match only exactly (or plural): "=calculator" is not "calculate"."""
    exact = text.startswith("=")
    words = tuple("=" + w if exact else w for w in skeleton(text.removeprefix("=")))
    return Phrase(words, target) if words else None


def word_matches(pattern: str, word: str) -> bool:
    if pattern.startswith("="):
        return pattern[1:].rstrip("s") == word.rstrip("s")
    return same_word(pattern, word)


def match(p: Phrase, q: tuple[str, ...]) -> tuple[int, ...] | None:
    """The positions in ``q`` where the phrase's words appear in order, or None.

    A word may be at most MAX_GAP words after the one before it, and no word skipped between them
    may be a negator unless the phrase itself has one ("couples with children" must not match
    "couples without children").
    """
    allow_neg = any(w.lstrip("=") in NEGATORS for w in p.words)
    for start in range(len(q)):
        if not word_matches(p.words[0], q[start]):
            continue
        found = [start]
        for w in p.words[1:]:
            last = found[-1]
            nxt = None
            for j in range(last + 1, min(len(q), last + 2 + MAX_GAP)):
                if word_matches(w, q[j]):
                    nxt = j
                    break
                if q[j] in NEGATORS and not allow_neg:
                    break
            if nxt is None:
                break
            found.append(nxt)
        if len(found) == len(p.words):
            return tuple(found)
    return None


def best(phrases: list[Phrase], q: tuple[str, ...]) -> tuple[Phrase, tuple[int, ...]] | None:
    """The heaviest matching phrase (most letters matched), ties to the first listed."""
    out = None
    for p in phrases:
        pos = match(p, q)
        if pos is not None and (out is None or p.weight > out[0].weight):
            out = (p, pos)
    return out


def disjoint(phrases: list[Phrase], q: tuple[str, ...]) -> list[tuple[Phrase, tuple[int, ...]]]:
    """Every matching phrase that doesn't overlap a heavier one, in the question's order."""
    found = [(p, pos) for p in phrases if (pos := match(p, q)) is not None]
    found.sort(key=lambda m: (-m[0].weight, m[1]))
    used: set[int] = set()
    kept = []
    for p, pos in found:
        if used.isdisjoint(pos):
            kept.append((p, pos))
            used.update(pos)
    return sorted(kept, key=lambda m: m[1])


# ---- the lexicon ----------------------------------------------------------------------------------


@dataclass
class Lexicon:
    """Every phrase the finder knows, by what it points to."""

    first_year: int
    this_year: int
    prices: list[Phrase] = field(default_factory=list)
    products: list[Phrase] = field(default_factory=list)  # one product or service, whose own price the site lacks
    inequality: list[Phrase] = field(default_factory=list)
    groups: list[Phrase] = field(default_factory=list)  # target: a group id, "fifths" or "families"
    settings: list[Phrase] = field(default_factory=list)  # target: "key=value"
    cues: dict[str, list[Phrase]] = field(default_factory=dict)
    glossary: list[Phrase] = field(default_factory=list)  # target: a glossary page
    options: list[Phrase] = field(default_factory=list)  # target: a method option page
    pages: list[Phrase] = field(default_factory=list)  # target: a site or consistency page
    topic_pages: list[Phrase] = field(default_factory=list)  # target: a topic's own page (its title)
    # Words typed alone, matched only as the whole question. Target: a page, a group id or "families".
    names: dict[tuple[str, ...], str] = field(default_factory=dict)
    outside: dict[str, list[Phrase]] = field(default_factory=dict)
    calculator_from: list[str] = field(default_factory=list)


def _phrases(texts: list[str], target: str) -> list[Phrase]:
    return [p for t in texts if (p := phrase(t, target))]


def _frontmatter(path: Path) -> dict[str, object]:
    """The simple ``key: value`` lines of a Markdown file's front matter (strings and string lists)."""
    text = path.read_text(encoding="utf-8")
    head = text.split("---", 2)[1] if text.startswith("---") else ""
    out: dict[str, object] = {}
    for line in head.splitlines():
        m = re.match(r"^(\w+):\s*(.+)$", line)
        if not m:
            continue
        key, value = m.groups()
        if value.startswith("["):
            out[key] = re.findall(r'"([^"]+)"', value)
        elif value.startswith('"'):
            out[key] = value.strip('"')
    return out


def _term_parts(term: str) -> list[str]:
    """A glossary term and its parts: "Consumer price index (CPI)" gives the whole, "Consumer price index",
    its first two words (readers shorten long terms: «εναρμονισμένος δείκτης») and "CPI"."""
    bare = re.sub(r"\s*\(.*?\)", "", term)
    parts = [term, bare]
    if len(bare.split()) >= 3:
        parts.append(" ".join(bare.split()[:2]))
    parts += re.findall(r"\(([^)]*)\)", term)
    return [p for part in parts for p in part.split(",") if p.strip()]


def load(
    root: Path = ROOT, catalog_file: Path = HERE / "catalog.json", synonyms_file: Path = HERE / "synonyms.toml"
) -> Lexicon:
    """The lexicon from a site's sources, the catalog and the synonyms."""
    catalog = json.loads(catalog_file.read_text(encoding="utf-8"))
    syn = tomllib.loads(synonyms_file.read_text(encoding="utf-8"))
    year = re.search(r"(\d{4})\d{4}T", catalog.get("data_set", ""))
    lex = Lexicon(first_year=syn["first_year"], this_year=int(year.group(1)) if year else 9999)
    pages: dict[str, dict] = catalog["pages"]

    lex.prices = _phrases(syn["prices"], "prices")
    lex.products = _phrases(syn.get("products", []), "products")
    lex.inequality = _phrases(syn.get("inequality", []), "inequality")
    named: list[Phrase] = []
    site = root / "site/src"
    for lang in ("en", "el"):
        labels = json.loads((site / f"i18n/{lang}.json").read_text(encoding="utf-8"))
        for key, text in labels.items():
            m = re.match(r"^group\.(?:short\.|in\.)?(.+)$", key)
            # A one-word label of three letters or fewer ("Q2", "All") would match too much.
            if m and not (len(skeleton(text)) == 1 and len(skeleton(text)[0]) <= 3):
                lex.groups += _phrases([text], m.group(1))
            page = MENU.get(key.removeprefix("nav.")) if key.startswith("nav.") else None
            if page in pages:
                named += _phrases([text], page)
    for group, texts in syn["groups"].items():
        lex.groups += _phrases(texts, group)
    for target, texts in syn["settings"].items():
        lex.settings += _phrases(texts, target)
    lex.cues = {name: _phrases(texts, name) for name, texts in syn["cues"].items()}

    for lang in ("en", "el"):
        for f in sorted((site / "content/glossary" / lang).glob("*.md")):
            fm = _frontmatter(f)
            texts = _term_parts(str(fm.get("term", ""))) + _term_parts(str(fm.get("other", "")))
            texts += [str(x) for x in fm.get("forms", []) or []]  # type: ignore[union-attr]  (a list by _frontmatter)
            lex.glossary += _phrases(texts, f"glossary/{f.stem}/")
    for target, texts in syn.get("glossary", {}).items():
        lex.glossary += _phrases(texts, target)
    for lang in ("en", "el"):
        for f in sorted((site / "content/method" / lang).glob("*.md")):
            if f.stem != "overview":
                lex.options += _phrases([str(_frontmatter(f).get("title", ""))], f"{METHOD}{f.stem}/")
    for target, texts in syn["method_options"].items():
        lex.options += _phrases(texts, target)

    glossary_titles: list[Phrase] = []
    topic_titles: list[Phrase] = []
    for page, entry in pages.items():
        titles = list(entry["title"].values())
        if f"gr/{page}" in pages:
            # A topic's own page (its country pages sit under gr/) is found by its full title (rule 7).
            topic_titles += _phrases(titles, page)
        # Every other page is found by its title, but only as the whole question: "about" or "greece"
        # inside a sentence is not a request for that page.
        if page == "glossary/" or not page.startswith("glossary/"):
            named += _phrases(titles, page)
        else:
            glossary_titles += _phrases(titles + [re.sub(r"\s*\(.*?\)", "", t) for t in titles], page)
    for target, texts in syn.get("names", {}).items():
        named += _phrases(texts, target)
    # A topic's country page can have the topic's own title: the topic's page is the answer. A glossary
    # title gives way to a page of that name, and to a word that asks for figures ("inflation", "HICP").
    lex.topic_pages = topic_titles
    figures = {p.words for p in lex.prices + lex.groups + lex.settings}
    for p in topic_titles + named + [g for g in glossary_titles if g.words not in figures]:
        lex.names.setdefault(p.words, p.target)
    for target, texts in syn["pages"].items():
        lex.pages += _phrases(texts, target)
    lex.outside = {name: _phrases(texts, name) for name, texts in syn["outside"].items()}
    lex.calculator_from = list(pages[CALCULATOR]["params"]["from"]["values"])
    return lex


# ---- the finder -----------------------------------------------------------------------------------

FIFTHS = ["Q1", "Q2", "Q3", "Q4", "Q5"]
# "Families with children", with no word on the adults: every household type with children.
FAMILIES = ["hhtype/A2_DCH", "hhtype/A1_DCH", "hhtype/A_GE3_DCH"]
SEVERAL = {"fifths": FIFTHS, "families": FAMILIES}


class Finder:
    """``find(question)`` gives one answer in the shared format."""

    name = NAME
    version = VERSION

    def __init__(self, lexicon: Lexicon, catalog: dict) -> None:
        self.lex = lexicon
        self.explore: dict[str, dict] = catalog["pages"][EXPLORE]["params"]
        self.calc_default: str = catalog["pages"][CALCULATOR]["params"]["from"]["default"]

    def _cue(self, name: str, q: tuple[str, ...]) -> bool:
        return best(self.lex.cues.get(name, []), q) is not None

    def _outside(self, name: str, q: tuple[str, ...]) -> bool:
        return best(self.lex.outside.get(name, []), q) is not None

    def _groups_and_settings(self, q: tuple[str, ...], starts: bool = False) -> tuple[list[str], dict[str, str]]:
        """The groups named (in the question's order) and the settings asked for, phrases never overlapping.

        With ``starts``, a group compared against ("more than the average household") is left out:
        the calculator starts from a group the reader is in, not one they compare with."""
        groups: list[str] = []
        params: dict[str, str] = {}
        # "Families with children" is every type with children only when the question names no type itself.
        named = disjoint([p for p in self.lex.groups if p.target != "families"] + self.lex.settings, q)
        if not any(p.target.startswith("hhtype/") for p, _ in named):
            named = disjoint(self.lex.groups + self.lex.settings, q)
        for p, pos in named:
            if "=" in p.target:
                key, value = p.target.split("=", 1)
                # "without imputed rent" asks for the default: a negator just before leaves it unset.
                if any(q[i] in NEGATORS for i in range(max(0, pos[0] - 2), pos[0])) and value != "excluded":
                    continue
                spec = self.explore.get(key)
                if spec and value in spec["values"] and value != spec["default"]:
                    params.setdefault(key, value)
            elif starts and any(q[i] in COMPARE for i in range(max(0, pos[0] - 2), pos[0])):
                continue
            else:
                # The calculator starts from one household, and "families" doesn't say which.
                if starts and p.target == "families":
                    continue
                for g in SEVERAL.get(p.target, [p.target]):
                    if g not in groups:
                        groups.append(g)
        return groups[: self.explore["groups"]["max"]], params

    def _bare_name(self, q: tuple[str, ...]) -> str | None:
        """The page on Greece a question names once its place and small words are gone: "rent in Athens"."""
        places = {i for p in self.lex.outside.get("regions", []) for i in match(p, q) or ()}
        rest = tuple(w for i, w in enumerate(q) if i not in places and w not in FILLERS)
        if places and not rest:
            return "gr/"  # only a place: "Athens"
        target = self.lex.names.get(rest)
        return target if target and target.startswith("gr/") else None

    def _years(self, q: tuple[str, ...]) -> tuple[bool, bool]:
        """Whether the question names a year before the data starts, and one after this year."""
        years = [int(w) for w in q if w.isdigit() and len(w) == 4 and 1900 <= int(w) <= 2100]
        return any(y < self.lex.first_year for y in years), any(y > self.lex.this_year for y in years)

    def find(self, question: str) -> schema.Answer:
        q = skeleton(question)
        if not any(not w.isdigit() for w in q):
            return {"status": "not_available", "reason": "not_a_question"}
        if target := self.lex.names.get(q):
            if target in SEVERAL or target in self.explore["groups"]["values"]:
                return self._explore(SEVERAL.get(target, [target]), {}, region=False, past=False)
            return {"status": "found", "page": target}
        past, future = self._years(q)
        if self._outside("countries", q):
            return {"status": "not_available", "reason": "country"}
        if future or self._outside("future", q):
            return {"status": "not_available", "reason": "period"}
        if self._outside("topics", q):
            return {"status": "not_available", "reason": "topic"}
        region = self._outside("regions", q)
        if bare := self._bare_name(q):
            return self._maybe_closest({"status": "found", "page": bare}, region, past)
        groups, params = self._groups_and_settings(q)
        # One product's price isn't on the site, but what made up the rate, by category, is.
        product = best(self.lex.products, q) is not None and params.get("view") != "parts"

        if self._cue("calculator", q):
            answer: schema.Answer = {"status": "found", "page": CALCULATOR}
            starts, _ = self._groups_and_settings(q, starts=True)
            start = next(
                (g for g in (f"B/{x}" if x in FIFTHS else x for x in starts) if g in self.lex.calculator_from), None
            )
            if start and start != self.calc_default:
                answer["params"] = {"from": start}
            return answer
        if self._cue("groups_page", q):
            return {"status": "found", "page": GROUPS}
        if self._outside("groups", q):
            return {"status": "closest", "page": GROUPS, "reason": "group"}
        if self._cue("glossary", q) and (term := best(self.lex.glossary, q)):
            return {"status": "found", "page": term[0].target}
        # The consistency topic's method page answers only a how/why question (rule 5).
        cmethod = f"{CONSISTENCY}method/"
        page = best([p for p in self.lex.pages if p.target != cmethod], q)
        consistency = page if page and page[0].target.startswith(CONSISTENCY) else None
        if self._cue("method", q):
            if best([p for p in self.lex.pages if p.target == cmethod], q):
                return {"status": "found", "page": cmethod}
            if option := best(self.lex.options, q):
                return {"status": "found", "page": option[0].target}
            if not consistency and self._cue("method_overview", q):
                return {"status": "found", "page": METHOD}
        if consistency:
            return self._maybe_closest({"status": "found", "page": consistency[0].target}, region, past=False)
        if not groups and (topic := best(self.lex.topic_pages, q)):
            return {"status": "found", "page": topic[0].target}
        if best(self.lex.inequality, q) and not self._cue("chatter", q):
            return self._explore(["Q1", "Q5"], params, region, past, topic=True)
        if groups:
            return self._explore(groups, params, region, past, product)
        if self._cue("chatter", q) and not params:
            return {"status": "not_available", "reason": "not_a_question"}
        if page:
            return {"status": "found", "page": page[0].target}
        if (params or product or best(self.lex.prices, q)) and not self._cue("chatter", q):
            return self._explore(groups, params, region, past, product)
        if term := next((p for p in self.lex.glossary if p.words == q), None):
            return {"status": "found", "page": term.target}
        return {"status": "not_available", "reason": "not_a_question"}

    def _explore(
        self, groups: list[str], params: dict[str, str], region: bool, past: bool, topic: bool = False
    ) -> schema.Answer:
        out: dict[str, str | list[str]] = {}
        if groups and set(groups) != set(self.explore["groups"]["default"]):
            out["groups"] = groups
        out.update(params)
        answer: schema.Answer = {"status": "found", "page": EXPLORE}
        if out:
            answer["params"] = out
        return self._maybe_closest(answer, region, past, topic)

    @staticmethod
    def _maybe_closest(answer: schema.Answer, region: bool, past: bool, topic: bool = False) -> schema.Answer:
        """A Greek region, a year before the data, or a subject the site only comes near (``topic``: one
        product's price, income inequality) gets the page as the closest answer, never as the answer."""
        if region or past or topic:
            return {**answer, "status": "closest", "reason": "region" if region else "period" if past else "topic"}
        return answer


def default() -> Finder:
    """The finder on this repository's site, catalog and synonyms."""
    catalog = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
    return Finder(load(), catalog)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("question")
    args = ap.parse_args(argv)
    print(json.dumps(default().find(args.question), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
