"""The page finder's answer format and its catalog (tests/pagefinder/, showcase): every answer a
finder may give is read from a built site, never typed. On a small made-up build; the real catalog
is checked against the site's own script for the settings the built HTML doesn't carry."""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import catalog, schema  # a package beside this file

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[1]

CONFIG = {
    "optionKeys": ["grouping", "spending"],
    "values": {"grouping": ["B", "A"], "spending": ["purchases", "all"]},
    "defaults": {"grouping": "B", "spending": "purchases"},
}


def page_html(title: str, body: str = "") -> str:
    return f'<!doctype html><html><head><title>{title} · TracEconomics</title><meta name="description" content="About {title}"></head><body>{body}</body></html>'


def make_build(root: Path, *, drop: str | None = None, two_defaults: bool = False) -> Path:
    """A made-up build: a home, a glossary page, Explore and the calculator, in both languages."""
    explore_body = f"<div data-config='{json.dumps(CONFIG)}'>" + "".join(
        f'<button data-group="{g}">{g}</button>' for g in ("Q1", "Q5", "all/all", "tenure/renter")
    )
    sel = " selected" if two_defaults else ""
    calc_body = f'<select data-role="preset"><option value="all/all"{sel}>All</option><option value="B/Q1" selected>Poorest</option></select>'
    pages = {
        "": page_html("Home"),
        "glossary/tenure/": page_html("Tenure"),
        "gr/inflation-by-group/explore/": page_html("Explore", explore_body),
        "gr/inflation-by-group/calculator/": page_html("Calculator", calc_body),
    }
    locs = []
    for lang in catalog.LANGS:
        for path, text in pages.items():
            if drop == f"{lang}/{path}":
                continue
            f = root / lang / path / "index.html"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text, encoding="utf-8")
            locs.append(f"<url><loc>https://example.org/{lang}/{path}</loc></url>")
    (root / "sitemap.xml").write_text("<urlset>" + "".join(locs) + "</urlset>", encoding="utf-8")
    return root


def test_catalog_reads_pages_and_settings_from_a_build(tmp_path):
    """PY-PF-001: The catalog lists every sitemap page by its path without language, with Explore's and the calculator's settings

    Given a made-up build with a home, a glossary page, Explore and the calculator in English and Greek
    When the catalog is built from it
    Then every page appears once, by its path without the language, the language home as "/"
    And each page carries its title in both languages without the site's name
    And Explore's groups come from its buttons and its options from its config, with their defaults
    And the calculator's starting groups come from its preset menu, the selected one the default
    """
    cat = catalog.build(make_build(tmp_path), "made-up")
    pages = cat["pages"]
    assert sorted(pages) == ["/", "glossary/tenure/", catalog.CALCULATOR, catalog.EXPLORE]
    assert pages["glossary/tenure/"]["title"] == {"en": "Tenure", "el": "Tenure"}
    ex = pages[catalog.EXPLORE]["params"]
    assert ex["groups"]["values"] == ["Q1", "Q5", "all/all", "tenure/renter"]
    assert ex["groups"]["max"] == 6
    assert ex["spending"] == {"values": ["purchases", "all"], "default": "purchases"}
    assert ex["m"]["default"] == "rch_a"
    assert pages[catalog.CALCULATOR]["params"]["from"] == {"values": ["all/all", "B/Q1"], "default": "B/Q1"}
    assert cat["data_set"] == "made-up"


def test_catalog_is_the_same_bytes_for_the_same_build(tmp_path):
    """PY-PF-002: Building the catalog twice from one build gives the same text

    Given a made-up build
    When its catalog is built and written twice
    Then both texts are identical, end with a newline and keep Greek letters as they are
    """
    build = make_build(tmp_path)
    a, b = catalog.dumps(catalog.build(build, "x")), catalog.dumps(catalog.build(build, "x"))
    assert a == b
    assert a.endswith("}\n")
    assert "\\u" not in catalog.dumps({"t": "Καθεστώς"})


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"drop": "el/glossary/tenure/"}, "offered in ['en'] only"),
        ({"two_defaults": True}, "no single default"),
    ],
)
def test_catalog_refuses_an_incomplete_build(tmp_path, kwargs, message):
    """PY-PF-003: A build missing a language of a page, or with an unclear default, is refused

    Given a made-up build with a page missing in Greek, or a calculator menu with two selected starts
    When the catalog is built from it
    Then it stops with an error naming the problem, instead of guessing
    """
    with pytest.raises(catalog.BuildError, match=re.escape(message)):
        catalog.build(make_build(tmp_path, **kwargs), "x")


def test_compare_names_settings_that_differ(tmp_path):
    """PY-PF-004: Comparing two catalogs lists added pages and changed settings, not titles

    Given two catalogs of the same build, one with a page added, a setting's values changed and a title changed
    When they are compared
    Then the added page and the changed setting are listed, and the title change is not
    """
    a = catalog.build(make_build(tmp_path), "x")
    b = json.loads(json.dumps(a))
    b["pages"]["about/"] = {"title": {}, "description": {}}
    b["pages"][catalog.EXPLORE]["params"]["spending"]["values"] = ["purchases"]
    b["pages"]["/"]["title"]["en"] = "Another"
    diff = catalog.compare(a, b)
    assert diff == [
        "page only in the second: about/",
        f"{catalog.EXPLORE} spending: {a['pages'][catalog.EXPLORE]['params']['spending']} != {b['pages'][catalog.EXPLORE]['params']['spending']}",
    ]


