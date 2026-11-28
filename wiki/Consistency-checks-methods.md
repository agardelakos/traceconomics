# Consistency checks methods

How the second topic, the consistency of official figures, checks whether the official figures add
up. This page is for contributors and reviewers: what is computed, where, and what tests it. The
economics, for readers, is on the site's
[method page](https://traceconomics.com/en/gr/official-figures-consistency/method/), which explains
each check.

## What is checked

The code is `src/traceconomics/consistency/`, run in every release build as the step `consistency`:

- **A published rate against its own index** (`consistency/cpi.py`): the Greek CPI's rates, checked
  against the index they come from, and against our rebuild.
- **Official indices rebuilt from their own parts** (`consistency/rebuilds.py`): the CPI from ELSTAT's
  item indices and weights, the HICP from Eurostat's.
- **The household budget survey against the office's own tables** (`consistency/hbs.py`): our household
  types and the spending by item, against ELSTAT's own variables and tables, and against other
  surveys.
- **"Same question, different sources"** (`consistency/questions.py`): renters, rent paid, household
  income and unemployment, as each source answers them.

Each check's result (`consistency/record.py`) holds every period compared, how often the two sides
agree, and why they differ. `consistency/run.py` runs every check and writes the results the site and
the downloads read; a check whose inputs aren't in the store yet is left out, and the run says so.

## A difference is explained, never called an error

A difference never fails a build. Rounding is labelled by the code; every other explanation is
written by hand, with its evidence, in `src/traceconomics/data/m5_explanations.toml`, and until then
the difference reads "not known yet".

## Where it is tested

- **The checks:** <!-- gen: cases PY-M5 -->[PY-M5-001 to PY-M5-019](Tests-pytest#m5)<!-- /gen -->, in `tests/test_module5.py`.
- **AADE's workbooks**, read for the "same question" entries: <!-- gen: cases PY-AADE -->[PY-AADE-001 to PY-AADE-004](Tests-pytest#aade)<!-- /gen -->, in
  `tests/test_aade.py`.
- **Around them:** the command `traceconomics consistency run` (`tests/test_cli.py`), the HICP rebuild's
  label (`tests/test_v1.py`) and the export of the results to the site (`tests/test_export_site.py`).

---

_This page is kept in the repository, in [`wiki/Consistency-checks-methods.md`](https://github.com/agardelakos/traceconomics/blob/main/wiki/Consistency-checks-methods.md), and copied here automatically. Changes go through a pull request; an edit made here is replaced at the next update._
