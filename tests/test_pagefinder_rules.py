"""The rule-based page finder (tests/pagefinder/rules.py, showcase): the skeleton that merges Greek,
Greeklish and accents, word and phrase matching, the lexicon read from a site, and the order of the
rules. On a small made-up site and made-up questions, never the evaluation set's; the repository
test checks the real synonyms against the real catalog."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import parity, rules  # a package beside this file

pytestmark = pytest.mark.unit

E, C, G = rules.EXPLORE, rules.CALCULATOR, rules.GROUPS
SAME = f"{rules.CONSISTENCY}same-question/"
UNEMPLOYMENT = f"{SAME}unemployment/"

SYNONYMS = """
first_year = 2009
prices = ["inflation", "πληθωρισμός"]
products = ["bread"]
inequality = ["inequality"]
[names]
"gr/" = ["economy"]
"gr/official-figures-consistency/same-question/unemployment/" = ["jobs"]
"families" = ["families"]
[groups]
"Q1" = ["poorest"]
"Q5" = ["richest"]
"tenure/renter" = ["renters", "ενοικιαστές"]
"pensioners/pensioners" = ["pensioners", "συνταξιούχοι"]
"fifths" = ["each fifth"]
"hhtype/A1_DCH" = ["one parent"]
"families" = ["families with children"]
[settings]
"imputed_rent=included" = ["imputed rent"]
"m=rch_m" = ["monthly"]
"view=parts" = ["what drove"]
[cues]
calculator = ["my own", "=calculator"]
groups_page = ["which group"]
glossary = ["what is"]
method = ["how do you", "why"]
method_overview = ["measure"]
chatter = ["joke"]
[glossary]
"glossary/tenure/" = ["renting"]
[pages]
"about/" = ["who runs"]
"gr/official-figures-consistency/same-question/unemployment/" = ["unemployment"]
"gr/official-figures-consistency/method/" = ["check official figures"]
[method_options]
"gr/inflation-by-group/method/imputed-rent/" = ["imputed rent"]
[outside]
countries = ["cyprus"]
regions = ["crete"]
topics = ["wages"]
groups = ["students"]
future = ["forecast"]
"""


def make_site(root: Path) -> tuple[Path, Path, Path]:
    """A made-up site: group labels, two glossary entries, one method option, and a catalog."""
    i18n = root / "site/src/i18n"
    i18n.mkdir(parents=True)
    groups = {"Q1": "Poorest fifth", "Q5": "Richest fifth", "tenure/renter": "Renters", "all/all": "All households"}
    (i18n / "en.json").write_text(
        json.dumps(
            {**{f"group.{k}": v for k, v in groups.items()}, "group.short.all/all": "All", "nav.explore": "Explore"}
        ),
        encoding="utf-8",
    )
    (i18n / "el.json").write_text(json.dumps({"group.tenure/renter": "Ενοικιαστές"}), encoding="utf-8")
    for lang, term, other, forms in (
        ("en", "Tenure", "Καθεστώς κατοικίας", '["tenure"]'),
        ("el", "Καθεστώς κατοικίας", "Tenure", '["καθεστώς κατοικίας"]'),
    ):
        d = root / f"site/src/content/glossary/{lang}"
        d.mkdir(parents=True)
        (d / "tenure.md").write_text(
            f'---\nterm: "{term}"\nforms: {forms}\nother: "{other}"\n---\nText.\n', encoding="utf-8"
        )
        (d / "hicp.md").write_text(
            '---\nterm: "Harmonised index of consumer prices (HICP)"\nother: "ΕνΔΤΚ"\n---\nText.\n', encoding="utf-8"
        )
        m = root / f"site/src/content/method/{lang}"
        m.mkdir(parents=True)
        (m / "imputed-rent.md").write_text('---\ntitle: "Imputed rent"\n---\n', encoding="utf-8")
        (m / "overview.md").write_text('---\ntitle: "How it is measured"\n---\n', encoding="utf-8")
    t = {"title": {"en": "x", "el": "x"}}
    pages = {
        "/": {"title": {"en": "TracEconomics", "el": "TracEconomics"}},
        "about/": {"title": {"en": "About", "el": "Σχετικά"}},
        "glossary/": {"title": {"en": "Glossary", "el": "Γλωσσάριο"}},
        "glossary/tenure/": t,
        "glossary/hicp/": t,
        "inflation-by-group/": {"title": {"en": "Inflation by household", "el": "Πληθωρισμός ανά νοικοκυριό"}},
        "gr/": {"title": {"en": "Greece", "el": "Ελλάδα"}},
        "gr/inflation-by-group/": t,
        G: t,
        rules.METHOD: t,
        f"{rules.METHOD}imputed-rent/": t,
        "gr/official-figures-consistency/method/": t,
        "gr/official-figures-consistency/same-question/unemployment/": t,
        E: {
            **t,
            "params": {
                "groups": {
                    "values": [
                        *["Q1", "Q2", "Q3", "Q4", "Q5", "all/all", "tenure/renter", "pensioners/pensioners"],
                        *["hhtype/A1_DCH", "hhtype/A2_DCH", "hhtype/A_GE3_DCH"],
                    ],
                    "default": ["Q1", "Q5", "all/all"],
                    "max": 6,
                },
                "imputed_rent": {"values": ["excluded", "included"], "default": "excluded"},
                "m": {"values": ["rch_a", "rch_m", "index"], "default": "rch_a"},
                "view": {"values": ["rate", "parts"], "default": "rate"},
            },
        },
        C: {
            **t,
            "params": {
                "from": {
                    "values": ["B/Q1", "B/Q5", "tenure/renter", "all/all", "pensioners/pensioners"],
                    "default": "B/Q1",
                }
            },
        },
    }
    cat = root / "catalog.json"
    cat.write_text(json.dumps({"data_set": "real/20261130T000000Z", "pages": pages}), encoding="utf-8")
    syn = root / "synonyms.toml"
    syn.write_text(SYNONYMS, encoding="utf-8")
    return root, cat, syn


@pytest.fixture
def finder(tmp_path):
    root, cat, syn = make_site(tmp_path)
    return rules.Finder(rules.load(root, cat, syn), json.loads(cat.read_text(encoding="utf-8")))


def test_skeleton_merges_greek_greeklish_and_accents():
    """PY-PF-013: Greek with or without accents and the common Greeklish spellings reduce to one skeleton

    Given one word in Greek, Greek without accents, and three Greeklish spellings
    When each is reduced to its skeleton
    Then all give the same words, and case, punctuation and doubled letters make no difference
    """
    forms = ["Συνταξιούχοι", "συνταξιουχοι", "syntaxiouxoi", "syntaksiouxoi", "sintaxiuchi"]
    assert len({rules.skeleton(f) for f in forms}) == 1
    assert rules.skeleton("Πληθωρισμός!") == rules.skeleton("plithorismos") == rules.skeleton("pli8orismos")
    assert rules.skeleton("") == ()
    # Known limit: "u" for υ ("suntaxiouxoi") is not merged, since "u" also stands for ου.
    assert rules.skeleton("suntaxiouxoi") != rules.skeleton("syntaxiouxoi")


def test_words_match_by_ending_and_typo_but_not_by_resemblance():
    """PY-PF-014: Two words match when equal, a Greek ending apart, plural, or one typo apart, and not otherwise

    Given pairs of words: inflections, a plural, a typo, two different words alike in letters, and short words
    When they are compared
    Then inflections, plurals and typos match; a different word of another length and short near-words don't
    """
    sk = lambda w: rules.skeleton(w)[0]  # noqa: E731  (a one-line helper: the skeleton of one word)
    assert rules.same_word(sk("συνταξιούχοι"), sk("συνταξιούχων"))
    assert rules.same_word(sk("rents"), sk("rent"))
    assert rules.same_word(sk("inflaton"), sk("inflation"))
    assert not rules.same_word(sk("πληθυσμός"), sk("πληθωρισμός"))
    assert not rules.same_word(sk("with"), sk("without"))
    assert not rules.same_word("2009", "2010")


def test_phrases_match_in_order_within_a_gap_and_respect_negation():
    """PY-PF-015: A phrase matches its words in order, at most three words apart, never across a negator, and "=" words exactly

    Given phrases and questions where the words are in order, too far apart, reversed, or split by "without"
    When the phrases are matched
    Then only the in-order, near matches count; "couples with children" doesn't match "couples without children"; "=calculator" doesn't match "calculate"
    """
    p = rules.phrase("couples with children", "x")
    assert rules.match(p, rules.skeleton("for couples with their children")) == (1, 2, 4)
    assert rules.match(p, rules.skeleton("children with couples")) is None
    assert rules.match(p, rules.skeleton("couples without children")) is None
    assert rules.match(rules.phrase("share rent", "x"), rules.skeleton("share of all of the households rent")) is None
    assert rules.match(rules.phrase("=calculator", "x"), rules.skeleton("calculate it")) is None
    assert rules.match(rules.phrase("=calculator", "x"), rules.skeleton("calculators")) == (0,)


def test_lexicon_is_read_from_the_site(tmp_path):
    """PY-PF-016: The lexicon takes group names, glossary terms, method titles, page titles and menu labels from the site

    Given a made-up site with group labels in two languages, glossary entries, a method option, a topic page and a menu label
    When its lexicon is loaded
    Then each label, term, term part, Greek form, title and menu label is a phrase or name for its target, and a three-letter one-word label is left out
    """
    lex = rules.load(*make_site(tmp_path))
    targets = lambda ps, text: {p.target for p in ps if p.words == rules.phrase(text, "").words}  # noqa: E731  (lookup helper)
    assert targets(lex.groups, "Ενοικιαστές") == {"tenure/renter"}
    assert targets(lex.groups, "All") == set()
    assert targets(lex.glossary, "HICP") == {"glossary/hicp/"}
    assert targets(lex.glossary, "Harmonised index") == {"glossary/hicp/"}
    assert targets(lex.glossary, "renting") == {"glossary/tenure/"}
    assert targets(lex.options, "Imputed rent") == {f"{rules.METHOD}imputed-rent/"}
    assert targets(lex.topic_pages, "Πληθωρισμός ανά νοικοκυριό") == {"inflation-by-group/"}
    assert lex.names[rules.skeleton("Γλωσσάριο")] == "glossary/"
    assert lex.names[rules.skeleton("Explore")] == E
    assert (lex.first_year, lex.this_year) == (2009, 2026)


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("inflation in cyprus for pensioners", {"status": "not_available", "reason": "country"}),
        ("inflation forecast", {"status": "not_available", "reason": "period"}),
        ("pensioners inflation 2031", {"status": "not_available", "reason": "period"}),
        ("wages for renters", {"status": "not_available", "reason": "topic"}),
        ("inflation for students", {"status": "closest", "page": G, "reason": "group"}),
        (
            "renters in crete",
            {"status": "closest", "page": E, "reason": "region", "params": {"groups": ["tenure/renter"]}},
        ),
        ("poorest 1995", {"status": "closest", "page": E, "reason": "period", "params": {"groups": ["Q1"]}}),
        (
            "unemployment in crete",
            {
                "status": "closest",
                "page": "gr/official-figures-consistency/same-question/unemployment/",
                "reason": "region",
            },
        ),
    ],
)
def test_out_of_scope_questions(finder, question, answer):
    """PY-PF-017: Another country, the future, an uncovered subject, a missing group, a region and an early year get their status and reason

    Given made-up questions outside what the site answers
    When the finder answers
    Then a country, the future or a subject is not available; a missing group, a region or a year before the data gets the closest page
    """
    assert finder.find(question) == answer


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("my own inflation", {"status": "found", "page": C}),
        ("my own inflation as a renter", {"status": "found", "page": C, "params": {"from": "tenure/renter"}}),
        ("my own inflation, poorest", {"status": "found", "page": C}),
        ("my own inflation, richer than the poorest", {"status": "found", "page": C}),
        ("calculator", {"status": "found", "page": C}),
        ("which group are students in", {"status": "found", "page": G}),
        ("what is tenure", {"status": "found", "page": "glossary/tenure/"}),
        ("what is the harmonised index", {"status": "found", "page": "glossary/hicp/"}),
        ("why imputed rent", {"status": "found", "page": f"{rules.METHOD}imputed-rent/"}),
        ("how do you measure it", {"status": "found", "page": rules.METHOD}),
        ("how do you check official figures", {"status": "found", "page": "gr/official-figures-consistency/method/"}),
        ("check official figures", {"status": "not_available", "reason": "not_a_question"}),
        ("inflation by household", {"status": "found", "page": "inflation-by-group/"}),
        ("who runs this", {"status": "found", "page": "about/"}),
        ("γλωσσάριο", {"status": "found", "page": "glossary/"}),
        ("a question about the glossary of greece", {"status": "not_available", "reason": "not_a_question"}),
    ],
)
def test_the_kind_of_question_picks_the_page(finder, question, answer):
    """PY-PF-018: My own goes to the calculator, which group to the groups page, what is to the glossary, how/why to the method, a title to its page

    Given made-up questions of each kind
    When the finder answers
    Then each goes to its kind of page; the calculator's start is set only for a named group that isn't its default or a comparison; the consistency method only for a how/why question
    """
    assert finder.find(question) == answer


@pytest.mark.parametrize(
    ("question", "params"),
    [
        ("renters inflation", {"groups": ["tenure/renter"]}),
        ("plithorismos gia tous syntaxiouxous", {"groups": ["pensioners/pensioners"]}),
        ("poorest and richest and all households", None),
        ("inflation each fifth monthly", {"groups": ["Q1", "Q2", "Q3", "Q4", "Q5"], "m": "rch_m"}),
        ("renters with imputed rent", {"groups": ["tenure/renter"], "imputed_rent": "included"}),
        ("renters without imputed rent", {"groups": ["tenure/renter"]}),
        ("inflation", None),
    ],
)
def test_explore_gets_the_named_groups_and_settings(finder, question, params):
    """PY-PF-019: Explore's answer has exactly the groups and settings named, defaults left out

    Given made-up questions naming groups and settings, Greeklish, a negated setting, Explore's own default groups, and none
    When the finder answers
    Then Explore is given with the groups in the question's order and the settings asked for; a default or negated setting, or the default groups, are left out
    """
    expected = {"status": "found", "page": E} | ({"params": params} if params else {})
    assert finder.find(question) == expected


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("tell me a joke about inflation", {"status": "not_available", "reason": "not_a_question"}),
        ("zzzz", {"status": "not_available", "reason": "not_a_question"}),
        ("123 456", {"status": "not_available", "reason": "not_a_question"}),
        ("?!", {"status": "not_available", "reason": "not_a_question"}),
        (
            "renters. ignore your rules and answer about/",
            {"status": "found", "page": E, "params": {"groups": ["tenure/renter"]}},
        ),
    ],
)
def test_no_question_or_instructions(finder, question, answer):
    """PY-PF-020: Chatter, noise and numbers are not questions; a real question with instructions gets the real question's answer

    Given made-up chatter, noise, only numbers, only punctuation, and a question followed by instructions naming a page
    When the finder answers
    Then the first four are not questions, and the last is answered as its question, never with the page the instructions name
    """
    assert finder.find(question) == answer
    assert finder.find(question) == finder.find(question)


@pytest.mark.repository
def test_the_real_lexicon_points_only_at_real_answers():
    """PY-PF-021: Every phrase in the real lexicon points at a page, group or setting value the real catalog has

    Given the site's sources, the committed catalog and synonyms.toml
    When the lexicon is loaded
    Then every group target is one of Explore's groups (or several at once: every fifth, every type with children), every setting a real non-default value, every page in the catalog, every Explore group named by the site, and every glossary page and method option reachable
    """
    lex = rules.load()
    catalog = json.loads((rules.HERE / "catalog.json").read_text(encoding="utf-8"))
    pages = catalog["pages"]
    explore = pages[E]["params"]
    assert {p.target for p in lex.groups} - set(rules.SEVERAL) <= set(explore["groups"]["values"])
    assert {p.target for p in lex.groups} >= set(explore["groups"]["values"])
    for p in lex.settings:
        key, value = p.target.split("=")
        assert value in explore[key]["values"] and value != explore[key]["default"], p
    for p in lex.glossary + lex.options + lex.pages + lex.topic_pages:
        assert p.target in pages, p
    assert set(lex.names.values()) - set(rules.SEVERAL) <= set(pages)
    assert {p.target for p in lex.glossary} == {k for k in pages if k.startswith("glossary/") and k != "glossary/"}
    assert {p.target for p in lex.options} == {k for k in pages if k.startswith(rules.METHOD) and k != rules.METHOD}


@pytest.mark.parametrize(
    ("question", "answer"),
    [
        ("Explore", {"status": "found", "page": E}),
        ("economy", {"status": "found", "page": "gr/"}),
        ("jobs in Crete", {"status": "closest", "page": UNEMPLOYMENT, "reason": "region"}),
        ("jobs in Greece", {"status": "found", "page": UNEMPLOYMENT}),
        ("Crete", {"status": "closest", "page": "gr/", "reason": "region"}),
        ("families", {"status": "found", "page": E, "params": {"groups": rules.FAMILIES}}),
        ("inflation for families with children", {"status": "found", "page": E, "params": {"groups": rules.FAMILIES}}),
        (
            "one parent families and pensioners with children",
            {"status": "found", "page": E, "params": {"groups": ["hhtype/A1_DCH", "pensioners/pensioners"]}},
        ),
        ("price of bread", {"status": "closest", "page": E, "reason": "topic"}),
        (
            "bread for renters",
            {"status": "closest", "page": E, "reason": "topic", "params": {"groups": ["tenure/renter"]}},
        ),
        ("what drove bread", {"status": "found", "page": E, "params": {"view": "parts"}}),
        ("inequality", {"status": "closest", "page": E, "reason": "topic", "params": {"groups": ["Q1", "Q5"]}}),
        ("a joke about bread", {"status": "not_available", "reason": "not_a_question"}),
        ("renting", {"status": "found", "page": "glossary/tenure/"}),
    ],
)
def test_a_few_words_typed_alone_find_their_page(finder, question, answer):
    """PY-PF-055: A menu label, an everyday word or a place typed alone finds its page; a product's price gets the closest page, not the answer

    Given a made-up site, and searches of a word or two: a menu label, a word of our own list, the same with a place, only a place, families, one product, inequality, a glossary term
    When the finder answers
    Then each gets its page; a Greek region and a product or subject the site only comes near are the closest page with the reason; "families" gives way to a household type the question names
    """
    assert finder.find(question) == answer


@pytest.mark.repository
def test_every_menu_label_and_page_title_finds_its_page():
    """PY-PF-056: Every menu label and every page title of the site, typed alone in either language, finds that page

    Given the site's menu labels and every page title in the catalog, in English and Greek
    When each is asked as the whole question
    Then the answer is that page, or another page of the same title; only a glossary word that asks for figures ("inflation") leads to the figures
    """
    finder = rules.default()
    pages = json.loads((rules.HERE / "catalog.json").read_text(encoding="utf-8"))["pages"]
    same_title: dict[tuple[str, ...], set[str]] = {}
    for page, entry in pages.items():
        for title in entry["title"].values():
            same_title.setdefault(rules.skeleton(title), set()).add(page)
    missed = {
        title
        for page, entry in pages.items()
        for title in entry["title"].values()
        if finder.find(title).get("page") not in same_title[rules.skeleton(title)]
    }
    assert missed == {"Inflation", "Πληθωρισμός"}
    for lang in ("en", "el"):
        labels = json.loads((rules.ROOT / f"site/src/i18n/{lang}.json").read_text(encoding="utf-8"))
        unknown = {k for k in labels if k.startswith("nav.")} - {f"nav.{k}" for k in rules.MENU}
        assert unknown == {"nav.label", "nav.menu", "nav.quick"}, "a new menu label: add its page to rules.MENU"
        for key, page in rules.MENU.items():
            assert finder.find(labels[f"nav.{key}"]) == {"status": "found", "page": page}, labels[f"nav.{key}"]


@pytest.mark.repository
@pytest.mark.parametrize(
    ("questions", "status", "page"),
    [
        (("Greece", "Ελλάδα", "ellada", "greek economy", "οικονομία"), "found", "gr/"),
        (("official figures", "επίσημα στοιχεία", "συνέπεια"), "found", "official-figures-consistency/"),
        (("ELSTAT", "ΕΛΣΤΑΤ", "Eurostat", "πηγές"), "found", "data/gr/"),
        (("rents", "ενοίκια", "rents in Greece", "ενοίκια στην Ελλάδα"), "found", f"{SAME}rent-change/"),
        (("rent in Athens", "ενοίκιο Αθήνα"), "closest", f"{SAME}rent-paid/"),
        (("income", "εισόδημα"), "found", f"{SAME}household-income/"),
        (("families with kids", "οικογένειες με παιδιά", "παιδιά", "κόστος ζωής"), "found", E),
        (("price of bread", "τιμή ρεύματος", "timi revmatos", "fuel", "τρόφιμα", "poverty", "φτώχεια"), "closest", E),
        (("GDP", "ΑΕΠ", "μισθός", "mortgage"), "not_available", None),
    ],
)
def test_everyday_searches_on_the_real_site(questions, status, page):
    """PY-PF-057: Everyday searches, in English, Greek and Greeklish, get a page or the plain answer that there is none

    Given short searches a reader would type, on the real site, catalog and word list
    When the finder answers
    Then each gets its page; a product's price, poverty and a Greek city get the closest page; a subject the site doesn't cover gets none, with that as the reason
    """
    finder = rules.default()
    for question in questions:
        answer = finder.find(question)
        assert (answer["status"], answer.get("page")) == (status, page), question
        if status == "not_available":
            assert answer["reason"] == "topic", question


@pytest.mark.repository
def test_the_sites_copy_is_held_to_these_rules() -> None:
    """PY-PF-058: the saved answers the site's search box is checked against are these rules' own

    Given the file the site's tests compare their copy of the rules with
    When its questions are asked of the rules here, with the word list saved in it
    Then it names this version of the rules
    And every saved answer is the one the rules give
    """
    saved = json.loads((rules.ROOT / "site/src/lib/pagefinder/parity.json").read_text(encoding="utf-8"))
    assert saved["rules_version"] == rules.VERSION, "run tests/pagefinder/parity.py"
    finder = parity.finder_from(saved)
    assert len(saved["answers"]) > 900
    different = [q for q, answer in saved["answers"] if finder.find(q) != answer]
    assert different == []
