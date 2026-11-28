# TracEconomics

[![pipeline](https://github.com/agardelakos/traceconomics/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/agardelakos/traceconomics/actions/workflows/tests.yml)

[![front-end coverage](https://raw.githubusercontent.com/agardelakos/traceconomics/badges/coverage-front-end.svg)](https://github.com/agardelakos/traceconomics/wiki/Test-strategy#coverage)

[![back-end coverage](https://raw.githubusercontent.com/agardelakos/traceconomics/badges/coverage-back-end.svg)](https://github.com/agardelakos/traceconomics/wiki/Test-strategy#coverage)

An open, transparent tracker of the economy, built only on public data. Greece first, designed for many countries.

**The site: [traceconomics.com](https://traceconomics.com).** What it does today:

- an archive job that keeps every published version of the source statistics;
- a store and calculation engine that rebuild the official Greek inflation figures from their published parts;
- inflation by household group for Greece (income fifths, renters and owners, pensioner households), monthly from 2010, under every combination of the method options, with error bands;
- the website, with the charts, the option switches, a personal inflation calculator and a glossary. It is in English and Greek.

## Why an archive first

Statistical offices revise their numbers and overwrite their files. Some Greek CPI tables, for example, are replaced in place every month. Without a copy of each version, nobody can later check what was known on a given date. So the archive comes first, and every number this project publishes will trace back to a file in it.

## What the archive job does

On each release day it fetches, as soon as the files appear (it checks every 5 minutes from 12:00 Greek time, when both publishers release, with the daily run at 13:00 as the fallback):

- **ELSTAT** (Hellenic Statistical Authority): the consumer price index, harmonised index and household budget survey publication pages and every file they list, the release calendar, and the catalogue of microdata files.
- **Eurostat**: the HICP datasets for all countries (indices, item weights, first releases), downloaded only when Eurostat's "last data update" time changes, and the HICP methodology notes.
- **Both publishers' reuse terms**, with an alert when they change.

Every file is stored exactly as received, with a manifest (URL, time, HTTP headers, SHA-256). A new copy is kept only when the content changed. Nothing is ever overwritten or deleted. Each run ends with a short report by email, or in an `outbox/` folder if email isn't set up.

Fetching is deliberately polite: one request at a time with a pause, a User-Agent naming the project, and `robots.txt` respected.

## From archive to numbers

- **The store** (`python -m traceconomics store update`) reads every archived file once and keeps each published value, with when the source published it, when we fetched it, and every later revision or withdrawal. So it can answer "what was known on a given date?". It's a cache: it can be deleted and rebuilt from the archive at any time.
- **The parsers** read Eurostat's bulk HICP files and ELSTAT's yearly consumer price index tables. A file that doesn't look as expected stops the build, rather than being guessed at.
- **The engine** links each year's index to December of the previous year and chains the years, as the HICP and the Greek CPI are built.
- **The engine is checked against official figures** before it is used for anything else:
  - `python -m traceconomics check v1` rebuilds Greece's all-items HICP from Eurostat's own sub-indices and weights;
  - `python -m traceconomics check v1-cpi` rebuilds the Greek CPI from ELSTAT's item indices and weights.

  Both match the official annual rates to within 0.1 percentage points in every month checked. That's the most that rounding of the published inputs allows.

## From a release to the live site

Every release build rebuilds the series, checks them against the official figures, builds the site and tests it in a browser, then decides by itself whether it may go live: only when nothing but the publishers' data changed and every new month stays within its group's historical record. Anything else (a code change, a revised value, an unusual month) holds for a maintainer, with the reasons named. The rules are running in shadow mode while their decisions are compared with a maintainer's. How it works, and how we tested it on twelve past Januaries replayed from the archive: [How a release goes live](https://github.com/agardelakos/traceconomics/wiki/How-a-release-goes-live).

## The website

`site/` is a static website built with Astro and Observable Plot, in Greek (`/el/`) and English (`/en/`). It shows pre-computed series only; the browser computes nothing but the personal calculator, and that calculator, left untouched, reproduces the official series to the last digit (a test checks it). There are no cookies and no requests to other sites, except one: the published site counts visits with Cloudflare Web Analytics (cookieless, totals only), added only in release builds.

The site reads files written by the pipeline. The group series need the household budget survey microdata, which are processed locally and never published; only group totals and shares are.

```sh
python -m traceconomics group-inflation run --out ~/traceconomics-outputs           # every group and option combination
python -m traceconomics export site --out site/public/data        # the website's data files, labels and sources
cd site
npm ci                                                  # exact versions from package-lock.json
npm run check                                           # type check, tests (incl. calculator parity), build, site checks
npm run preview                                         # look at it on http://localhost:4321
npm run test:ui                                         # browser tests on the built site, accessibility included (once: npx playwright install chromium)
```

The front-end coverage badge counts the site's own code (`site/src/scripts`, `site/src/lib` and the pages' scripts): the share of lines with code that ran in at least one test, from the unit tests and the browser tests together, split by the kind of test that reaches each line (unit, integration, end-to-end; [how](https://github.com/agardelakos/traceconomics/wiki/Test-strategy#coverage)). To see it locally, run `npm run check` and `npm run test:ui` with `TRACECONOMICS_COVERAGE=on` (for the split, also the unit tests alone with `TRACECONOMICS_COVERAGE_DIR=coverage/vitest-unit`, as CI does), then `node scripts/coverage.mjs` (report in `site/coverage/report/`). A file that no test loads would drop out of the count, so CI fails instead; it also fails below 90%. The total is green from 95%, yellow from 90%.

Without the microdata, `python tests/sitedata.py site/public/data` writes made-up data in the same format, through the same export code (see "Contributing").

`npm run check` fails on a missing translation, an unknown source, an inline script, a resource from another site, or a page over its size budget. Building needs Node.js 22 or later. More on running and checking the site: [site/README.md](site/README.md).

## Install

Requires Python 3.14. Install from the lock file, which pins every package and checks it against its hash, then the project itself:

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --require-hashes --no-deps -r requirements-dev.txt
.venv/bin/python -m pip install --no-deps --no-build-isolation -e .
```

On Windows the interpreter is `.venv\Scripts\python`. The microdata steps (household weights, error bands) also need the `local` extra: use `requirements-local.txt` instead.

Copy `config.example.toml` to your user config folder (`~/.config/traceconomics/config.toml` on Linux, `%APPDATA%\traceconomics\config.toml` on Windows) and edit it. To send reports by email, fill in the `[email]` section and store the password with `python -m keyring set traceconomics-smtp <username>`.

## Use

Every command has `--help`. What each part of the package does: [src/traceconomics/README.md](src/traceconomics/README.md).

**The archive**

```sh
python -m traceconomics archive            # run if a release is due (what the daily trigger calls)
python -m traceconomics archive --dry-run  # show what would be fetched
python -m traceconomics archive --force    # run now regardless
python -m traceconomics import FILE        # add a file downloaded by hand (e.g. microdata needing a login)
python -m traceconomics seed FOLDER        # copy earlier downloads whose URL, date and checksum are recorded
python -m traceconomics fetch-history cpi07 --years 2011-2013   # one-off, slow: past years of ELSTAT's CPI table 07
```

**From the archive to the published files**

```sh
python -m traceconomics store update       # read new archived files into the store (`rebuild` starts over)
python -m traceconomics weights run        # spending shares by group, from the survey microdata (local extra)
python -m traceconomics bands run          # error bands for the group series (local extra)
python -m traceconomics group-inflation run --out ~/traceconomics-outputs   # every group and option combination
python -m traceconomics export site --out site/public/data           # the files the website reads
python -m traceconomics mapping build --out src/traceconomics/data  # rebuild the mapping tables (local extra)
```

**Checks** (`python -m traceconomics check <name>`)

| Name                         | What it checks                                                                                                       |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| `v1`, `v1-cpi`               | The engine rebuilds Greece's official HICP (from Eurostat's parts) and CPI (from ELSTAT's)                           |
| `v2`                         | The survey microdata rebuild ELSTAT's published household spending (local extra)                                     |
| `mapping`                    | The survey's old codes mapped to COICOP 2018, against the next year (local extra)                                    |
| `v3`                         | Our all-households series against the official CPI                                                                   |
| `v4`, `v5`                   | Other studies' Greek series, rebuilt with their own settings, and ours against them one setting at a time            |
| `v6`                         | Eurostat's contributions of each division to the euro area's rate, rebuilt                                           |
| `prices`, `seam`, `hospital` | Reports: CPI against HICP prices, the 2010 seam between ELSTAT's old and new tables, the effect of hospital services |
| `combos`                     | Every option combination: identities that must hold, and how much each option moves the result                       |

**Running it**

```sh
python -m traceconomics status             # last runs, next release days, files waiting for backup
python -m traceconomics notify-test        # check that reports reach you
python -m traceconomics backup-done        # record that you've just backed up the archive
python -m traceconomics backup sync        # copy new archive files to cloud storage (`plan`: list them; never microdata)
python -m traceconomics analytics export   # the site's daily visit and data-download counts into the archive (the daily run does this)
python -m traceconomics release build      # recompute, check, build and browser-test the site, upload a private preview, test it there
python -m traceconomics release promote ID --to staging|production   # publish a build (`release status` lists them), then check the address serves it
python -m traceconomics release retest ID  # a build held back by its browser tests: the same tests again, on the same files
python -m traceconomics schedule units --out ~/.config/systemd/user   # Linux: the daily timer (see below)
python -m traceconomics schedule install   # Windows: the daily trigger in Task Scheduler
```

The job is triggered daily and does its full run on release days (read from both publishers' calendars). A day the computer was off is caught up at the next trigger and reported as missed. On other days, with `daily_check = true` in `[fetch]`, it checks only the files releases are built from, to archive a file a publisher corrects in place between releases: Eurostat's datasets by their update time, ELSTAT's price index pages and every file they list, and the survey's page once a week. A check that finds nothing sends no report.

## Run it on a Linux server

On a server the pipeline runs inside the official Python image, pinned by digest, so it uses exactly the interpreter and libraries the tests ran on. Results are byte-identical across machines: the same archive gives the same files on Windows and on Linux, on x86 and on Arm.

One-time setup, as an ordinary user (not root), with Docker installed and that user in the `docker` group:

```sh
git clone <this repository> ~/traceconomics
# Node.js for the site build, unpacked to ~/traceconomics-node (check its SHA-256 against nodejs.org)
IMAGE=python:3.14.8-slim@sha256:a2b82f3c48559aa0a8446d9af49826b6e2b2016f4cd2afabfe6013ec53729170
docker run --rm --user "$(id -u):$(id -g)" -v "$HOME:$HOME" -e "HOME=$HOME" -w "$HOME/traceconomics" $IMAGE \
  sh -c 'python -m venv ~/traceconomics-venv &&
    ~/traceconomics-venv/bin/pip install --require-hashes --no-deps -r requirements-local.txt &&
    ~/traceconomics-venv/bin/pip install --no-deps --no-build-isolation -e .'
# config: ~/.config/traceconomics/config.toml (see config.example.toml, including [release])
# a machine that builds releases also needs `image` under [schedule]: the image above plus a browser
# for the release's browser tests (built from it with `npx playwright install --with-deps chromium`)
# secrets: ~/.config/traceconomics/env, mode 600, one NAME=value per line (names in config.example.toml)
docker run --rm --user "$(id -u):$(id -g)" -v "$HOME:$HOME" -e "HOME=$HOME" -w "$HOME/traceconomics" $IMAGE \
  ~/traceconomics-venv/bin/python -I -m traceconomics schedule units --out ~/.config/systemd/user
systemctl --user daemon-reload
loginctl enable-linger "$USER"                                   # timers run without a login
systemctl --user enable --now traceconomics-archive.timer        # daily at 13:00 Greek time
systemctl --user enable --now traceconomics-poll.timer           # release days: every 5 min from 12:00
```

`schedule units` writes the daily timer, the release-day poll's timer and a `traceconomics` command in `~/.local/bin`, which runs the same container as the timer. After that:

```sh
traceconomics status                       # last runs, next release days
traceconomics release status               # every release build: result, where it is (staging, production), preview address
traceconomics release build                # by hand; the daily job does this after new data
traceconomics release promote <id> --to staging      # a build you've looked at, to the private staging address
traceconomics release promote <id> --to production   # or to the public site; no default, choose each time (needs [release] production_url)
traceconomics release retest <id>          # a build held back by its browser tests: test it again
traceconomics backup plan                  # archive files the cloud copy still lacks (never microdata)
systemctl --user list-timers               # when the next run is
journalctl --user -u traceconomics-archive # the job's output
```

A release build recomputes every series, runs the checks, builds and tests the site, and uploads it as a private preview; nothing reaches the public site until a person promotes it.

## Tests

```sh
python -I -m pytest
```

The tests use small saved extracts of real pages (`tests/fixtures/`) and never touch the network.

Every test carries its test case: a stable ID and Given/When/Then, written on the test itself, so a case can't drift from its code. CI checks every case and publishes them on the wiki: [the test cases and their runs](https://github.com/agardelakos/traceconomics/wiki/Tests). How it works, and how it compares with a test-management tool: [Test management as code](https://github.com/agardelakos/traceconomics/wiki/Test-management-as-code). The full test strategy: [Test strategy](https://github.com/agardelakos/traceconomics/wiki/Test-strategy). Commands for every suite: [CONTRIBUTING.md](CONTRIBUTING.md).

## Contributing

Ideas, questions, corrections and bug reports are welcome as [issues](https://github.com/agardelakos/traceconomics/issues/new/choose); each kind has a short form. A number that looks wrong is worth an issue even if you're not sure: say which page, which series and month, and what you expected.

Before a pull request, read [CONTRIBUTING.md](CONTRIBUTING.md): what's welcome, the hard rules and why, how to run every test suite, and the policy on AI-assisted contributions. Coding agents also follow [AGENTS.md](AGENTS.md). Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). The longer pages (architecture, design principles, test strategy) are in the [wiki](https://github.com/agardelakos/traceconomics/wiki).

## Data sources

- ELSTAT, Hellenic Statistical Authority, https://www.statistics.gr. Source: ΕΛΣΤΑΤ. Reused under ELSTAT's reuse policy.
- Eurostat, https://ec.europa.eu/eurostat. Reused under Eurostat's copyright notice. Eurostat bears no responsibility for anything derived from its data here.
- Publications Office of the European Union, EU Vocabularies: the English and Greek names of the spending categories (ECOICOP version 2).

Every source, its reuse terms and how we meet them: [SOURCES.md](SOURCES.md).

## Testing showcase

[![showcase](https://github.com/agardelakos/traceconomics/actions/workflows/showcase.yml/badge.svg?branch=main)](https://github.com/agardelakos/traceconomics/actions/workflows/showcase.yml)

This repository is also the maintainer's software-testing portfolio, built on a real product. Apart from the tests the project needs (above), it holds:

- a second browser suite, in Python and Selenium, over the same pages as the Playwright suite;
- a comparison of the two suites: speed, failures and flaky tests over several runs;
- a code map: which tests run each module, function and site file, drawn as charts;
- mutation testing of the engine, the arithmetic every published number rests on;
- the run history of every suite on `main` and of every release build's browser tests.

It runs in a workflow of its own, after each run on `main`, weekly and by hand, never on a pull request. Contributors never need to touch it: a change that breaks a showcase test is the maintainer's to follow up. More on the wiki: [Testing showcase](https://github.com/agardelakos/traceconomics/wiki/Testing-showcase).

## Licence

Copyright 2026 agardelakos. Code: [Apache-2.0](LICENSE), with the notices in [NOTICE](NOTICE). Data published by this project: CC BY 4.0.
