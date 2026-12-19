# How a release goes live

When ELSTAT or Eurostat publishes new price data, the site should show it the same day, with
nobody needing to be at a keyboard, and never with a wrong number. This page explains how a
release build decides by itself whether it may go live, and how we tested that decision.

**The switch.** Every build makes the decision; the setting `[release] auto_promote` says what
happens with it: <!-- gen: auto-promote -->`off`, `shadow` and `on`<!-- /gen -->. Off, a maintainer promotes every build;
in **shadow** mode, each build reports what it would have done and why, and a maintainer still
promotes it; on, a build that passes the rules goes live by itself. Which one production uses is a
deployment setting. History: production ran in shadow mode from 2026-11-20, so that its
decisions could be compared with a maintainer's on three release days. The first showed a missing
rule (a build that changed nothing a reader sees would have gone live); with that fixed, the switch
was turned on on 2026-12-19.

## From a publisher's release to a build

1. **Release days come from the publishers' own calendars**, read on every run (ELSTAT's web
   calendar and its yearly PDF for next year's dates; Eurostat's release calendar).
2. **On a release day, a poll checks for the new files**, Greek time, from the publishers'
   release time: <!-- gen: poll -->every 5 minutes from 12:00, at most 12 checks per topic before the daily run at 13:00<!-- /gen -->, one request per check. The signal is a new document on the publisher's page (ELSTAT) or a moved "last data
   update" time (Eurostat), not just a changed page. The daily run stays as the fallback, and
   alerts if a release day passes with nothing new.
3. **Between release days, a daily check looks for corrections.** Publishers sometimes replace a
   file in place, under the same address, on a day that isn't in any calendar; the next release
   would overwrite it again before anyone archived it. So on every day without a release, the daily
   run checks the files releases are built from: Eurostat's datasets by their "last data update"
   time (one small request each), and ELSTAT's publication pages with every file they list
   (<!-- gen: daily-check -->the CPI and HICP pages every day; the household budget survey page every 7 days<!-- /gen -->).
   A changed file is archived and starts a build like any other, which goes through the same
   checks and the same decision; a revised value already published holds it for a maintainer. It
   never counts as a release: only a document new to the page can stand for one that came early,
   so a correction can't hide a late release. A day where nothing changed sends no report.
4. **The new files are archived as received**, and a release build starts. Only a failed fetch
   of something the release is built from stops it (a data file, or the publisher's page that
   lists them): that run alerts and the next one tries again. A failure elsewhere (a calendar, a
   terms page) is reported, and the build goes ahead, naming what wasn't refreshed. A build that
   finds another one running is queued, not dropped. The survey tables (`weights run`, `silc run`) are
   never rebuilt beside a run or a build: they refuse to start, and a daily run that finds one going
   waits for it to finish, and alerts if it doesn't. `surveys run` rebuilds them on the server as one
   command (both runs, the check that the tables match their inputs, then a build if asked) and
   always ends with one message: the build's report, a summary, or an alert naming the step that
   failed.

## What a build checks

Each step must pass, or the build stops and nothing is published. The steps are listed in
`src/traceconomics/release.py`:

- **Our own inputs are current.** The tables we build from survey microdata must match the code and
  every file they were built from; stale tables stop the build at its first step.
- **The series are rebuilt** for every option combination, then **checked against official
  figures**: the Greek HICP rebuilt from Eurostat's sub-indices and weights (V1), the Greek CPI
  rebuilt from ELSTAT's item indices and weights (V1-CPI), the identities between combinations, and
  our own weights switch for a new year.
- **The site is built and tested**: site checks (translations, links, every figure typed into the
  text), the full browser suite on the built pages, then the files are uploaded as a private
  preview and the smoke tests run again there, against what the host really serves.

## The decision: promote, or hold and say why

A build that passed every step goes to production by itself only when **nothing but the
publishers' data changed** since the build production serves, and the numbers moved as they
normally do. The rules are in `src/traceconomics/release_decision.py`; each one that fails is a
reason to hold the build. As its docstring states them:

<!-- gen: docstring traceconomics.release_decision list 1 -->

- **The same code.** The build's git commit equals the production build's. Code reaches the
  machine only through a deploy, so a deploy's first build always holds, and so does a build whose
  commit can't be read.
- **The same own inputs.** The tables we build ourselves from the survey microdata (archive
  source `oet-local`) are the same archived files as in the production build, and no dataset
  appeared or went. A rebuilt table changes the numbers without any publisher releasing anything.
- **Bands only gain months.** The error bands (the archived table `hbs-bands-gr`) are the exception: the
  build's own `bands` step rebuilds them from the survey tables above and the publishers' prices,
  so every new month of prices gives a new bands file. Every row of production's bands file must be
  in the build's, unchanged; new rows (the new month) are data, like a new month of the series. On
  real builds the November 2026 CPI (built 2026-12-09) added 480 rows and changed none.
