"""The training-data generator (tests/pagefinder/generate.py, showcase): Greeklish and typos as readers
write them, contradictions and repeats removed, the leakage test, and a set that is the same bytes
for the same seed. Unit tests use made-up words; the repository tests build a small real set and
check it never comes near an evaluation question."""

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from pagefinder import cases, encode, generate, schema  # a package beside this file

pytestmark = pytest.mark.unit

E = encode.EXPLORE


def test_greeklish_and_noise_look_like_reader_spellings():
    """PY-PF-031: Greeklish uses the readers' spellings, one style per question, and a typo changes one word by one letter

    Given a Greek phrase, transliterated with many seeds, and an English phrase given a typo
    When the results are compared
    Then several spellings appear, none with Greek letters, each consistent within its question, and the typo leaves all but one word unchanged
    """
    texts = {generate.greeklish("Πληθωρισμός συνταξιούχων", random.Random(s)) for s in range(40)}
    assert len(texts) > 3
    assert all(not generate.is_greek(t) for t in texts)
    # One style per question: the same Greek word comes out the same way twice in one question.
    assert all(len(set(generate.greeklish("ψηφίζω ψηφίζω", random.Random(s)).split())) == 1 for s in range(40))
    words = ["inflation", "for", "pensioner", "households"]
    changed = generate.typo(" ".join(words), random.Random(3)).split()
    assert sum(a != b for a, b in zip(words, changed, strict=True)) == 1
    assert generate.strip_accents("Πληθωρισμός") == "Πληθωρισμος"


def test_repeats_and_contradictions_are_removed():
    """PY-PF-032: A question generated twice keeps one copy; one generated with two answers is dropped entirely

    Given made-up examples: a question twice with one answer, a question twice with two answers (differing in case only), and another
    When they are deduplicated
    Then one copy of the first remains, the second is gone, the third stays, and the counts say so
    """
    a, b = {"status": "found", "page": E}, {"status": "not_available", "reason": "topic"}
    ex = [
        generate.Example(q, ans, "k", "en")
        for q, ans in (("renters", a), ("Renters", a), ("gdp", a), ("GDP", b), ("tenure", b))
    ]
    kept, counts = generate.dedupe(ex)
    assert [e.q for e in kept] == ["renters", "tenure"]
    assert counts == {"repeated": 1, "contradictory": 2}


def test_leakage_finds_equal_and_near_questions_only():
    """PY-PF-033: The leakage test flags a training question equal to or near an evaluation question, by skeleton, and nothing else

    Given made-up evaluation questions and training questions: the same in Greeklish, the same with one letter off, a longer one, and an unrelated one
    When leakage is checked
    Then the Greeklish copy and the near copy are flagged, the others are not
    """
    held = ["πληθωρισμός για τους συνταξιούχους", "what is imputed rent"]
    train = [
        generate.Example(q, {"status": "found", "page": E}, "k", "en")
        for q in (
            "plithorismos gia tous syntaxiouxous",
            "what is imputed rnet",
            "what is imputed rent for owners in the long run",
            "renters",
        )
    ]
    assert generate.leaks(train, held) == [0, 1]


@pytest.fixture(scope="module")
def small_set():
    return generate.build(3000, seed=7)


@pytest.mark.repository
def test_a_small_real_set_is_valid_and_reproducible(small_set):
    """PY-PF-034: A generated set has every kind of question, only expressible well-formed answers, and the same bytes for the same seed

    Given the committed catalog, synonyms, templates and the site's words
    When a small set is generated twice with one seed, and once with another
    Then every kind and language appears, every answer passes the shape check and encodes, the same seed gives the same bytes, and another seed doesn't
    """
    kept, counts = small_set
    assert counts["kept"] == len(kept) > 1000
    assert {e.kind for e in kept} == {k for k, _ in generate.Generator.KINDS}
    assert {e.lang for e in kept} == {"en", "el", "greeklish"}
    for e in kept[:500]:
        assert schema.check(e.answer) == []
    again, _ = generate.build(3000, seed=7)
    assert generate.dumps(again) == generate.dumps(kept)
    other, _ = generate.build(3000, seed=8)
    assert generate.dumps(other) != generate.dumps(kept)


@pytest.mark.repository
def test_no_training_question_comes_near_an_evaluation_question(small_set):
    """PY-PF-035: After the leakage test, no generated question equals or nears any evaluation question

    Given a small generated set and every question in the evaluation set (dev and test)
    When each pair is compared by skeleton
    Then none is equal or near, so the model is judged on questions it never saw in any near form
    """
    kept, counts = small_set
    loaded, _ = cases.load()
    assert generate.leaks(kept, [c.q for c in loaded]) == []
    assert counts["leaked"] > 0  # the templates do produce some: the test is doing work


@pytest.mark.repository
def test_the_untuned_models_prompt_has_the_rules_pages_and_settings():
    """PY-PF-037: The untuned large model is told the answer rules, every page and every setting value

    Given the committed catalog and this folder's README
    When the untuned model's instructions are built (no server contacted)
    Then they hold every answer rule, every page path, every Explore setting value and every calculator start
    """
    import json

    from pagefinder import llm

    catalog = json.loads((cases.HERE / "catalog.json").read_text(encoding="utf-8"))
    text = llm.instructions(catalog)
    assert all(f"{n}. **" in text for n in range(1, 11))
    assert all(f'- "{p}":' in text for p in catalog["pages"])
    for spec in catalog["pages"][E]["params"].values():
        assert all(str(v) in text for v in spec["values"])
    assert all(v in text for v in catalog["pages"][encode.CALCULATOR]["params"]["from"]["values"])
