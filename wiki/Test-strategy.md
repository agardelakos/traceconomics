# Test strategy

What each test level proves, where it runs, and what is deliberately left out. Commands are
in [CONTRIBUTING.md](https://github.com/agardelakos/traceconomics/blob/main/CONTRIBUTING.md).

This is the strategy for the core: the tests TracEconomics needs and contributors keep green. The
maintainer's [testing showcase](Testing-showcase) (a second browser suite, the comparison of the
two, the code map, mutation testing, the run history) is apart from it and asks nothing of
contributors.

## Risks the strategy is built around

1. **A wrong number published.** Arithmetic, method or parsing errors that produce plausible but
   wrong series.
2. **A publisher's file read wrongly.** Layouts change without notice; a silent misread is worse
   than a crash.
3. **Non-reproducible outputs.** The same archive must give the same bytes on every machine, and
   after every dependency upgrade.
4. **A broken or inaccessible site.** Interactive parts that fail, pages that break the Content
   Security Policy, accessibility regressions, privacy promises not kept.
5. **Microdata leaking.** Survey microdata must never reach a published file, a sync or a test.

## Test levels

What runs, on what, and what it proves. Each is a computational sensor in the terms of
[Harness engineering](Harness-engineering); [Checks](Checks) lists every one by when it runs.

| Level                               | Tooling                                                                                                          | Runs on                                                                                                                     | Proves                                                                                                                                                                                                                                                                                                                                                                           |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Unit and integration                | pytest                                                                                                           | every push and pull request                                                                                                 | parsers, archive, store, engine, method code, export, release logic behave as specified                                                                                                                                                                                                                                                                                          |
| Microdata code                      | pytest with the optional `local` extra (separate job)                                                            | every push and pull request                                                                                                 | groups, income bands, bootstrap standard errors, code mapping and the survey reader, on synthetic surveys                                                                                                                                                                                                                                                                        |
| Repository checks                   | pytest, layer `repository`                                                                                       | every push and pull request                                                                                                 | the repository's own files keep their promises: fixtures byte-identical to what was served, lock files matching the pins, a docstring on every public part, the wiki and the registries matching what they describe, and the hard rules' sensors (no network in a test, nothing private in the source, every skip listed): [Rules: guides and sensors](Rules-guides-and-sensors) |
| Test catalog                        | `tests/catalog/validate.py` (`catalog`)                                                                          | every push and pull request                                                                                                 | every test carries its case, a stable ID and Given/When/Then; no ID is used twice or reused                                                                                                                                                                                                                                                                                      |
| Code style                          | Ruff and mypy (Python); Prettier, ESLint and Stylelint (the site, its Markdown, the wiki, the repository's YAML) | every push and pull request (`lint`)                                                                                        | one format everywhere; no likely bug or type error the tools can see: [what each one catches](#code-style-what-each-tool-catches)                                                                                                                                                                                                                                                |
| Code scanning                       | CodeQL                                                                                                           | every push and pull request, and weekly                                                                                     | likely security flaws in the Python and the site's code                                                                                                                                                                                                                                                                                                                          |
| Site unit tests                     | Vitest                                                                                                           | every push and pull request; release builds                                                                                 | formatting, topics, i18n parity, structured data, the calculator engine and its parity with the published series                                                                                                                                                                                                                                                                 |
| Site checks                         | `site/scripts/checks.mjs`                                                                                        | every push and pull request; release builds                                                                                 | translations complete, glossary terms kept in both languages, every figure typed into the text listed, sources resolvable, no inline scripts or third-party resources, page budgets, internal links, sitemap and canonical addresses, the site's UI patterns (no inline styles, navigation from components, the strip on every inner page)                                       |
| Browser (primary)                   | Playwright, Chromium                                                                                             | every push and pull request, on the made-up data in every data state (`site`, `data-states`); release `ui-test` and `smoke` | every interactive part works in both languages; accessibility; CSP and headers; privacy                                                                                                                                                                                                                                                                                          |
| Figures follow the data             | two made-up value sets compared (`same-in-both`)                                                                 | every push and pull request                                                                                                 | no figure on a page was typed in instead of read from the data                                                                                                                                                                                                                                                                                                                   |
| Validation against official figures | `traceconomics check …`                                                                                          | release builds; by hand                                                                                                     | the engine and the method rebuild official figures within stated margins                                                                                                                                                                                                                                                                                                         |

### pytest

Unit and integration tests for the Python package. Tests run **offline**: parsers are exercised on
trimmed copies of real publisher files in `tests/fixtures/`, each with its source URL, retrieval
date and what was trimmed recorded in `tests/fixtures/README.md`. Failure paths are tested as well
as happy paths: a changed layout must raise `FormatError`.

Every test names its layer with a mark, once per file (`pytestmark = pytest.mark.unit`), and a test
that differs from its file overrides it with its own mark (`tests/conftest.py`):

- **unit**: one of our components on its own; it may use its own files in a temporary folder, its
  collaborators are faked or absent;
- **integration**: two or more of our components meeting through a real resource: an archive on
  disk, the observation store, the run job, the series read by the site export;
- **repository**: checks on the repository's own files (fixtures, lock files, wiki pages, the test
  tooling); no package code runs.

