"""The page finder's catalog: every answer a finder may give, read from a built site, never typed.

    python -I tests/pagefinder/catalog.py site/dist --data-set real/20261130T142422Z > tests/pagefinder/catalog.json
    python -I tests/pagefinder/catalog.py site/dist --compare tests/pagefinder/catalog.json

``--compare`` is the page-list check: it exits 1 when the build's pages or settings differ from the
saved catalog's, because the trained finders know only the saved list (a new page they can never
answer, a removed one they still point to): the model needs retraining. Titles and descriptions
aside. Run it on a build of a production data set: some pages exist only with real data (checks
the made-up data set has no rows for), so a build of made-up data differs by design.

From the build's ``sitemap.xml``: every page (its path without the language; ``/`` for the language
home) with its title and description in each language. From the pages themselves: the settings a
link may carry, as the pages read them from the address: Explore's groups (its ``data-group``
buttons) and options (its ``data-config``), the calculator's starting group (its preset menu, the
selected one the default). Explore's measure, view and gap panel are constants in the page's script,
not in the built HTML; they are written here, and a repository test checks them against
``site/src/scripts/explore.ts``.

The output is the same bytes for the same build: sorted keys, sorted pages, ``\\n`` line ends.
Standard library only. A build missing something the catalog needs is refused, never guessed.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

LANGS = ("en", "el")
EXPLORE = "gr/inflation-by-group/explore/"
CALCULATOR = "gr/inflation-by-group/calculator/"
# Explore's constants (site/src/scripts/explore.ts: MAX_GROUPS, DEFAULT_GROUPS, the measure, view and
# gap read from the address). Checked against the script by tests/test_pagefinder_catalog.py.
EXPLORE_FIXED = {
    "m": {"values": ["rch_a", "rch_m", "index"], "default": "rch_a"},
    "view": {"values": ["time", "parts"], "default": "time"},
    "gap": {"values": ["1", "0"], "default": "1"},
}
MAX_GROUPS = 6
DEFAULT_GROUPS = ["Q1", "Q5", "all/all"]
SUFFIX = " · TracEconomics"


class BuildError(Exception):
    """The build lacks something the catalog needs."""


class _Head(HTMLParser):
    """A page's title, description, Explore's data-config and groups, and the calculator's presets."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self.config: str | None = None
        self.groups: list[str] = []
        self.options: list[tuple[str, bool]] = []
        self._in_title = False
        self._in_preset = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta" and a.get("name") == "description":
            self.description = a.get("content", "")
        if "data-config" in a and self.config is None:
            self.config = a["data-config"]
        if "data-group" in a:
            self.groups.append(a["data-group"])
        if tag == "select" and a.get("data-role") == "preset":
            self._in_preset = True
        elif tag == "option" and self._in_preset:
            self.options.append((a.get("value", ""), "selected" in a))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        elif tag == "select":
            self._in_preset = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title += data


def page_ids(sitemap: str) -> dict[str, set[str]]:
    """Each page's ID (path without its language) and the languages it is offered in."""
    out: dict[str, set[str]] = {}
    for loc in re.findall(r"<loc>([^<]+)</loc>", sitemap):
        path = re.sub(r"^https?://[^/]+/", "", html.unescape(loc))
        lang, _, rest = path.partition("/")
        if lang not in LANGS:
            raise BuildError(f"sitemap address {loc} has no language")
        out.setdefault(rest or "/", set()).add(lang)
    return out


def read_page(dist: Path, lang: str, page: str) -> _Head:
    """The parsed page ``page`` in ``lang``."""
    file = dist / lang / ("" if page == "/" else page) / "index.html"
    if not file.is_file():
        raise BuildError(f"{file} is in the sitemap but not in the build")
    head = _Head()
    head.feed(file.read_text(encoding="utf-8"))
    return head


def title_of(head: _Head) -> str:
    title = " ".join(head.title.split())
    return title[: -len(SUFFIX)] if title.endswith(SUFFIX) else title


