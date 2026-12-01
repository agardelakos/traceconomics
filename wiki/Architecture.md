# Architecture

The pipeline is a Python package, `src/traceconomics/`. The website is a static Astro site in
`site/`. Data move in one direction, and each stage can be rebuilt from the one before it, except
the raw archive, which is the record.

## Data flow

```mermaid
flowchart LR
    P["Publishers' files<br/>(statistics office, Eurostat)"] -->|polite fetch| A["Raw archive<br/>append-only, as received"]
    M["Survey microdata<br/>(maintainer's machines only)"] --> L["local/<br/>group weights, error bands"]
    L -->|aggregates only| A
    A -->|parsers + format checks| S["Observation store<br/>Parquet + DuckDB, bitemporal cache"]
    S --> E["Engine<br/>COICOP tree, chain-linking, rates"]
    E --> O["Outputs<br/>Parquet, CSV"]
    O -->|export| D["Site data<br/>JSON, CSV"]
    D --> W["Static site<br/>Astro + Observable Plot"]
```

1. **Sources** (`sources/`). One adapter per publisher finds and fetches its files, beside the
   shared HTTP client and the watch on the publishers' reuse terms, which alerts when they change:

   <!-- gen: modules src/traceconomics/sources -->
   - `aade/`: AADE, Greece's Independent Authority for Public Revenue: its yearly statistics on personal income tax returns.
   - `base.py`: What every source adapter shares: a polite HTTP client and the run context.
   - `ec_empl.py`: The European Commission's labour market policy (LMP) database, run by DG EMPL.
   - `elstat/`: ELSTAT, the Hellenic Statistical Authority (statistics.gr).
   - `eurostat/`: Eurostat datasets, all countries: the HICP, the EU-SILC income limits and the consistency topic's tables.
   - `oet_local.py`: Read the weights tables that the local survey run writes (source `oet-local`) into the store.
   - `terms.py`: The publishers' reuse terms, watched for changes.

   <!-- /gen -->

   The shared client is polite by construction: one request at a time, a pause between requests,
   a User-Agent naming the project, retries with growing waits, `robots.txt` respected.
   Publishers' release calendars decide when the job runs. AADE's yearly workbooks are the
   exception to fetching: its CDN refuses requests from cloud servers, so they are downloaded by
   hand and added with `traceconomics import --source aade`, and `aade/` only names and parses
   them.

2. **Raw archive** (`archive/store.py`). Every file is stored exactly as received, with a manifest
   (URL, time, HTTP headers, SHA-256). A new snapshot is kept only when the content changed.
   Nothing is ever changed or deleted. It lives outside the repository, in a folder set by the
   config. Microdata datasets are listed as local-only (`archive/local_only.py`,
   `data/local_only.toml`) and every publishing or copying step refuses them.
3. **Observation store** (`store/`). Parsers read each archived file once into Parquet files,
   queried with DuckDB. It is a cache: `traceconomics store rebuild` gives it back from the archive.
   Which datasets are parsed, and how, is data, not code: `data/datasets.toml`, read by
   `catalog.py`.
4. **Engine** (`engine/`). The arithmetic, with no method choices: the COICOP tree with its leaves
   and parent fallback, chain-linking each year's index at December of the year before, and rates.
   `validate/` checks it against official figures before anything else uses it. Formulas and
   checks: [Price index methods](Price-index-methods).
5. **Topic code**, one package per topic:

   <!-- gen: modules src/traceconomics group_inflation -->
   - `group_inflation/`: Inflation by household group, built from the store and the local weights.

   <!-- /gen -->

   <!-- gen: modules src/traceconomics consistency -->
   - `consistency/`: Consistency of official figures: checks whether the official figures add up.

   <!-- /gen -->

   Each reads the store and writes its results as Parquet and CSV; for inflation by household
   group, that is weights timing, prices, indices, rates, contributions and every option
   combination. How the group weights are made:
   [Household group methods](Household-group-methods).

6. **Export** (`export/`). The small files the site reads: series, the calculator's inputs,
   category names in both languages, and the bibliography.
7. **Site** (`site/`). Static pages built at build time from those files. The browser computes
   nothing but the personal calculator.

Survey microdata are read only by `local/`, in memory, on the maintainer's own machines. Only
aggregates (spending shares by group, income limits, standard errors) go back into the archive, as
the project's own dataset, and from there into the store like any other source.

## The code, package by package

The [code reference](Code) lists every package and module with what its docstrings say, made from
the code on every wiki run, so it can't fall behind the way a table written here would.

## Bitemporal storage

Every row in the store is one value of one series for one period, as known from one archived
snapshot. It carries two times: when the source published it (`published_at`) and when we fetched
it (`retrieved_at`), plus the hash of the raw file it came from and the parser version that read
it.

A snapshot adds a row only where it differs from the previous snapshot of the same archived file:
a new value, a revised one, or a value that disappeared (a `withdrawn` row). Comparing within one
file matters because a dataset can be fed by many files (one per year, for some tables); a file for
one year must not "withdraw" values it never held.

So the store answers "what was known on a given date?" (`store/query.py`, `as_of`), revisions are
never lost, and flash and final estimates can sit side by side. A back series, computed after the
fact rather than published at the time, is flagged as such.

## Reproducibility

The same archive gives byte-identical outputs and site files on any machine, x86 or Arm. Four
rules keep it so:

- every query whose rows feed an output or a sum has an `ORDER BY` (row order changes the last
  digits of a floating-point sum);
- sums of products go through `local/fixed_sums.py`, which adds the terms one by one in a stated
  order, never through a matrix product: the BLAS library behind one picks its order of additions
  for the processor and the thread count (survey households are added in household-id order). So
  does every other float sum that feeds a survey table (a household's total spending, a parent
  code's spending, weighted counts), never a pandas reduction: pandas picks its own order and
  has changed it between releases, which would let a library upgrade move the last digit;
- text is written with `\n` line endings;
- Parquet is written through `group_inflation.output.parquet_connection()`, which uses one thread: DuckDB's
  row groups otherwise follow its per-thread chunks, so machines with different core counts would
  write different files.

Dependencies are pinned exactly and installed from hashed lock files, and production runs use a
container image pinned by digest, so builds run on the interpreter and libraries the tests ran on.

## Releases

A release build recomputes every series, runs the checks, writes the site's data, builds the site,
runs the browser tests on the built files, uploads it as a private preview, and runs the smoke
tests again on the preview, where the host's real headers apply. A failure holds the build back.
A build that passed then decides whether it may go live by itself: only when nothing but the
publishers' data changed and the numbers moved as they normally do; anything else waits for a
maintainer, with the reasons named. After a promote, the address is checked to serve that build's
own files. The rules, and how they were tested: [How a release goes live](How-a-release-goes-live).

## Publishing

Data are published as static files, not through a live database: Parquet for every option
combination, CSV for the default setting and for the index and rates of every setting, each value
with its source. The layout allows adding a query API without a rewrite.

---

_This page is kept in the repository, in [`wiki/Architecture.md`](https://github.com/agardelakos/traceconomics/blob/main/wiki/Architecture.md), and copied here automatically. Changes go through a pull request; an edit made here is replaced at the next update._