def test_the_page_list_check_fails_on_a_removed_page(tmp_path, capsys):
    """PY-PF-050: The page-list check passes on the build its catalog came from and fails, saying to retrain, when a page is gone

    Given a catalog saved from a made-up build, and a second build of the same site without its glossary page
    When catalog.py --compare checks each build against the saved catalog
    Then the first exits 0 with no difference; the second exits 1, names the page as only in the saved catalog, and says the page list changed and the finder needs retraining
    """
    saved = tmp_path / "catalog.json"
    saved.write_text(catalog.dumps(catalog.build(make_build(tmp_path / "a"), "x")), encoding="utf-8")
    assert catalog.main([str(tmp_path / "a"), "--compare", str(saved)]) == 0
    assert "no difference in pages or settings" in capsys.readouterr().out
    build = make_build(tmp_path / "b")
    sitemap = build / "sitemap.xml"
    sitemap.write_text(
        re.sub(r"<url><loc>[^<]*/glossary/tenure/</loc></url>", "", sitemap.read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    assert catalog.main([str(build), "--compare", str(saved)]) == 1
    out = capsys.readouterr().out
    assert "page only in the first: glossary/tenure/" in out
    assert "the page list changed: retrain (1 differences from catalog.json)" in out


@pytest.mark.repository
def test_explore_constants_match_the_page_script():
    """PY-PF-005: The catalog's fixed Explore settings are the ones the page's script reads

    Given the site's Explore script
    When its group limit, default groups, measures and view are read from the source
    Then they equal the catalog's constants, so a change to the page can't leave the catalog behind silently
    """
    src = (ROOT / "site/src/scripts/explore.ts").read_text(encoding="utf-8")
    assert re.search(r"const MAX_GROUPS = (\d+);", src).group(1) == str(catalog.MAX_GROUPS)
    defaults = re.search(r"const DEFAULT_GROUPS = \[([^\]]*)\]", src).group(1)
    assert re.findall(r'"([^"]+)"', defaults) == catalog.DEFAULT_GROUPS
    measures = re.search(r'\[("rch_a", "rch_m", "index")\]\.includes\(params\.get\("m"\)', src).group(1)
    assert re.findall(r'"([^"]+)"', measures) == catalog.EXPLORE_FIXED["m"]["values"]
    assert 'params.get("view") === "parts" ? "parts" : "time"' in src
    assert 'params.get("gap") !== "0"' in src


def test_answer_shapes_are_checked():
    """PY-PF-006: An answer's shape is checked: statuses, pages from the catalog, reasons from the list, settings' types

    Given answers of every status, well and badly formed
    When each is checked against a set of pages
    Then the well-formed ones pass and each badly formed one names its problem
    """
    pages = {"gr/", catalog.EXPLORE}
    assert schema.check({"status": "found", "page": catalog.EXPLORE, "params": {"groups": ["Q1"]}}, pages) == []
    assert schema.check({"status": "closest", "page": "gr/", "reason": "region"}, pages) == []
    assert schema.check({"status": "not_available", "reason": "topic"}, pages) == []
    assert schema.check({"status": "found", "page": "nowhere/"}, pages) == ["page 'nowhere/' is not in the catalog"]
    assert schema.check({"status": "found", "page": "gr/", "reason": "topic"}, pages) == ["found gives no reason"]
    assert schema.check({"status": "not_available", "reason": "made-up"}) == [
        "not_available needs a reason from the list, not 'made-up'"
    ]
    assert schema.check({"status": "not_available", "page": "gr/", "reason": "topic"}) == [
        "not_available names no page"
    ]
    assert schema.check({"status": "maybe"}) == ["status 'maybe' is not one of found, closest, not_available"]
    assert schema.check({"status": "found", "page": "gr/", "params": {"groups": "Q1", "m": ["x"]}}) == [
        "groups must be a non-empty list of strings",
        "m must be a string",
    ]
    assert schema.check([]) == ["not an object"]


def test_answers_compare_groups_as_sets():
    """PY-PF-007: Two answers are the same when only the order of their groups differs, and not otherwise

    Given answers that differ in group order, in a group, in a setting, in status or in reason
    When they are compared
    Then only the group order is ignored
    """
    a = {"status": "found", "page": "x/", "params": {"groups": ["Q1", "Q5"], "m": "index"}}
    assert schema.same(a, {"status": "found", "page": "x/", "params": {"groups": ["Q5", "Q1"], "m": "index"}})
    assert not schema.same(a, {"status": "found", "page": "x/", "params": {"groups": ["Q1"], "m": "index"}})
    assert not schema.same(a, {"status": "found", "page": "x/", "params": {"groups": ["Q1", "Q5"]}})
    assert not schema.same(
        {"status": "closest", "page": "gr/", "reason": "region"},
        {"status": "closest", "page": "gr/", "reason": "country"},
    )
    assert not schema.same(
        {"status": "not_available", "reason": "topic"}, {"status": "closest", "page": "gr/", "reason": "topic"}
    )