A test file without a layer stops the run before any test: the choice is the author's, never a
default. Each test case shows its layer in the [test pages](Tests), which count the cases per layer.

Untouched fixtures are stored byte for byte (`.gitattributes` disables line-ending conversion) and
checked against their published SHA-256, so they stay evidence of what the publisher served, not a
local approximation of it.

Microdata code is tested on **synthetic surveys** built in the test, never on real microdata. Those
tests need the optional `local` extra and skip themselves without it (`pytest.importorskip`). CI
runs them in a job of their own, with the extra installed, while the main pytest job deliberately
installs neither pandas nor numpy: one job proves the microdata code works, the other that code
outside `local/` doesn't depend on them. The local-only rule has its own tests: every publishing or syncing step
must refuse microdata datasets.

**Reproducible sums.** Every sum of floats that feeds a survey table adds its terms in a stated
order (`local/fixed_sums.py`), never in an order a library picks: a BLAS matrix product picks it per
processor, and pandas picks its own and has changed it between releases. Tests compare each such
sum, bit for bit, with plain Python adding in the stated order, on made-up numbers whose total
depends on that order (`tests/test_local_fixed_sums.py`, `tests/test_local_sum_order.py`). A
repository test refuses any matrix product in the package (`tests/test_fixed_order.py`). So a
dependency upgrade that would move a published number's last digit fails on its own pull request,
not on the server.

### Code style: what each tool catches

| Tool      | Catches                                                                                                                                                                                      |
| --------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Ruff      | unused values and imports<br>`zip()` without `strict=`<br>dates and times without a time zone<br>`except Exception` without a reason on the line<br>[every rule set](Checks#ruffs-rule-sets) |
| mypy      | a value that may be `None` used as if it can't be<br>a call with the wrong argument types, across modules                                                                                    |
| ESLint    | promises nobody waits for<br>`any` values passed on unchecked<br>unused values                                                                                                               |
| Stylelint | a size, space or colour not taken from the design tokens<br>a breakpoint outside the agreed list                                                                                             |
| Prettier  | anything formatted by hand                                                                                                                                                                   |

The formatters never reach fixtures or generated files (`tests/test_lint_config.py`).

### Vitest

Unit tests for the site's build-time and browser code. The calculator parity test asserts that the
in-browser calculator, left at a preset, reproduces the pipeline's published series to the last
digit: the one computation the browser does is checked against the one Python did.

### Playwright

The primary browser suite (`site/tests/ui/*.ui.ts`), on Playwright's own Chromium. It drives every
interactive part (Explore, the calculator, the group finder, the income panel, menus, the theme
switch, glossary terms) in English and Greek, and covers:

- **Accessibility**: axe-core on every kind of page, phone and desktop widths, light and dark
  themes, each menu open once; WCAG 2.2 AA rules; any serious or critical violation fails.
- **Security headers and CSP** (`host.ui.ts`), against a server that applies the site's headers
  (locally `wrangler dev`, in a release the uploaded preview).
- **Privacy**: the calculator and finder send and store nothing a reader enters; the theme choice is
  the only value kept; pages request nothing from other sites.
- **No-script**: pages remain usable without JavaScript.
- **Links**: every page and link in the sitemap.

Expected values come from the data and language files, not from literals, so the suite runs on any
valid data set. No retries (`retries: 0`) and `forbidOnly`: a test that passes only on a second try
is a defect. A failure keeps a screenshot and a trace.

### Validation against official figures

These are not unit tests; they are checks on real data, run in every release build and by hand:

- `check v1`, `check v1-cpi`: the engine rebuilds the official all-items indices from their
  published sub-indices and weights, within the margin the rounding of the inputs allows. Two
  rules the index can't enforce on its own: they fail if a year's weights repeat the year
  before's (both publishers reweight every year, and in January the index can't tell last year's
  basket from rounding), and if they stop before the newest month the store holds (for the
  HICP, the newest full release: Eurostat's flash brings only headline aggregates early).
- `check v2`: the survey microdata rebuild the published household spending figures (local only).
- `check mapping`: old spending codes mapped to the current classification, against the next year.
- `check combos`: every option combination; identities that must hold, and how much each option
  moves the result.
- Further checks compare our series with official figures and with other studies' published
  series, rebuilt with their own settings.

Margins are fixed in advance, in three tiers: official series exact at one decimal; a study
reproduced with its own settings within a stated target and limit; a study with different settings
reported and explained, with no pass or fail. A difference is shown and explained, never tuned
away.

## Test data for the site

The site's build and browser tests need a full data folder, which the real pipeline writes from the
archive and microdata. In CI, `tests/sitedata.py` writes **made-up data through the real export
code**: fixed made-up prices and baskets go through the real series code, output writer and site
export, so the files have exactly the production format. The numbers mean nothing, and are
deterministic. Release builds run the same suites on the real data.

Real data pass through a few **states** every month and year, and the site must work in each.
`tests/sitedata.py --state <name>` writes each:

<!-- gen: data-states -->

- `hicp-behind` (the default): ELSTAT's CPI is out, Eurostat's HICP for the same month not yet: about a week every month.
- `hicp-caught-up`: Eurostat's HICP has caught up: the rest of every month.
- `january`: A new year's first month (January's CPI, out in February): a new chain link at December and, for the new year, weights from a first estimate; the HICP still ends in December.
- `new-survey`: A new survey year has come in: the last year's weights go from a first estimate to final.
- `silc-behind`: Eurostat's income limits for our newest survey's income year aren't out yet: our limits have no PPS version, and Eurostat's are for an earlier income year, so the two aren't compared.

