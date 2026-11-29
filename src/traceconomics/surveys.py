"""The survey run: rebuild the survey tables, check them, then build a release, as one command.

`traceconomics surveys run [--silc] [--years ...] [--build]` runs, in one process:

1. `silc run` (with `--silc`): every archived EU-SILC year's tenure table;
2. `weights run`: every archived household budget survey year (or `--years`);
3. `check inputs`: the tables match the code and every file they were built from;
4. a release build (with `--build`), whose `store` step loads the new tables.

Why one command. These steps used to be joined by a playbook on a machine at home, waiting on each
over SSH. When that connection broke during `weights run` (an address change, a sleeping laptop),
the run finished on the server, but the check and the build never started and nothing said so. Run
here, in one process, the chain doesn't depend on anyone watching it.

Every ending sends exactly one message (email, or the outbox when email fails): the build's own
report when a build ran; a short summary when none was asked for; an alert naming the step when a
step failed or the run was refused. Silence would look the same as a run that never started.

The job's lock is held from the first step until the check has passed, under its own name, so the
daily run and the polls neither start between two steps nor change what the check reads; the daily
run waits for it as it waits for `weights run` (`job.SURVEY_RUNS`). The build takes the release
builds' lock itself, as every build does.

This module is not imported by the code that builds the tables, so changing it leaves their code
fingerprints alone (`local/survey_tables.py`).
"""

from __future__ import annotations

import json
import traceback
from collections.abc import Callable
from pathlib import Path

from traceconomics import job
from traceconomics.archive.store import Archive
from traceconomics.config import Config
from traceconomics.notify import notify

HOLDER = "surveys run"
FIRST_SURVEY_YEAR = 2008  # the first household budget survey whose public use file exists


def survey_years(archive: Archive) -> list[int]:
    """Every household budget survey year with a public use file in the archive."""
    return [y for y in range(FIRST_SURVEY_YEAR, 2100) if archive.latest("elstat", f"puf-hbs-{y}")]


def run(
    cfg: Config,
    config_path: Path | None = None,
    *,
    silc_first: bool = False,
    years: list[int] | None = None,
    build: bool = False,
    out: Callable[[str], None] = lambda line: print(line, flush=True),
) -> int:
    """Run the chain; return the exit code (0 when every step asked for passed).

    Prints one JSON line per year, as `silc run` and `weights run` do, and a line as each step
    starts, so the unit's journal shows where the run is.
    """
    asked = ", ".join(["silc run"] * silc_first + ["weights run", "check inputs"] + ["release build"] * build)

    def alert(subject: str, body: str) -> int:
        where = notify(cfg, f"ALERT: surveys run {subject}", f"{body}\n\nSteps asked for: {asked}.")
        out(f"surveys run {subject}. Alert sent to: {where}")
        return 1

    if build and cfg.release.site_dir is None:
        return alert("refused: no release is set up here", "--build needs release.site_dir in the config.")
    builds = job.lock_holder(cfg.release.releases_dir / job.LOCK_FILE)
    if builds is not None:
        return alert(
            "refused: a release build is running",
            f"A release build ({builds}) holds its lock. Its steps read the survey tables, so they "
            "must not change under it. Nothing was archived; try again once it has finished.",
        )
    try:
        lock = job.RunLock(cfg.archive_dir, holder=HOLDER).__enter__()
    except job.Locked as exc:
        return alert(
            f"refused: another run ({exc.holder}) holds the job's lock",
            f"{exc}\nNothing was archived; try again once it has finished.",
        )

    archive = Archive(cfg.archive_dir)
    done: dict[str, list[dict]] = {}
    step = ""
    try:
        if silc_first:
            step = "silc run"
            out(f"surveys run: {step}")
            from traceconomics.local import silc

            done[step] = silc.run(archive)
            for line in done[step]:
                out(json.dumps(line, ensure_ascii=False))
        step = "weights run"
        out(f"surveys run: {step}")
        from traceconomics.local import weights

        done[step] = weights.run(archive, years or survey_years(archive))
        for line in done[step]:
            out(json.dumps(line, ensure_ascii=False))
        step = "check inputs"
        out(f"surveys run: {step}")
        from traceconomics.local import inputs

        report = inputs.check(archive)
    except Exception:  # noqa: BLE001 - the run has no console: the alert is how anyone hears of it
        text = traceback.format_exc()
        out(text)
        return alert(f"failed at {step}", f"{_stored(done)}\n\n{step} raised:\n\n{text}")
    finally:
        lock.__exit__(None, None, None)

    if not report.ok:
        return alert(
            "failed at check inputs: the tables are stale",
            "No build was started: its `inputs` step would stop on these.\n\n"
            + "\n".join(f"STALE {p}" for p in report.problems)
            + f"\n\nFix: {report.fix}.\n\n{_stored(done)}",
        )
    out(f"check inputs: the survey tables match the code and their inputs ({len(report.checked)} sets)")

    if not build:
        where = notify(
            cfg,
            "survey tables rebuilt and checked",
            f"{_stored(done)}\n\ncheck inputs: every table matches the code and its inputs.\n"
            "No release build was asked for: the tables reach the site with the next one.",
        )
        out(f"surveys run done. Summary sent to: {where}")
        return 0

    step = "release build"
    out(f"surveys run: {step}")
    from traceconomics import release

    try:
        record = release.build(cfg, config_path, reason=f"survey tables rebuilt ({_counts(done)})")
    except Exception, SystemExit:  # noqa: BLE001 - a build that stops before its own report must still be heard of
        text = traceback.format_exc()
        out(text)
        return alert(f"failed at {step}", f"{_stored(done)}\n\nThe build raised before its own report:\n\n{text}")
    # The build has sent its own report: ready, failed, or (queued behind another build) to come.
    out(f"release build: {record['result']}{' ' + record['id'] if record.get('id') else ''}")
    return 0 if record["result"] in ("ok", "queued") else 1


def _counts(done: dict[str, list[dict]]) -> str:
    return ", ".join(f"{step.split()[0]} {len(lines)} years" for step, lines in done.items())


def _stored(done: dict[str, list[dict]]) -> str:
    """What the finished steps did, one line per step: how many years got a new copy."""
    if not done:
        return "No step finished: nothing was archived."
    lines = []
    for step, report in done.items():
        if step == "silc run":
            new = [r["year"] for r in report if r.get("result") == "stored"]
        else:
            new = [r["year"] for r in report if "stored" in (r.get("weights"), r.get("groups"), r.get("limits"))]
        years = [r["year"] for r in report]
        span = f"{min(years)}-{max(years)}" if years else "none"
        lines.append(f"{step}: {len(report)} years ({span}), new copies for {len(new)}")
    return "\n".join(lines)
