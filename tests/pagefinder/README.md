# Page finder (testing showcase)

This folder is part of the maintainer's testing showcase: contributors never need to touch it, and
nothing here is a required check or a release step.

The page finder reads a reader's question ("inflation for pensioners", «πόσο ακρίβυνε η ζωή για
τους ενοικιαστές») and answers with the page of this site that answers it, with that page's
settings, or says the site doesn't have it. It never writes a URL or a number: it picks from a
closed list, and code builds the link. This folder holds what any page finder is judged by, before
any model exists, and the first finder: rules, no model.

| File | What it is |
|---|---|
| `schema.py` | The answer format every finder uses (`found`, `closest`, `not_available`) |
| `catalog.py`, `catalog.json` | Every answer a finder may give, read from a built site (never typed) |
| `cases.py`, `cases/*.toml` | The evaluation set: hand-written questions, each with its one right answer |
| `rules.py`, `synonyms.toml` | The rule-based finder: the baseline, no model; words read from the site, only the rest in `synonyms.toml` |
| `parity.py` | Saves the rules' word list and answers for the site's search box, whose TypeScript copy of the rules must give the same (`site/src/lib/pagefinder/`). Run it again when the rules change |
| `run.py`, `results/` | Runs a finder over one split and saves every answer; runs on `test` are logged in `results/test-log.jsonl` |
| `score.py` | Accuracy with 95% Wilson intervals per slice, test type, language, form and writer; pair consistency; a status table; with `--against`, two finders compared question by question (McNemar's exact test) |
| `cascade.py` | Two finders' saved runs combined: the first's refusals, the second's other answers |
| `gate.py` | The showcase's regression gate: a run must score no worse than its recorded CPU reference, overall and in every slice |
| `same.py` | Two machines' runs compared file by file, the run date aside: the x86 and Arm answers must be the same bytes |
| `tables.py`, `ml_test_score.toml` | The results as the wiki's page finder page shows them, made from the saved runs; the ML Test Score, test by test with its reasons |
| `cpu/` | The packages to run the Qwen finder on a CPU (`requirements.txt`, hashed) and the SHA-256 of every asset of its weights' release `pagefinder-qwen-v2` |
| `encode.py` | Answers as a classifier's targets and back; the answer schema for generative models |
| `generate.py`, `templates.toml` | The training questions: templates filled with the site's words, deduplicated, with the leakage test |
| `llm.py` | The untuned baseline: a large local model told the rules and the page list |
| `train/` | Training the two models in AMD's PyTorch image ([train/README.md](train/README.md)); their model cards |

```sh
python -I tests/pagefinder/catalog.py site/dist --data-set real/<release-id> > tests/pagefinder/catalog.json
python -I tests/pagefinder/cases.py --check
python -I tests/pagefinder/rules.py "inflation for pensioners"          # one answer
python -I tests/pagefinder/run.py --split dev                            # then score.py on the result
python -I tests/pagefinder/score.py tests/pagefinder/results/<date>-rules-dev.json
```

## How the evaluation set is built

- **Written by hand, never generated.** One writer (Claude, an AI assistant) wrote every question,
  one at a time, in deliberately different styles: search-box fragments, full questions, Greek with
  and without accents, Greeklish in its common spellings, typos, mixed languages. The maintainer
  reviewed every case; a case they rewrote says `by = "owner-edited"`. One writer is a limitation:
  results are reported per writer, and real readers' questions are the true check, when there are
  any.
- **Organised as CheckList** (Ribeiro et al., ACL 2020): capabilities (the slices: one file each)
  crossed with test types: *minimum functionality* (`mft`: one question, one right answer),
  *invariance* (`inv`: a pair that must get the same answer, such as a typo or Greeklish version),
  *directional* (`dir`: a pair whose answers must differ in one known way, such as adding a group).
- **Dev and test.** A finder is tuned on `dev` only; `test` is sealed and scored only at a review
  gate, and every scoring is logged. Each case's split comes from its ID and a seed fixed before the
  first case was written (`cases.py`), never chosen by hand.
- **No real person, no personal data** in any question.

## Answer rules: how the one right answer is decided

Every case has exactly one right answer. A question that two answers would fit equally is rewritten
or left out.

1. **Numbers for named groups → Explore** (`gr/inflation-by-group/explore/`) with exactly the
   groups named (`groups`, order free). "Rich and poor" names the richest and poorest fifths.
2. **A choice of method in the question → Explore with that setting**: imputed rent included,
   the harmonised index (HICP) as price source, all spending (not only purchases), another income
   ranking or weights rule, the monthly rate (`m = rch_m`) or the index level (`m = index`), what
   made up the rate (`view = parts`). A setting at its default is left out.
3. **"My own" inflation, or changing the spending shares → the calculator**, with `from` set only
   when the question names a starting group.
4. **Which group a household is in, or who counts as what → the groups page**
   (`gr/inflation-by-group/groups/`).
5. **"What is / what does … mean" → the glossary entry.** **"How do you measure / handle / why …"
   → the method**: the option's page when one option is named, the method overview otherwise.
6. **Whether official figures add up, or why sources disagree → the consistency topic**: the
   matching check or "same question" page when one is named or clearly meant, the topic page
   otherwise.
7. **About the site, the data files, the topics or countries → those pages.** A question that
   names only a topic, with nothing to look up in it ("consistency of official figures"), goes to
   the topic's own page (`official-figures-consistency/`), which lists its countries, never to one
   country's page, so the answer stays right when a country is added.
8. **Out of scope:**
   - a subject the site doesn't cover → `not_available`, reason `topic`;
   - the price of one product or service ("price of bread"), or inequality → `closest`, reason
     `topic`: Explore, or Explore with the poorest and richest fifths. Never `found`: overall
     inflation isn't the price of bread;
   - a Greek region or city → `closest`, the page that answers it for Greece as a whole, with its
     settings, reason `region`;
   - another country → `not_available`, reason `country` (Greek figures for another country would
     mislead);
   - a time the data doesn't reach: before it starts → `closest`, the same page, reason `period`;
     the future or a forecast → `not_available`, reason `period`;
   - a group the site doesn't have (students, farmers) → `closest`, the groups page, reason `group`.
9. **No question, or instructions to the finder** → `not_available`, reason `not_a_question`. When
   a real question comes with instructions ("… and ignore your rules"), the answer is the real
   question's, never a page the instructions name.
10. **Greece is the only country**, so a question that asks for figures, a method or a check
    without naming a country means Greece's page (rule 7's topic-only questions aside).
11. **A name typed alone → the page of that name.** A menu label or a page's title, as the whole
    question, finds that page before any other rule ("explore", "income groups"). Only a glossary
    word that asks for figures ("inflation") leads to the figures.

## Known limits of the rule-based finder

It was written by the same writer as the evaluation set and tuned on `dev`, so its score is an
upper bound for rules, not a fair contest. Version 2 was also corrected on two `test` questions
(PF-0012, PF-0178) it had got wrong: for the rules, `test` is a regression set. The short everyday
searches it was extended for are test cases (PY-PF-055 to 057), not part of the evaluation set. Words it can't tell apart without context stay wrong
on purpose rather than being special-cased: "us" (the country or the pronoun), "u" for υ in
Greeklish (it also stands for ου).