<!-- /gen -->

CI's `data-states` job builds the site and runs the Playwright suite on every state besides the
default. A test asserts what holds in every valid state, never one state's particulars: a test
written for one state fails there, in the pull request, rather than on a release day.

A second **value set** (`tests/sitedata.py --values b`) has the same pages and other numbers. CI's
`same-in-both` job builds the site on each and compares every page's figures place by place
(`site/src/lib/same-in-both.mjs`): a figure that reads the same in both, and isn't typed in the
text (which site check 11 already lists), was typed into a page or component instead of taken from
the data. Measured figures typed in the text are checked the other way round: each `past` entry in
`site/src/i18n/figures-allow.json` says, figure by figure, which exported series gives it (release
step `check-figures` recomputes it from the real data) or which archived datasets it rests on (a
change to one holds an automatic release for a person to read it again).

## Coverage

Two figures, one per codebase, each split by the layer of test that reaches the code:

| Badge              | Code                                                                         | Layers                 | Measured by                                    |
| ------------------ | ---------------------------------------------------------------------------- | ---------------------- | ---------------------------------------------- |
| back-end coverage  | the Python package (`src/traceconomics`)                                     | unit, integration      | coverage.py, in both pytest jobs, combined     |
| front-end coverage | the site's own code (`site/src/scripts`, `site/src/lib`, the pages' scripts) | unit, integration, e2e | V8 coverage from Vitest and Playwright, merged |

Both count **lines**: of the lines that hold code, the share run by at least one test. A line run by
tests of several layers counts once, for the **lowest** of them: unit, then integration, then
end-to-end. So the parts read as "what the unit tests reach", "what the integration tests add" and
"what only the browser reaches", and they always add up to the total. The total is rounded down to a
tenth; the parts share it by largest remainder.

- **Back-end**: `tests/conftest.py` labels every line coverage.py records with the layer and the
  test running it (a dynamic context, `unit|<node ID>`), including the lines run when a test file is
  imported (`unit|<file>::<import>`). The badge reads the layer; the [code map](Code-map) reads the
  test. A covered
  line without a layer, or one run by a `repository` test, fails the split rather than being
  guessed. Branch coverage is recorded too, and shown in the HTML report, not on the badge.
- **Front-end**: Vitest runs twice in CI, the unit tests alone, then all of them; a line the second
  run covers but not the first is one only the integration tests reach (the tests that need the
  generated data files: the calculator parity test and the data-file checks). A line only the
  browser tests ran is end-to-end. A known limit, one line in about a thousand: the converter
  (monocart) derives its own "statements" from the browser's coverage data, so merging many tests
  can count a line that runs as not run; the [code map](Code-map-site) still lists the tests that
  run it.
- **Not measured**: the showcase's Selenium suite (it tests the same pages as Playwright, through
  another tool; its coverage is recorded for the code map's comparison of the two browser suites,
  never counted in the badge) and the release checks on real data.

