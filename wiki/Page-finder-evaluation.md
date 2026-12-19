# Page finder evaluation

Part of the maintainer's [testing showcase](Testing-showcase). The page finder reads a question in
English, Greek or Greeklish ("inflation for pensioners") and names the page of the site that answers
it, with that page's settings, or says that the site doesn't have it. It picks from a closed list of
pages and settings read from a build of the site, and never writes an address or a number of its own.

The site's search box runs the rules, with no model ([Site patterns](Site-patterns), "PageSearch").
It is a copy in TypeScript, `site/src/lib/pagefinder/`, held to the Python rules by a saved file of
their answers (`tests/pagefinder/parity.py` writes it, VT-FINDER-003 asks the same questions). Its
word list is its own and follows the site; the one scored here stays fixed, so scores can be compared
over time.

It is here because a model is a component like any other: it needs an oracle, a regression check that
runs without its author, and proof that it behaves the same on every machine. The code, the questions
and every saved run are in `tests/pagefinder/`.

## The evaluation set

- **Every question has exactly one right answer**, decided by written rules
  (`tests/pagefinder/README.md`). A question that two answers would fit equally is left out.
- **Written by hand**, and kept apart from the generated questions the models are trained on: a
  leakage test drops any training question that comes near one of these.
- **Organised as CheckList** ([Ribeiro et al.](https://aclanthology.org/2020.acl-main.442/)): slices by
  subject, crossed with plain questions, pairs that must get the same answer (a typo, Greeklish), and
  pairs whose answers must differ.
- **Two splits.** Finders are tuned on dev (<!-- gen: pagefinder questions-dev -->97<!-- /gen -->
  questions). The test split (<!-- gen: pagefinder questions-test -->203<!-- /gen --> questions) is what
  they are compared on. The weekly check runs both, so the test split is a regression set: choosing
  another model needs new test questions.

**One writer** wrote both the questions and the rule-based finder, so the rules are on home ground
here: their score is likely flattering, and real readers' questions could order the finders differently.

## Every finder on the test split

<!-- gen: pagefinder finders -->

| Finder                                                        |         Right | 95% interval | Out of scope | Not a question | Only it right / only the rules |    p |
| ------------------------------------------------------------- | ------------: | ------------ | -----------: | -------------: | -----------------------------: | ---: |
| Rules, no model                                               | 190/203 (94%) | 89%–96%      |        19/19 |          19/19 |                              – |    – |
| **Cascade: the rules' refusals, then Qwen** (the one checked) | 181/203 (89%) | 84%–93%      |        19/19 |          19/19 |                         7 / 16 | 0.09 |
| Qwen3-0.6B, trained (LoRA)                                    | 180/203 (89%) | 84%–92%      |        19/19 |          16/19 |                         9 / 19 | 0.09 |
| Cascade: the rules' refusals, then mmBERT                     | 179/203 (88%) | 83%–92%      |        18/19 |          19/19 |                         8 / 19 | 0.05 |
| Qwen3.6-35B, not trained for this, told the answer rules      | 179/203 (88%) | 83%–92%      |        16/19 |          18/19 |                        10 / 21 | 0.07 |
| mmBERT-small, trained                                         | 175/203 (86%) | 81%–90%      |        17/19 |          14/19 |                        10 / 25 | 0.02 |

<!-- /gen -->

- **The interval** is Wilson's: the range the true rate is likely to be in, given this many questions.
- **Out of scope** and **Not a question** are the safety floor: the questions where giving a page is
  itself the mistake.
- **Only it right / only the rules** counts the questions where exactly one of the two is right; the
  others can't tell them apart. **p** is McNemar's exact test: how often a split at least this uneven
  would come up if the two were equally good.

No trained model beats the rules on these questions. The trained models are better at some wordings
and worse at others, and none holds the safety floor alone.

**The cascade is the finder that is checked**: where the rules refuse, the refusal stands; everything
else is the model's answer. It keeps the rules' safe refusals and lets the model handle phrasing.

## The check

The showcase workflow (`.github/workflows/showcase.yml`) runs the cascade every week, after a change to
`tests/pagefinder/` reaches `main`, and by hand. It is never a required check.

1. **The model is the reviewed one.** The weights come from a published release, and every file's
   SHA-256 must equal the one in the repository.
2. **No slice gets worse** (`tests/pagefinder/gate.py`). A run must get at least as many questions
   right as the recorded reference, overall and in every slice, with no malformed answer. An average
   can hide a slice that broke while another improved; this can't. The reference is recorded by a
   person at a review, never by the check itself, which would write a regression in as the new normal.
3. **Two processors, the same answers** (`tests/pagefinder/same.py`). The check runs on an x86 and an
   Arm machine, and their answer files must be the same bytes, the run date aside.

What the gate holds a run to:

<!-- gen: pagefinder slices -->

| Slice            |   dev |    test |
| ---------------- | ----: | ------: |
| calculator       | 12/14 |   12/16 |
| consistency      |   7/9 |   18/21 |
| explore-groups   |   8/8 |   22/24 |
| explore-settings |  9/11 |   17/19 |
| glossary         |   6/6 |   26/26 |
| groups-page      | 10/10 |   18/20 |
| method           | 12/12 |   13/19 |
| not-a-question   |   6/6 |   19/19 |
| out-of-scope     | 10/11 |   19/19 |
| site-pages       | 10/10 |   17/20 |
| **Overall**      | 90/97 | 181/203 |

<!-- /gen -->

**Why the model runs in float32**, though it was trained in the shorter bf16 format: where two pages
are nearly tied, bf16's rounding lets the processor choose, and an x86 and an Arm processor give
different pages for the same question. In float32 they give the same answer to every question, so a
changed answer means something changed.

**The page list** is checked by hand: `tests/pagefinder/catalog.py` compares a build on real data with
the list the model knows. A page added or removed fails it, because the model can't name a page it
never learned, or would still send a reader to one that is gone.

The checks have tests of their own, which break them on purpose: a worse slice (PY-PF-041), one answer
that differs between machines (PY-PF-048), a page that is gone (PY-PF-050).

## How ready it is: the ML Test Score

Google's [ML Test Score](https://research.google/pubs/the-ml-test-score-a-rubric-for-ml-production-readiness-and-technical-debt-reduction/)
asks the same questions of any machine-learning system, in four sections. A test done by hand, with its
result written down, earns half a point; one that a system runs repeatedly earns a full point. The
score is the lowest section's, because a system is as ready as its weakest part.

<!-- gen: pagefinder ml-sections -->

| Section        |   Points |
| -------------- | -------: |
| Data           | 3.5 of 7 |
| Model          |   3 of 7 |
| Infrastructure | 1.5 of 7 |
| Monitoring     |   1 of 7 |

<!-- /gen -->

**The score is <!-- gen: pagefinder ml-score -->1<!-- /gen -->**, which the paper reads as "not totally
untested, but it is worth considering the possibility of serious holes in reliability". Monitoring is
the weakest because nothing is served: there are no readers' questions to watch. Those tests count as
missing rather than left out.

<!-- gen: pagefinder ml-tests -->

| Section        | Test                                      | Points | Why                                                                                                                                                  |
| -------------- | ----------------------------------------- | -----: | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Data           | Expectations in a schema                  |      1 | The test suite checks that every generated training question has a well-formed answer the page list allows, and that every kind of question is there |
| Data           | Every feature helps                       |      0 | The question's text is the only feature; what each part of the training data adds isn't recorded here                                                |
| Data           | No feature costs too much                 |      0 | Not measured                                                                                                                                         |
| Data           | Data meets the project's rules            |      1 | The leakage test drops any training question near an evaluation question, and the test suite checks that none is left                                |
| Data           | Privacy                                   |    0.5 | Questions are written or generated, never collected from readers; that none holds personal data was reviewed by hand                                 |
| Data           | New features are quick to add             |      0 | Not measured                                                                                                                                         |
| Data           | Feature code is tested                    |      1 | The generator (templates, Greeklish, typos, clean-up) has its own test cases                                                                         |
| Model          | Model code is reviewed and kept           |    0.5 | Training code, settings and model cards are in the repository; the review is the maintainer's own                                                    |
| Model          | Offline scores match real use             |      0 | No reader uses it, so there is nothing to match                                                                                                      |
| Model          | Settings are tuned                        |    0.5 | The learning rate was chosen from three on the dev split; the model cards say which                                                                  |
| Model          | The cost of an old model is known         |      0 | Not measured                                                                                                                                         |
| Model          | A simpler model isn't better              |    0.5 | Compared with rules and no model, question by question; the rules score higher (the table above)                                                     |
| Model          | Good on every important slice             |      1 | The weekly gate holds every slice to its recorded score                                                                                              |
| Model          | Inclusion                                 |    0.5 | Scores are reported for Greek, English and Greeklish and for typing without accents; a person has to read them                                       |
| Infrastructure | Training is reproducible                  |    0.5 | A small training run repeated with the same seed on the same machine gave the same weights, bit for bit                                              |
| Infrastructure | Model code is unit tested                 |    0.5 | The answer format and the decoding rules have test cases; the training scripts were only tried by hand                                               |
| Infrastructure | The whole pipeline is tested              |      0 | Answering runs end to end every week; training doesn't                                                                                               |
| Infrastructure | Quality is checked before serving         |    0.5 | A changed finder fails the gate until a person reviews it and records a new reference                                                                |
| Infrastructure | One example can be followed step by step  |      0 | No tool shows how the model reached an answer                                                                                                        |
| Infrastructure | A canary before serving                   |      0 | Not served                                                                                                                                           |
| Infrastructure | Rollback                                  |      0 | Not served                                                                                                                                           |
| Monitoring     | Changes in what it depends on are noticed |    0.5 | The site's page list is compared with the model's by hand, on a build of real data                                                                   |
| Monitoring     | Inputs keep to the schema                 |      0 | No readers' questions arrive                                                                                                                         |
| Monitoring     | Training and serving see the same         |      0 | Both build the prompt with the same code, but no test says so                                                                                        |
| Monitoring     | The model isn't too old                   |      0 | Its age isn't watched                                                                                                                                |
| Monitoring     | Numerically stable                        |      0 | Training isn't watched for invalid values; the weekly comparison of two processors covers answering only                                             |
| Monitoring     | Speed and memory haven't slipped          |    0.5 | Every run reports its time; no limit fails it, and memory isn't reported                                                                             |
| Monitoring     | Quality on real inputs hasn't slipped     |      0 | No readers' questions to score                                                                                                                       |

<!-- /gen -->

## Limits

- The questions are one writer's, and few: a difference of a few questions between two finders is
  within chance.
- The same answers on two processors is shown for this model and these questions, not for every
  question.
- The model cards, with the training data, settings and limits of each trained model, are in
  `tests/pagefinder/train/cards/`.

---

_This page is kept in the repository, in [`wiki/Page-finder-evaluation.md`](https://github.com/agardelakos/traceconomics/blob/main/wiki/Page-finder-evaluation.md), and copied here automatically. Changes go through a pull request; an edit made here is replaced at the next update._
