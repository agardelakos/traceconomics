"""Answers as an encoder's targets (tests/pagefinder/encode.py, showcase): every answer a finder may
give encodes and decodes to itself, and whatever the model outputs decodes to a well-formed answer.
On a small made-up catalog; the repository test checks the real one and the evaluation set's
expected answers (answers only, never the questions)."""

import itertools
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import cases, encode, schema  # a package beside this file

pytestmark = pytest.mark.unit

E, C, G = encode.EXPLORE, encode.CALCULATOR, encode.GROUPS_PAGE
U = encode.SAME_QUESTION + "unemployment/"
CATALOG = {
    "pages": {
        "/": {},
        "glossary/tenure/": {},
        G: {},
        U: {},
        E: {
            "params": {
                "groups": {
                    "values": ["Q1", "Q5", "all/all", "tenure/renter"],
                    "default": ["Q1", "Q5", "all/all"],
                    "max": 3,
                },
                "m": {"values": ["rch_a", "rch_m", "index"], "default": "rch_a"},
                "view": {"values": ["time", "parts"], "default": "time"},
            }
        },
        C: {"params": {"from": {"values": ["all/all", "B/Q1", "tenure/renter"], "default": "B/Q1"}}},
    }
}


def every_answer(labels: encode.Labels):
    """Every route, and on Explore every group set up to the limit with every setting value; every calculator start."""
    for status, page, reason in labels.routes:
        base = {"status": status} | ({"page": page} if page else {}) | ({"reason": reason} if reason else {})
        yield dict(base)
        if page == E:
            sets = [list(c) for n in range(1, labels.max_groups + 1) for c in itertools.combinations(labels.groups, n)]
            for groups in sets:
                if set(groups) != set(labels.default_groups):
                    yield base | {"params": {"groups": groups}}
            for key, values in labels.settings.items():
                for v in values[1:]:
                    yield base | {"params": {"groups": ["tenure/renter"], key: v}}
        if page == C:
            for s in labels.starts[1:]:
                yield base | {"params": {"from": s}}


def roundtrip(labels: encode.Labels, answer):
    t = labels.encode(answer)
    scores = [float(x) for x in t["groups"]]
    return labels.decode(t["route"], scores, t["settings"], t["from"])


def test_labels_are_read_from_the_catalog():
    """PY-PF-027: The heads' outputs come from the catalog: every page found, the stand-in pages closest, every reason, every group, setting and start

    Given a made-up catalog with Explore, the calculator, the groups page and a same-question page
    When its labels are built
    Then every page is a found route, Explore and the same-question page are closest for a region or a year, the groups page for a group, every reason is a not-available route, and each setting and start lists its default first
    """
    labels = encode.Labels.from_catalog(CATALOG)
    assert ("found", "glossary/tenure/", "") in labels.routes
    assert {
        ("closest", E, "region"),
        ("closest", E, "period"),
        ("closest", U, "region"),
        ("closest", G, "group"),
    } <= set(labels.routes)
    assert ("closest", "glossary/tenure/", "region") not in labels.routes
    assert {r for s, _, r in labels.routes if s == "not_available"} == set(schema.REASONS)
    assert labels.settings == {"m": ["rch_a", "rch_m", "index"], "view": ["time", "parts"]}
    assert labels.starts == ["B/Q1", "all/all", "tenure/renter"]
    assert labels.sizes()["groups"] == 4


def test_every_answer_encodes_and_decodes_to_itself():
    """PY-PF-028: Every answer the catalog allows survives encoding and decoding unchanged, and is well formed

    Given every route, every group set up to the limit, every setting value and every calculator start of a made-up catalog
    When each answer is encoded to targets and decoded back
    Then the decoded answer equals the original (groups as a set) and passes the answer-shape check
    """
    labels = encode.Labels.from_catalog(CATALOG)
    answers = list(every_answer(labels))
    assert len(answers) > 30
    for a in answers:
        back = roundtrip(labels, a)
        assert schema.same(a, back), (a, back)
        assert schema.check(back, set(CATALOG["pages"])) == []