def build(dist: Path, data_set: str) -> dict:
    """The catalog of the build in ``dist``."""
    sitemap = dist / "sitemap.xml"
    if not sitemap.is_file():
        raise BuildError(f"no sitemap.xml in {dist}: build the site first")
    ids = page_ids(sitemap.read_text(encoding="utf-8"))
    pages: dict[str, dict] = {}
    for page, langs in sorted(ids.items()):
        if set(langs) != set(LANGS):
            raise BuildError(f"page {page} is offered in {sorted(langs)} only")
        entry: dict = {"title": {}, "description": {}}
        for lang in LANGS:
            head = read_page(dist, lang, page)
            entry["title"][lang] = title_of(head)
            entry["description"][lang] = " ".join(head.description.split())
        pages[page] = entry
    for page in (EXPLORE, CALCULATOR):
        if page not in pages:
            raise BuildError(f"the build has no {page}")

    explore = read_page(dist, "en", EXPLORE)
    if explore.config is None or not explore.groups:
        raise BuildError("Explore has no data-config or no data-group buttons")
    cfg = json.loads(explore.config)
    groups = sorted(set(explore.groups))
    for g in DEFAULT_GROUPS:
        if g not in groups:
            raise BuildError(f"Explore's default group {g} is not among its buttons")
    explore_params: dict[str, dict] = {
        "groups": {"values": groups, "default": DEFAULT_GROUPS, "max": MAX_GROUPS},
        **EXPLORE_FIXED,
    }
    for key in cfg["optionKeys"]:
        values, default = cfg["values"][key], cfg["defaults"][key]
        if default not in values:
            raise BuildError(f"Explore's default {key}={default} is not among its values")
        explore_params[key] = {"values": values, "default": default}

    calc = read_page(dist, "en", CALCULATOR)
    presets = [v for v, _ in calc.options]
    chosen = [v for v, sel in calc.options if sel]
    if not presets or len(chosen) != 1:
        raise BuildError("the calculator's preset menu is missing or has no single default")
    pages[EXPLORE]["params"] = explore_params
    pages[CALCULATOR]["params"] = {"from": {"values": presets, "default": chosen[0]}}
    return {
        "about": "Every answer a page finder may give, read from a built site by tests/pagefinder/catalog.py. Do not edit.",
        "data_set": data_set,
        "pages": pages,
    }


def dumps(catalog: dict) -> str:
    return json.dumps(catalog, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def compare(a: dict, b: dict) -> list[str]:
    """How two catalogs differ in what a finder may answer (titles and descriptions aside)."""
    out: list[str] = []
    pa, pb = set(a["pages"]), set(b["pages"])
    out += [f"page only in the first: {p}" for p in sorted(pa - pb)]
    out += [f"page only in the second: {p}" for p in sorted(pb - pa)]
    for page in sorted(pa & pb):
        x, y = a["pages"][page].get("params", {}), b["pages"][page].get("params", {})
        for key in sorted(set(x) | set(y)):
            if x.get(key) != y.get(key):
                out.append(f"{page} {key}: {x.get(key)} != {y.get(key)}")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dist", type=Path, help="a built site (site/dist)")
    ap.add_argument("--data-set", default="unknown", help="the data set the build used (site-data which)")
    ap.add_argument("--compare", type=Path, help="how this build's catalog differs from a saved one; exit 1 if it does")
    args = ap.parse_args(argv)
    try:
        catalog = build(args.dist, args.data_set)
    except BuildError as e:
        print(f"catalog: {e}", file=sys.stderr)
        return 1
    if args.compare:
        diff = compare(json.loads(args.compare.read_text(encoding="utf-8")), catalog)
        if not diff:
            print("no difference in pages or settings")
            return 0
        print("\n".join(diff))
        print(f"the page list changed: retrain ({len(diff)} differences from {args.compare.name})")
        return 1
    sys.stdout.write(dumps(catalog))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
