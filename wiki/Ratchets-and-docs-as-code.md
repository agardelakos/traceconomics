# Ratchets and docs as code

Two kinds of computational sensor that keep the repository's rules from quietly wearing away. Part
of [Harness engineering](Harness-engineering).

## Ratchets: lists and floors that may only tighten

Some rules have exceptions today that can't be removed at once. A ratchet is a sensor with a stored
baseline: it lists each exception with its reason, and it fails both ways: on a new exception, until
it is added to the list (where a reviewer sees it in the diff), and on an entry that is no longer
needed, until it is removed. So the list stays exact, and it can only shrink unless a person agrees
that it should grow. A floor works the same way upwards: it may rise, never fall. Two lists only ever
grow, and that is their tightening: the IDs of removed or renamed tests, which can never be used
again, and the modules mypy checks in strict mode.

| Ratchet                     | What it lists                                                                                     | Checked by                                                               |
| --------------------------- | ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| Skips                       | every skip, skipif, xfail, `test.skip` and `test.fixme` in the test code, per file, with a reason | `tests/skips.toml`, `tests/test_skips.py`                                |
| Private text                | where an e-mail address or a local path is expected in a source file, with a reason               | `tests/private_text.toml`, `tests/test_private_text.py`                  |
| Glossary terms in Greek     | the English and Greek pairs that may still say one concept two ways                               | `site/src/i18n/terms-allow.json`, site check 9                           |
| Figures typed into text     | every number with a unit written into the text instead of read from the data                      | `site/src/i18n/figures-allow.json`, site check 11                        |
| Test cases                  | the rules every test case must meet; `all = true` makes each rule an error in every file          | `tests/catalog/strict.toml`, the `catalog` job                           |
| Python coverage             | a floor that started at the first measured total and only ever goes up                            | `tests/coverage/overview.py` (`RATCHET`)                                 |
| Removed test IDs            | the IDs of removed or renamed tests, which can never be used again                                | the `catalog` job, from the run history and `tests/catalog/renamed.toml` |
| Figures typed into the wiki | every number typed into a hand-written wiki page outside a generated block, with its reason       | `tests/wiki_figures.toml`, `tests/test_wiki_pages.py`                    |
| Strict type checking        | the modules mypy checks in strict mode; the list only grows                                       | `pyproject.toml` `[tool.mypy]`, `tests/test_lint_config.py`              |

## Docs as code: pages that can't drift

The guides are documents, and a document that describes code is wrong as soon as the code changes,
unless a sensor fails. So a document either is written from the code, or has a test that reads it
next to the code and fails when they disagree. Every such test is listed, with what it keeps true, on
[Checks](Checks#repository-checks) (made from the tests themselves, so the list is complete).
Examples: the [Checks](Checks) and [Rules: guides and sensors](Rules-guides-and-sensors) registries
must match the CI jobs, release steps and hard rules they describe; `security.txt`'s contacts must
match `SECURITY.md`; the lock files must match `pyproject.toml`'s pins.

**The generated pages** ([Checks](Checks), [Rules: guides and sensors](Rules-guides-and-sensors), the
test pages, the code reference and the code map) are written from the repository on every wiki run,
so they can't fall behind it. The Checks and Rules generators go further: they refuse to write while
their registry and its sources disagree. Nobody edits a generated page by hand.

**The hand-written pages** (`wiki/`) are kept true three ways:

- **Facts taken from the code are generated inside the page.** A page marks such a fact with
  `<!-- gen: <block> … -->` and `tests/catalog/wiki_blocks.py --write` writes it: a constant, a design
  token, a docstring's formula or list, an area's test cases, the required checks, the folder of
  source adapters. A test fails while any block differs from what the script would write, so a code
  change that alters a fact fails its own pull request until the page follows.
- **Numbers typed into the text are a ratchet** (above): every number outside a block, a code span,
  a link or a date must be listed in `tests/wiki_figures.toml` with its reason (a dated measurement,
  an outside standard). A new typed number fails until it is made a block or listed. The method pages
  are left out: their numbers are method and data facts, not facts about the code.
- **Structure is checked** (`tests/test_wiki_pages.py`): every file a page names exists (a bare file
  name must be unique), every link to a page has one behind it, generated pages included, every
  anchor matches a heading, every test ID exists, a whole area's IDs come from a block, and every
  page ends with the note that it is kept in the repository.

---

_This page is kept in the repository, in [`wiki/Ratchets-and-docs-as-code.md`](https://github.com/agardelakos/traceconomics/blob/main/wiki/Ratchets-and-docs-as-code.md), and copied here automatically. Changes go through a pull request; an edit made here is replaced at the next update._