- **Something new.** At least one publisher file is new; otherwise there is nothing to publish.
- **Something a reader sees.** The site's data files differ from production's. A publisher file
  can be new and still feed no published number (a dataset only the archived comparisons read, a
  flash estimate's aggregates): such a build would put a site identical to production's live, a
  promote with its risks (upload, cache, the revert target moving on) and nothing for readers. Two
  things are left out of the comparison, because they describe the build rather than the data:
  `SHA256SUMS` (a digest of the other files) and, in each metadata file, `generated_at` and
  `manifest` (the build time and the input files read). The pages are not compared: with the same
  code they follow from the data files (the data page lists their sizes, which move with
  `manifest`). With other code the build holds anyway.
- **No revised value.** The default setting's annual rates that production published are all
  unchanged. Archived copies one release apart (ELSTAT's CPI tables 07 and 05, Eurostat's HICP
  for Greece, 2026-10 to 2026-11) revised none of about 555,000 values, so a revision is itself
  unusual and worth a look, whatever its size.
- **No month beyond a group's record.** For each household group, the gap between its annual rate
  and all households' rate, and the change of that gap from the month before, stay within the
  largest the group has had in the published history (2009 on; records from 0.39 to 3.39 points for
  the gap, 0.23 to 1.45 for its change, mostly set in 2022). Judged this way against the history so
  far, no month of 2023 to 2026 would have held. A month like 2022's holds for a look, which is the
  point. The records are read from production's own outputs, so a month the owner promotes after a
  hold becomes part of the history.
- **The text's figures still stand.** A past figure typed into the site's text that the data can't
  recompute names the archived datasets it rests on (`quoted_figures`); a change to one of them
  holds the build, so a person reads the sentence again. (Figures the data can recompute are
  checked by the build itself, step `check-figures`.)
- **Production is what its record says.** The production address serves the production build's
  own files; otherwise the comparison would be with the wrong build.

<!-- /gen -->

The rules lean towards holding: a hold costs one promote by hand, while a wrong "fine" puts a wrong
number live. A held build's email names every reason, as loudly as an alert. After an automatic
promote, the email names the build it replaced and the one command that goes back to it. That
build is always kept.

## How we know the checks catch a bad release

**Made-up data in every state real data pass through.** The first two release-day builds both
failed their browser tests, because the real data had moved into a state the made-up test data
never reached: the HICP a month behind the CPI, then catching up. Once it exposed a real bug, once
a test's wrong assumption. CI now builds and tests the site on made-up
data in each such state (`tests/sitedata.py --state`; the states are listed in
[Test strategy](Test-strategy#test-data-for-the-site)), so that kind of failure shows up in a pull
request instead.

**January, replayed on the archive.** January is the riskiest month: both publishers switch to a
new basket of weights, and the index is linked to the previous December. In November 2026 we replayed twelve past
Januaries (2015 to 2026) from the archived files, cut back to what was published on each release
day, and planted the two breaks that matter: the link at the wrong month, and last year's weights
kept.

- The wrong link failed the checks in every January.
- Last year's weights kept passed in half of them. A tolerance can't fix this: a correct January
  misses the official figure by up to 1.1e-4, a broken one by as little as 1.0e-4.
- So the checks now also fail on a structure no tolerance needs: a year whose weights equal the
  year before's (both publishers reweight every year), and a check that stops before the newest
  month we hold. Rerun with those, every broken January failed and every correct one passed (one
  V1 replay aside, an artefact of the replay: its finest level starts in January 2015, so that cut
  has no annual rate yet).

**The new checks are mutation-tested.** Before a check counts, the code it checks is broken on
purpose and the check must fail; where a break survived, the test was strengthened.

**Figures typed into the text.** A number written into a sentence doesn't follow the data. Every
such figure is listed (`site/src/i18n/figures-allow.json`), those the data can recompute are
recomputed in every build, and CI builds the site on two different made-up data sets: a figure
that comes out the same in both was typed in, not read from the data.

## What it doesn't do

- **Code never goes live by itself.** It reaches the build machine only through a deploy, and the
  first build after one always holds.
- **It never fits a number to an official one.** Differences from official figures are published
  and explained; the checks stop arithmetic and reading errors, not disagreement.
- **It doesn't publish part of a release early.** The whole build passes, or nothing goes out.

Test layers and what each proves: [Test strategy](Test-strategy).

---

_This page is kept in the repository, in [`wiki/How-a-release-goes-live.md`](https://github.com/agardelakos/traceconomics/blob/main/wiki/How-a-release-goes-live.md), and copied here automatically. Changes go through a pull request; an edit made here is replaced at the next update._
