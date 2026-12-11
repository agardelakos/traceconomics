"""The page finder's evaluation set (tests/pagefinder/cases.py, showcase): the validator catches every
kind of broken case, the split can't be chosen by hand and keeps pairs together, and the committed
set passes. The broken cases here are made up; the real set is only validated, never read for its
questions."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import cases  # a package beside this file

pytestmark = pytest.mark.unit

E = "gr/inflation-by-group/explore/"
CATALOG = {
    "pages": {
        "gr/": {},
        E: {
            "params": {
                "groups": {"values": ["Q1", "Q5", "all/all"], "default": ["Q1", "Q5", "all/all"], "max": 2},
                "m": {"values": ["rch_a", "rch_m"], "default": "rch_a"},
            }
        },
    }
}


def case(id_: str, **kw) -> cases.Case:
    base = {"q": f"question {id_}", "lang": "en", "type": "mft", "by": "claude", "slice": "s", "file": "s.toml"}
    base["expect"] = {"status": "found", "page": E, "params": {"groups": ["Q1"]}}
    base.update(kw)
    return cases.Case(id=id_, **base)


def test_a_good_set_has_no_problems():
    """PY-PF-008: A set of well-formed cases, with an invariance and a directional pair, passes

    Given made-up cases of every type with answers the catalog can give
    When the set is validated
    Then no problem is reported
    """
    good = [
        case("PF-0001"),
        case("PF-0002", type="inv", partner="PF-0003"),
        case("PF-0003", type="inv", partner="PF-0002", q="questoin"),
        case("PF-0004", type="dir", partner="PF-0005"),
        case(
            "PF-0005",
            type="dir",
            partner="PF-0004",
            expect={"status": "found", "page": E, "params": {"groups": ["Q1", "Q5"]}},
        ),
        case("PF-0006", expect={"status": "not_available", "reason": "topic"}),
        case("PF-0007", expect={"status": "closest", "page": "gr/", "reason": "region"}),
    ]
    assert cases.validate(good, CATALOG, set()) == []


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (case("PF-1"), "ID is not PF-NNNN"),
        (case("PF-0009", lang="fr"), "lang 'fr'"),
        (case("PF-0009", form=["shouting"]), "form ['shouting']"),
        (case("PF-0009", by="someone"), "by 'someone'"),
        (case("PF-0009", type="inv"), "need a partner"),
        (case("PF-0009", expect={"status": "found", "page": "nowhere/"}), "not in the catalog"),
        (
            case("PF-0009", expect={"status": "found", "page": E, "params": {"view": "parts"}}),
            "setting view doesn't exist",
        ),
        (case("PF-0009", expect={"status": "found", "page": E, "params": {"groups": ["Q9"]}}), "['Q9'] not among"),
        (
            case("PF-0009", expect={"status": "found", "page": E, "params": {"groups": ["Q1", "Q5", "all/all"]}}),
            "more than 2",
        ),
        (
            case("PF-0009", expect={"status": "found", "page": E, "params": {"groups": ["Q1"], "m": "rch_a"}}),
            "is the default",
        ),
        (case("PF-0009", expect={"status": "found", "page": E, "params": {"groups": ["Q1", "Q1"]}}), "a value twice"),
    ],
)
def test_each_broken_case_is_named(bad, message):
    """PY-PF-009: Each kind of broken case is reported with its ID and what is wrong

    Given one made-up case broken in one way: its ID, language, form, writer, a missing partner, a page or setting the catalog lacks, too many groups, a setting at its default, a group twice
    When it is validated
    Then the problem is reported, naming the case
    """
    found = cases.validate([bad], CATALOG, set())
    assert any(message in p and bad.id in p for p in found), found


def test_pairs_reused_ids_and_twins_are_checked():
    """PY-PF-010: Broken pairs, reused or retired IDs and repeated questions are reported

    Given cases with a missing partner, a partner that doesn't point back, an invariance pair with different answers, a directional pair with the same answer, an ID used twice, a retired ID and a question asked twice
    When they are validated
    Then each of those is reported
    """
    other = {"status": "found", "page": E, "params": {"groups": ["Q5"]}}
    found = cases.validate(
        [
            case("PF-0001", type="inv", partner="PF-0099"),
            case("PF-0002", type="inv", partner="PF-0003"),
            case("PF-0003", type="inv", partner="PF-0001", expect=other, q="b"),
            case("PF-0004", type="dir", partner="PF-0005", q="c"),
            case("PF-0005", type="dir", partner="PF-0004", q="d"),
            case("PF-0006", q="same"),
            case("PF-0006", q="Same "),
            case("PF-0007", q="e"),
        ],
        CATALOG,
        {"PF-0007"},
    )
    text = "\n".join(found)
    assert "partner PF-0099 doesn't exist" in text
    assert "PF-0002: partner PF-0003 must point back" in text
    assert "an invariance pair expects the same answer" in text
    assert "a directional pair expects a different answer" in text
    assert "ID used again" in text
    assert "PF-0007: ID is retired" in text
    assert "same question as PF-0006" in text


def test_split_is_fixed_by_the_seed_and_keeps_pairs_together():
    """PY-PF-011: A case's split comes from its ID, about a third go to dev, and both cases of a pair share one split

    Given a thousand made-up IDs and a pair whose IDs alone would fall on different sides
    When their splits are derived
    Then the same ID always gets the same split, about a third are dev, and the pair shares its lower ID's split
    """
    ids = [f"PF-{i:04d}" for i in range(1, 1001)]
    splits = [cases.split_of(i) for i in ids]
    assert splits == [cases.split_of(i) for i in ids]
    assert 0.28 < splits.count("dev") / len(ids) < 0.39
    a = next(i for i in ids if cases.split_of(i) == "dev")
    b = next(i for i in ids if cases.split_of(i) == "test" and i > a)
    pa, pb = case(a, type="inv", partner=b), case(b, type="inv", partner=a)
    assert pa.split == pb.split == "dev"


@pytest.mark.repository
def test_the_committed_set_is_valid():
    """PY-PF-012: The committed evaluation set validates against the committed catalog

    Given the cases in tests/pagefinder/cases/ and tests/pagefinder/catalog.json
    When the set is checked
    Then it loads without problems and every case is valid
    """
    loaded, problems = cases.load()
    assert loaded
    assert problems == []
    catalog = __import__("json").loads((cases.HERE / "catalog.json").read_text(encoding="utf-8"))
    assert cases.validate(loaded, catalog, cases.retired()) == []