def test_model_outputs_decode_to_a_well_formed_answer():
    """PY-PF-029: Whatever the heads output, the decoded answer keeps only what its page reads, within the limits

    Given outputs with too many groups on, Explore's default group set, settings and a start on routes whose page doesn't read them, and answers no head can express
    When they are decoded, or encoded
    Then groups are cut to the limit by score, the default set counts as none, other pages get no settings, and the inexpressible answers are refused
    """
    labels = encode.Labels.from_catalog(CATALOG)
    ex = labels.routes.index(("found", E, ""))
    gl = labels.routes.index(("found", "glossary/tenure/", ""))
    a = labels.decode(ex, [0.9, 0.6, 0.7, 0.95], {"m": 2, "view": 0}, 0)
    assert a == {"status": "found", "page": E, "params": {"groups": ["Q1", "all/all", "tenure/renter"], "m": "index"}}
    assert labels.decode(ex, [0.9, 0.9, 0.9, 0.1], {}, 0) == {"status": "found", "page": E}
    assert labels.decode(gl, [1, 1, 1, 1], {"m": 1}, 2) == {"status": "found", "page": "glossary/tenure/"}
    for bad in (
        {"status": "found", "page": "nowhere/"},
        {"status": "closest", "page": "glossary/tenure/", "reason": "region"},
        {"status": "found", "page": E, "params": {"groups": ["Q9"]}},
        {"status": "found", "page": E, "params": {"gap": "0"}},
    ):
        with pytest.raises(KeyError):
            labels.encode(bad)


@pytest.mark.repository
def test_every_expected_answer_is_expressible():
    """PY-PF-030: The real heads can express every expected answer in the evaluation set

    Given the committed catalog and the evaluation set's expected answers (not its questions)
    When each is encoded and decoded
    Then none is refused and each comes back unchanged, so a perfect encoder could score 100%
    """
    catalog = json.loads((cases.HERE / "catalog.json").read_text(encoding="utf-8"))
    labels = encode.Labels.from_catalog(catalog)
    loaded, _ = cases.load()
    for c in loaded:
        assert schema.same(c.expect, roundtrip(labels, c.expect)), c.id


def fits(value, s) -> bool:
    """A small JSON-schema check, enough for the answer schema: anyOf, object, array, enum, const."""
    if "anyOf" in s:
        return any(fits(value, x) for x in s["anyOf"])
    if "const" in s:
        return value == s["const"]
    if "enum" in s:
        return value in s["enum"]
    if s.get("type") == "array":
        return (
            isinstance(value, list)
            and s["minItems"] <= len(value) <= s["maxItems"]
            and all(fits(v, s["items"]) for v in value)
        )
    if s.get("type") == "object":
        props = s["properties"]
        return (
            isinstance(value, dict)
            and set(s.get("required", [])) <= set(value)
            and set(value) <= set(props)
            and all(fits(v, props[k]) for k, v in value.items())
        )
    return False


def test_the_json_schema_admits_every_answer_and_refuses_others():
    """PY-PF-036: The JSON schema for a generative model admits every answer the catalog allows and refuses impossible ones

    Given every answer of a made-up catalog, and answers with a page it lacks, a status without its page, a default setting, a found answer with a reason
    When each is checked against the schema
    Then all allowed answers fit, and none of the impossible ones does
    """
    labels = encode.Labels.from_catalog(CATALOG)
    s = encode.json_schema(labels)
    assert all(fits(a, s) for a in every_answer(labels))
    for bad in (
        {"status": "found", "page": "nowhere/"},
        {"status": "found"},
        {"status": "found", "page": E, "params": {"m": "rch_a"}},
        {"status": "found", "page": "/", "reason": "topic"},
        {"status": "closest", "page": "glossary/tenure/", "reason": "region"},
    ):
        assert not fits(bad, s), bad