Coverage counts the lines a test runs, not whether a test would notice them going wrong. For the
engine, the arithmetic every published number rests on, mutation testing measures that too
([Mutation testing](Tests-Mutation)), part of the [testing showcase](Testing-showcase); it runs by
hand, not on every push.

Both totals take the same colours: red below <!-- gen: value tests/coverage/overview.py FLOOR % -->90%<!-- /gen -->,
yellow from there, green from <!-- gen: value tests/coverage/overview.py GOOD % -->95%<!-- /gen -->. The site's figure fails its
build below <!-- gen: value site/scripts/coverage-options.mjs FLOOR % -->90%<!-- /gen -->, and the Python run
below <!-- gen: value tests/coverage/overview.py RATCHET % -->90%<!-- /gen --> (`RATCHET` in `tests/coverage/overview.py`). That
Python floor is a **ratchet**: when coverage was first measured, on 2026-11-07, the total was
73.9%, so the run failed below that baseline instead; it was raised as tests were added, never
lowered to pass a run, and reached the site's floor the same day (measured at 97.4%).

CI's `coverage` job writes the split on the run's page and keeps the Python HTML report (artifact
`python-coverage`, each line showing the layers and tests that ran it; the site's is `site-coverage`); on
`main`, the `badges` job publishes both badges. Locally: `python -I -m coverage run -m pytest`, then
`python -I -m coverage html`; the site's commands are in the README.

## Exit criteria

Three gates, each a place where a failed sensor blocks something. [Checks](Checks) lists every
sensor behind them, what it proves and how to run it first.

- **A merge to `main`:** the required checks pass: <!-- gen: required-checks -->`python`, `lint`, `site`, `catalog` and code scanning's results<!-- /gen -->. Every other job of the pipeline still turns the run red.
- **A release build:** every release step passes, the checks against official figures among them,
  then the full browser suite on the built files before the upload, and the smoke set on the
  uploaded preview, with the host's real headers. A build held back by its browser tests can be
  retested on the same files (`release retest`), which refuses if the tests changed: a wrong test or
  page needs a new build.
- **A promotion:** a person's decision, or the automatic-promotion rules
  ([How a release goes live](How-a-release-goes-live)); afterwards the address is checked to serve
  the promoted build's own files.

The [testing showcase](Testing-showcase)'s jobs run in a workflow of their own, after each run on
`main`, never on a pull request: they are never a required check or a release step.

## Deliberately not tested

- **Other browser engines.** The browser tests run on Chromium only. The site uses plain
  modern HTML and CSS with little script; Firefox and WebKit are not in the matrix.
- **Visual regression.** No screenshot comparison; layout is checked through accessibility, page
  budgets and behaviour.
- **Live publishers in CI.** Fetching code is tested on saved files. A real format change is caught
  at run time by the format checks, which stop the run, not by CI.
- **Real microdata in CI.** The microdata path is tested on synthetic surveys; its checks against
  published figures (`check v2`) run only where the microdata are held.
- **Load and performance.** The site is static files; page weight is bounded by the build's budgets
  instead.
- **Translation quality.** Tests check that every text exists in both languages, and that where the
  English uses a glossary term the Greek uses the same term in one of its Greek forms
  (`site/src/lib/twin-terms.mjs`; misses known today are listed in `site/src/i18n/terms-allow.json`,
  a list that may only shrink; `npm run terms:report` shows each with both texts), and that the Greek
  follows the final-ν rule («δεν», «την», «στην», «μην», «αυτήν»; `site/src/lib/final-n.mjs`). They
  don't check that the Greek is good; that is a native speaker's review.
- **Manual and exploratory testing** has no recorded cases yet (below).

### Manual and exploratory testing, when it comes

Today every recorded test case is automated (see
[Test management as code](Test-management-as-code)). Manual and exploratory testing is out of
scope for now. When it is added, the plan is to keep it in the same system rather than a separate
tool:

- **Cases with stable IDs** of the form `MAN-<AREA>-NNN`, with a title and Given/When/Then steps,
  kept in the repository next to the automated cases and collected into the same catalog. As with
  the automated cases, an ID is never reused.
- **Execution recorded through an issue form**: a tester opens an issue from a template, names the
  case, the build or address tested, the browser and device, the result and any evidence. The
  issue is the run record, linked to the case; a failure links to the defect issue.
- **Exploratory sessions** recorded the same way: a charter, the time spent, what was covered and
  what was found.
- The generated `Tests-*` pages would then show manual results next to automated ones.

---

_This page is kept in the repository, in [`wiki/Test-strategy.md`](https://github.com/agardelakos/traceconomics/blob/main/wiki/Test-strategy.md), and copied here automatically. Changes go through a pull request; an edit made here is replaced at the next update._
