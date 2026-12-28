"""The archive job: decide whether a run is due, run the sources, report.

The job is meant to be triggered every day (e.g. by Windows Task Scheduler)
and to do real work only when a release has happened since the last good
run: ELSTAT and Eurostat both publish at 12:00 Greek time, and the job runs
from 13:00. A day the computer was off is caught up at the next trigger and
reported as missed. A run where a release input failed doesn't count as good,
so the next trigger tries again; a failure of a source that feeds no release
input (a calendar, a terms page) is reported, but the run counts as good and
its release build goes ahead. So does one where only the server of a source that
may lag (`release.MAY_LAG`) was down: its archived copy stands in.

A release day must bring its release. Each topic (ELSTAT's CPI, Eurostat's
HICP, ...) keeps the last release day whose files arrived with new content
(`release_confirmed` in the state). A later release day of that topic is
awaited until they do: every run after it is due, and every run that brings
nothing for it raises an alert. Without this, a release published after the
13:00 run passed as a quiet "0 new" day and the site kept last month's data
until someone noticed.

On a day with no run due, the daily check (`[fetch] daily_check`) looks for what
changed off the calendars: a publisher's file corrected in place between release
days would otherwise be overwritten by the next release before it was archived.
What it archives starts a release build like any run's new data, but never
counts as a release. A quiet check sends no email; the heartbeat shows it ran.
"""

from __future__ import annotations

import json
import os
import time as clock
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from traceconomics import analytics, backup, heartbeat
from traceconomics.archive.store import Archive, iso, stamp, utc_now
from traceconomics.checks import FormatError
from traceconomics.config import Config
from traceconomics.notify import notify
from traceconomics.sources import ec_empl, elstat, eurostat, terms
from traceconomics.sources.base import FetchError, HttpClient, RunContext
from traceconomics.sources.elstat import history as elstat_history

STATE_FILE = "state/state.json"
LOCK_FILE = "state/run.lock"
STALE_LOCK = timedelta(hours=6)
# The commands that rebuild the survey tables (weights, groups, limits, SILC tenure) take the job's
# lock too: they write into the archive, and the daily run and a release build read what they wrote.
# `surveys run` holds it across its silc run, weights run and check inputs.
SURVEY_RUNS = ("weights run", "silc run", "surveys run")
# How long a due run waits for a survey run before it gives up and alerts. `weights run` took about
# 8 minutes for 2008-2024 and `silc run` 1.5 minutes (2026-11); an hour leaves room for more survey
# years and stays well under STALE_LOCK. It waits rather than skips: on a release day the poll stops
# at the run time, so a skipped run would leave the release to the next day.
SURVEY_WAIT = timedelta(hours=1)
LOCK_RETRY = timedelta(seconds=30)
# Cloudflare keeps exact visit-count rows for 7 days: alert while there are still a few left.
ANALYTICS_ALERT_DAYS = 4
# Both publishers release at 12:00 Greek time (Eurostat at 11:00 Central European Time, ELSTAT at
# 12:00 local): a release build counts its time to go live from there.
RELEASE_TIME = time(12, 0)


# -- state (a rebuildable cache next to the archive) ------------------------


def load_state(root: Path) -> dict:
    """The job's state saved under the archive root, or an empty dict if there is none yet."""
    path = root / STATE_FILE
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(root: Path, state: dict) -> None:
    """Write the job's state under the archive root, atomically (a temporary file, then a rename)."""
    path = root / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


class Locked(Exception):
    """Another run holds the lock.

    `holder` names what holds it ("unknown" for a lock written before locks named their holder),
    `waited` says whether the run waited for it first, and `alert` whether an alert went out.
    """

    def __init__(self, message: str, holder: str | None = None, waited: bool = False):
        super().__init__(message)
        self.holder = holder
        self.waited = waited
        self.alert = False


def lock_holder(path: Path) -> str | None:
    """What holds the lock file at `path`: its holder's name, or None if it is missing or stale.

    A lock older than STALE_LOCK was left by a run that died, so it holds nothing. A lock written as
    a bare process id (before locks named their holder) reads as "unknown".
    """
    try:
        age = datetime.now(UTC).timestamp() - path.stat().st_mtime
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    if age >= STALE_LOCK.total_seconds():
        return None
    try:
        holder = json.loads(text).get("holder")
    except ValueError, AttributeError:
        holder = None
    return holder if isinstance(holder, str) and holder else "unknown"


def _sleep(seconds: float) -> None:
    clock.sleep(seconds)


class RunLock:
    """Stops two runs (say, a scheduled and a manual one) from writing at once.

    The lock file names its `holder`, with the process id and the start time. A run that finds the
    lock held raises Locked at once, unless the holder is one of `wait_for`: then it tries again
    every `every` until `wait` has passed, and raises Locked (with `waited`) only after that.
    """

    def __init__(
        self,
        root: Path,
        holder: str = "archive run",
        wait_for: tuple[str, ...] = (),
        wait: timedelta = timedelta(0),
        every: timedelta = LOCK_RETRY,
    ):
        self.path = root / LOCK_FILE
        self.holder = holder
        self.wait_for = wait_for
        self.every = every
        self.tries = 1 + int(wait / every) if wait_for else 1

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(self.tries):
            holder = lock_holder(self.path)
            if holder is None:
                break
            if holder not in self.wait_for or attempt == self.tries - 1:
                raise Locked(f"another run ({holder}) holds {self.path}", holder, waited=attempt > 0)
            _sleep(self.every.total_seconds())
        self.path.unlink(missing_ok=True)  # missing, or stale: left by a run that died
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        record = {"holder": self.holder, "pid": os.getpid(), "started": iso(utc_now())}
        os.write(fd, json.dumps(record).encode())
        os.close(fd)
        return self

    def __exit__(self, *exc):
        self.path.unlink(missing_ok=True)


@contextmanager
def _daily_lock(config: Config, root: Path) -> Iterator[RunLock]:
    """The job's lock for a due run: it waits for a survey run holding it, and alerts if that never ends."""
    try:
        lock = RunLock(root, wait_for=SURVEY_RUNS, wait=SURVEY_WAIT).__enter__()
    except Locked as exc:
        if exc.waited:
            minutes = int(SURVEY_WAIT.total_seconds() // 60)
            notify(
                config,
                f"ALERT: archive run skipped: {exc.holder} held the lock for {minutes} minutes",
                f"The archive run waited {minutes} minutes for `{exc.holder}` to finish, then gave up.\n"
                f"{exc}\n\nIf that command is no longer running, its lock is left over: delete the "
                "lock file, then run `traceconomics archive`.",
            )
            exc.alert = True
        raise
    try:
        yield lock
    finally:
        lock.__exit__(None, None, None)


# -- when to run ------------------------------------------------------------


@dataclass(frozen=True)
class Due:
    """Whether a run is due, the release days it covers, those missed on the day, and why."""

    due: bool
    release_days: list[date]  # release days since the last good run
    missed: list[date]  # of those, days with no run on the day itself
    reason: str


def all_release_dates(state: dict, config: Config) -> set[date]:
    """Every known release day: those read from the calendars and those added in the config."""
    days = {date.fromisoformat(d) for ds in state.get("release_dates", {}).values() for d in ds}
    return days | set(config.extra_release_dates)


TOPIC_NAMES = {
    "elstat-cpi": "ELSTAT's CPI",
    "elstat-hicp": "ELSTAT's HICP",
    "elstat-hbs": "ELSTAT's household budget survey",
    "eurostat-hicp": "Eurostat's HICP",
}


def awaited(state: dict, through: date) -> dict[str, list[date]]:
    """Per topic, its release days up to `through` whose files haven't arrived yet.

    A topic with no confirmed day yet (state from before this rule, or a topic new to the
    calendar) counts from the last good run: what came before it is taken as arrived."""
    confirmed = state.get("release_confirmed", {})
    floor = state.get("last_good_run")
    out = {}
    for topic, days in state.get("release_dates", {}).items():
        since = confirmed.get(topic, floor)
        if since is None:
            continue
        waiting = sorted(d for d in map(date.fromisoformat, days) if date.fromisoformat(since) < d <= through)
        if waiting:
            out[topic] = waiting
    return out


def check_due(state: dict, config: Config, now: datetime, out_today: bool = False) -> Due:
    """Whether a run is due at `now` (timezone-aware, in the job's timezone).

    `out_today`: the poll has seen today's release, so today counts as released before the run time.
    """
    today, after_hour = now.date(), now.time() >= config.run_after or out_today
    last = state.get("last_good_run")
    if last is None:
        return Due(True, [], [], "first run")
    last_day = date.fromisoformat(last)
    through = today if after_hour else today - timedelta(days=1)
    late = {d for days in awaited(state, through).values() for d in days}
    pending = sorted({d for d in all_release_dates(state, config) if last_day < d <= through} | late)
    if not pending:
        return Due(False, [], [], "no release since the last good run")
    ran_on = {date.fromisoformat(r) for r in state.get("run_days", [])}
    missed = [d for d in pending if d < today and d not in ran_on]
    if pending[-1] == today:
        reason = "release day"
    elif all(d <= last_day for d in pending):
        reason = "waiting for a late release"
    else:
        reason = "catching up"
    return Due(True, pending, missed, reason)


def confirm_releases(
    state: dict,
    ctx: RunContext,
    through: date,
    now: datetime,
    floor: str | None,
    early: bool = False,
    blocked: bool = False,
) -> None:
    """Confirm each topic's awaited release days if this run brought its files, else alert.

    A topic whose files came has its confirmed day moved to its awaited release days. Otherwise
    the run alerts, and the days stay awaited, so the next run is due again.

    `floor` is the last good run before this one: topics without a confirmed day start there.
    `early`: a run the poll started before the run time. Today's release days of other topics
    aren't late yet (the poll goes on, and the run at the run time alerts if they don't come).
    `blocked`: a release input failed to fetch, which is reported as such instead of a late release."""
    confirmed = state.setdefault("release_confirmed", {})
    for topic in state.get("release_dates", {}):
        confirmed.setdefault(topic, floor or through.isoformat())
    for topic, days in awaited(state, through).items():
        if topic in ctx.brought:
            confirmed[topic] = days[-1].isoformat()
        elif not blocked:  # a failed release input is reported as such; the days stay awaited
            days = [d for d in days if not (early and d == now.date())]
            if not days:
                continue
            name = TOPIC_NAMES.get(topic, topic)
            ctx.alerts.append(
                f"{name}: release day {', '.join(d.isoformat() for d in days)}, but no new file by "
                f"{now:%H:%M}. It stays due: every daily run tries again until the files arrive "
                "(or run `traceconomics archive --force` once they're out)."
            )


# -- one run ----------------------------------------------------------------


def run(
    config: Config,
    *,
    force: bool = False,
    dry_run: bool = False,
    now: datetime | None = None,
    out_today: bool = False,
) -> dict:
    """One archive run.

    Its result is "ok", "ok-with-failures" (nothing that failed blocks a release, by
    `release.blocking`: the run counts as good and a release build goes ahead) or "failures" (a
    release input failed: no build, and the run stays due).

    `out_today`: started by the poll, which saw today's release before the run time; today's
    release days count as released.
    """
    from traceconomics import release  # imports this module; loaded only when needed

    tz = ZoneInfo(config.timezone)
    now = now or datetime.now(tz)
    root = config.archive_dir
    archive = Archive(root)
    state = load_state(root)
    due = check_due(state, config, now, out_today)
    started = utc_now()

    if not (due.due or force):
        record: dict[str, Any] = {"started": iso(started), "result": "not-due", "reason": due.reason}
        check = None
        if config.daily_check:
            check = RunContext(
                archive=archive,
                http=HttpClient(config.user_agent, config.request_pause_seconds),
                today=now.date(),
                dry_run=dry_run,
            )
        if dry_run:
            if check is not None:
                _run_check(check, state)
                record["planned"] = check.planned
            return record
        # The check writes into the archive like a due run, so it waits for a survey run the same way.
        with _daily_lock(config, root) if check is not None else RunLock(root):
            if check is not None:
                _run_check(check, state)
            visits = export_analytics(config, archive, state, now)
            downloads = export_analytics(config, archive, state, now, analytics.DOWNLOADS)
            save_state(root, state)
        record["analytics"], record["downloads"] = visits, downloads
        build = _report_check(config, now, archive, state, check, record) if check is not None else None
        if record.get("check", {}).get("stored") or visits.get("stored") or downloads.get("stored"):
            record["backup"] = backup.sync(root)
        record["heartbeat"] = heartbeat.send(record)
        if build:
            record["release"] = stamp(build[1])
        archive.append_run(record)
        if build:
            built = release.build(config, reason=build[0], now=build[1], released=None)
            record["release"] = built["id"] or "queued"
        return record

    early = now.time() < config.run_after
    released_through = now.date() if out_today or not early else now.date() - timedelta(days=1)
    ctx = RunContext(
        archive=archive,
        http=HttpClient(config.user_agent, config.request_pause_seconds),
        today=now.date(),
        released_through=released_through,
        dry_run=dry_run,
    )
    if dry_run:
        _run_sources(ctx, state)
        return {"result": "dry-run", "due": due.reason, "planned": ctx.planned}

    with _daily_lock(config, root):
        archive.clean_tmp()
        floor = state.get("last_good_run")
        _run_sources(ctx, state)
        blocked = release.blocking(ctx.failed, ctx.outages)
        confirm_releases(state, ctx, released_through, now, floor, early=early and out_today, blocked=bool(blocked))
        visits = export_analytics(config, archive, state, now)
        downloads = export_analytics(config, archive, state, now, analytics.DOWNLOADS)
        # Only a failure that leaves a release input stale makes a run not good: one that feeds
        # nothing is reported, but it mustn't hold back a release or keep every later run due.
        good = not blocked
        run_days = set(state.get("run_days", []))
        run_days.add(now.date().isoformat())
        state["run_days"] = sorted(run_days)[-400:]
        if good:
            state["last_good_run"] = released_through.isoformat()
        save_state(root, state)

    stored = [r for r in ctx.results if r.status == "stored"]
    unchanged = [r for r in ctx.results if r.status == "unchanged"]
    to_back_up = archive.stored_since(state.get("backup_mark"))
    report = render_report(config, now, due, force, stored, unchanged, ctx, to_back_up, blocked)
    flag = "ALERT: " if (ctx.failures or ctx.alerts) else ""
    subject = f"{flag}archive run {now.date().isoformat()}: {len(stored)} new, {len(ctx.failures)} failed"
    sent_to = notify(config, subject, report)
    record = {
        "started": iso(started),
        "finished": iso(utc_now()),
        "result": "failures" if not good else "ok-with-failures" if ctx.failures else "ok",
        "reason": "forced" if force and not due.due else due.reason,
        "release_days": [d.isoformat() for d in due.release_days],
        "missed": [d.isoformat() for d in due.missed],
        "stored": len(stored),
        "unchanged": len(unchanged),
        "failures": ctx.failures,
        "alerts": len(ctx.alerts),
        "report": sent_to,
        "analytics": visits,
        "downloads": downloads,
    }
    if stored or visits.get("stored") or downloads.get("stored"):
        record["backup"] = backup.sync(root)
    record["heartbeat"] = heartbeat.send(record)
    build = _build_wanted(config, archive, stored, ctx, "new data: ") if good else None
    if build:
        # The build's id is its start time: named in the run's record before the build starts,
        # so the log matches a run to its build even if the build never finishes.
        record["release"] = stamp(build[1])
    archive.append_run(record)
    if build:
        reason, build_at = build
        released = released_at(due, now.tzinfo)
        built = release.build(config, reason=reason, now=build_at, released=released)
        # None: another build was running, so this one is queued and starts when that one ends.
        record["release"] = built["id"] or "queued"
    return record


def _build_wanted(config: Config, archive: Archive, stored, ctx: RunContext, why: str) -> tuple[str, datetime] | None:
    """The release build a run's new files call for, as (reason, start time), or None.

    None when release builds are off or no new file feeds the store. The reason starts with `why`,
    names the new inputs and any dataset that failed to refresh."""
    from traceconomics import release  # imports this module; loaded only when needed

    if not config.release.enabled:
        return None
    new_inputs = release.feeds_store(archive, stored)
    if not new_inputs:
        return None
    reason = why + ", ".join(sorted(set(new_inputs)))
    if ctx.failed:
        reason += "; not refreshed: " + ", ".join(sorted({f"{s}/{d}" for s, d in ctx.failed}))
    return reason, utc_now()


# -- the daily check: what changed off the calendars ---------------------------


def _run_check(ctx: RunContext, state: dict) -> None:
    """Check the release inputs for changes made between release days, and archive what changed.

    Eurostat's and DG EMPL's live datasets (one small request each, a download only when the
    "last data update" moved) and ELSTAT's publication pages with every document they list
    (`elstat.check`). Nothing else: calendars, terms pages and the microdata catalogue wait for
    the next due run. Nothing it brings counts as a release: the release days stay with the
    calendars, the poll and the due runs.
    """
    elstat.check(ctx, state)
    for dataset in eurostat.LIVE:
        eurostat.check_and_fetch(ctx, dataset)
    for dataset in ec_empl.LIVE:
        eurostat.check_and_fetch(ctx, dataset, source=ec_empl.SOURCE, api=ec_empl.API, agency="EMPL")


def _report_check(
    config: Config, now: datetime, archive: Archive, state: dict, ctx: RunContext, record: dict
) -> tuple[str, datetime] | None:
    """Record the daily check in the run's record, email when it found something, and say which build it calls for.

    A quiet check (nothing new, nothing failed) sends no email: the heartbeat shows it ran. A
    failed release input that blocks (`release.blocking`) calls for no build, as on a due run:
    the store would miss a refresh.
    """
    from traceconomics import release  # imports this module; loaded only when needed

    stored = [r for r in ctx.results if r.status == "stored"]
    unchanged = [r for r in ctx.results if r.status == "unchanged"]
    record["check"] = {"stored": len(stored), "unchanged": len(unchanged), "failures": ctx.failures}
    if not (stored or ctx.failures):
        return None
    blocked = release.blocking(ctx.failed, ctx.outages)
    why = Due(False, [], [], "the daily check between release days, for files changed off the calendars")
    report = render_report(
        config, now, why, False, stored, unchanged, ctx, archive.stored_since(state.get("backup_mark")), blocked
    )
    flag = "ALERT: " if ctx.failures else ""
    subject = f"{flag}daily check {now.date().isoformat()}: {len(stored)} new, {len(ctx.failures)} failed"
    record["check"]["report"] = notify(config, subject, report)
    return None if blocked else _build_wanted(config, archive, stored, ctx, "off-calendar change: ")


def released_at(due: Due, tz) -> datetime | None:
    """When the newest release day this run covers was released.

    None for a run on no release day (forced, or the first run).
    """
    if not due.release_days:
        return None
    return datetime.combine(max(due.release_days), RELEASE_TIME, tzinfo=tz).astimezone(UTC)


# -- the poll: on a release day, start the run as soon as the release is out -----

POLL_KEPT_DAYS = 31
FetchErrors = (FetchError, FormatError)


def _poll_check(topic: str, archive: Archive, http) -> list[str]:
    """What shows the topic's release is out (new document IDs, a moved update time); empty: not yet."""
    if topic == "eurostat-hicp":
        return eurostat.hicp_updated(archive, http)
    return elstat.new_documents(archive, http, topic.removeprefix("elstat-"))


def pollable(topic: str) -> bool:
    """Whether the poll can tell that a topic's release is out (Eurostat's HICP, or an ELSTAT page it watches)."""
    return topic == "eurostat-hicp" or topic.removeprefix("elstat-") in elstat.PAGES


def poll(config: Config, *, now: datetime | None = None) -> dict:
    """Run the job at once if today's release is already out, instead of waiting for the run time.

    Only on a release day, between the release time and the run time: it checks whether the
    release is out, and if it is, runs the job then.

    Meant to be triggered every 5 minutes from 12:00 to 12:55 Greek time: at most 12 requests to
    each awaited topic's page an hour (and its host's robots.txt), and none on other days or once
    the topic's files are in. The run at the run time stays the fallback, and still alerts if a
    release never comes. Each check is logged in the job's state (`polls`), so the real release
    times build up a record.
    """
    tz = ZoneInfo(config.timezone)
    now = now or datetime.now(tz)
    if not (RELEASE_TIME <= now.time() < config.run_after):
        return {"result": "outside the poll window"}
    root = config.archive_dir
    state = load_state(root)
    waiting = sorted(t for t, days in awaited(state, now.date()).items() if days[-1] == now.date() and pollable(t))
    if not waiting:
        return {"result": "no release awaited today"}
    archive = Archive(root)
    http = HttpClient(config.user_agent, config.request_pause_seconds)
    out: dict[str, list[str] | str] = {}
    with RunLock(root):  # a run in progress fetches the files anyway: the poll skips (Locked)
        state = load_state(root)
        for topic in waiting:
            try:
                out[topic] = _poll_check(topic, archive, http)
            except FetchErrors as exc:
                out[topic] = f"failed: {exc}"
        log = state.setdefault("polls", {})
        log.setdefault(now.date().isoformat(), []).append({"at": now.strftime("%H:%M"), **out})
        for day in sorted(log)[:-POLL_KEPT_DAYS]:
            del log[day]
        save_state(root, state)
    out_now = sorted(t for t, seen in out.items() if isinstance(seen, list) and seen)
    if not out_now:
        return {"result": "not out yet", "checked": out}
    record = run(config, now=now, out_today=True)
    return {"result": "out", "checked": out, "run": record.get("result"), "release": record.get("release")}


def export_analytics(
    config: Config, archive: Archive, state: dict, now: datetime, feed: analytics.Feed = analytics.VISITS
) -> dict:
    """Copy the finished days of one feed (visit or download counts) into the archive; alert if it falls behind.

    A failure doesn't fail the run (the sources are what the run is for), but Cloudflare keeps
    exact rows for a limited time (``feed.kept_days``), so after ANALYTICS_ALERT_DAYS missing days
    an email goes out.
    """
    today = now.astimezone(UTC).date()
    if feed.state_key not in state:
        # The state is a rebuildable cache: the latest finished day in the archive came last (a
        # manual export of one day may be stored after later ones, or be today's, not yet over).
        days = [
            d
            for s in archive.snapshots(analytics.SOURCE, feed.dataset)
            if (d := archive.manifest(s).get("day")) and date.fromisoformat(d) < today
        ]
        if days:
            state[feed.state_key] = max(days)
    result = analytics.export(archive, state, today, feed=feed)
    if result.get("result") == "failed":
        through = state.get(feed.state_key)
        behind = (today - date.fromisoformat(through)).days - 1 if through else None
        if behind is None or behind >= ANALYTICS_ALERT_DAYS:
            missing = "no day copied yet" if behind is None else f"{behind} days not copied"
            only = "" if feed is analytics.VISITS else f" --feed {feed.name}"
            result["alert"] = notify(
                config,
                f"ALERT: analytics export ({feed.name}) failing, {missing}",
                f"The {feed.name} export failed: {result.get('error')}\n\nCloudflare keeps exact rows for "
                f"{feed.kept_days} days. Last day copied: {through or 'none'}. Fix the cause (a 401 or 403 means "
                f"the token expired, was revoked or lacks a permission), then run "
                f"`traceconomics analytics export{only}`.\n",
            )
    return result


def _run_sources(ctx: RunContext, state: dict) -> None:
    """ELSTAT first (nobody else keeps its files), then Eurostat and DG EMPL, then the terms pages.

    AADE is not fetched here: its CDN refuses requests from cloud servers (HTTP 403), and its
    workbooks feed the store, so every failed fetch would stop the release build. It publishes
    once a year, so its workbooks are downloaded by hand and added with `import --source aade`.
    """
    dates = state.setdefault("release_dates", {})
    found = elstat.run(ctx, state)
    for topic, days in found.dates.items():
        key = f"elstat-{topic}"
        # For a year the calendar covers in full, its future days replace the ones known before,
        # so a release ELSTAT moved isn't kept as a release day that never comes. Past days stay:
        # the late-release check reads them.
        kept = [
            d
            for d in dates.get(key, [])
            if date.fromisoformat(d) <= ctx.today or date.fromisoformat(d).year not in found.years
        ]
        merged = sorted({*kept, *(d.isoformat() for d in days)})
        if merged:
            dates[key] = merged
    euro_dates = eurostat.run(ctx, state)
    if euro_dates:
        dates["eurostat-hicp"] = sorted({*dates.get("eurostat-hicp", []), *(d.isoformat() for d in euro_dates)})
    ec_empl.run(ctx)
    terms.run(ctx)


def render_report(config, now, due, force, stored, unchanged, ctx, to_back_up, blocked=()) -> str:
    """The text of a run's report: why it ran, alerts, failures, notes, files stored and files to back up.

    `blocked`: the failed datasets (`source/dataset`) that stop the release build. The failures
    are split into those and the rest, which don't stop it.
    """
    lines = [
        f"Archive run at {now:%Y-%m-%d %H:%M} ({config.timezone}).",
        f"Why: {'forced by hand' if force and not due.due else due.reason}.",
    ]
    if due.release_days:
        lines.append("Release days covered: " + ", ".join(d.isoformat() for d in due.release_days))
    if due.missed:
        lines.append("MISSED (no run on the day): " + ", ".join(d.isoformat() for d in due.missed))
    keys = [f"{s}/{d}" for s, d in ctx.failed]
    stops = [msg for msg, key in zip(ctx.failures, keys, strict=True) if key in blocked]
    rest = [msg for msg, key in zip(ctx.failures, keys, strict=True) if key not in blocked]
    if rest:
        then = "they alone don't stop a release build" if stops else "a release build goes ahead"
        why = "These feed no release input, or their publisher's server is down and the archived copy stands in"
        rest = [f"{why}: {then}, and each is tried again on the next due run.", *rest]
    sections = (
        ("ALERTS", ctx.alerts),
        ("FAILURES, blocking the release", stops),
        ("FAILURES, not blocking", rest),
        ("NOTES", ctx.notes),
    )
    for title, items in sections:
        if items:
            lines += ["", f"{title}:"] + [f"- {x}" for x in items]
    lines += ["", f"New files stored: {len(stored)}. Checked and unchanged: {len(unchanged)}."]
    lines += [f"- {r.source}/{r.dataset}" for r in stored]
    lines += [
        "",
        f"Archive folder: {config.archive_dir}",
        f"Files to back up (stored since the last `traceconomics backup-done`): {len(to_back_up)}",
    ]
    lines += [f"- {r['path']}" for r in to_back_up[:200]]
    if len(to_back_up) > 200:
        lines.append(f"- ... and {len(to_back_up) - 200} more (see `traceconomics status`)")
    return "\n".join(lines)


def fetch_history(config: Config, years: list[int], *, pause_seconds: float, dry_run: bool = False) -> dict:
    """One-off: archive past years of ELSTAT's CPI table 07, slowly, and report like a run."""
    root = config.archive_dir
    archive = Archive(root)
    started = utc_now()
    today = datetime.now(ZoneInfo(config.timezone)).date()
    ctx = RunContext(
        archive=archive,
        http=HttpClient(config.user_agent, pause_seconds),
        today=today,
        released_through=today,
        dry_run=dry_run,
    )
    if dry_run:
        elstat_history.fetch_years(ctx, years)
        return {"result": "dry-run", "planned": ctx.planned}

    with RunLock(root):
        archive.clean_tmp()
        notes = elstat_history.fetch_years(ctx, years)

    stored = [r for r in ctx.results if r.status == "stored"]
    to_back_up = archive.stored_since(load_state(root).get("backup_mark"))
    lines = [f"One-off fetch of past CPI table 07 files for {', '.join(map(str, years))}.", ""]
    for title, items in (("ALERTS", ctx.alerts), ("FAILURES", ctx.failures)):
        if items:
            lines += [f"{title}:"] + [f"- {x}" for x in items] + [""]
    lines += [f"- {n}" for n in notes]
    lines += [
        "",
        f"New files stored: {len(stored)}.",
        f"Archive folder: {config.archive_dir}",
        f"Files to back up (stored since the last `traceconomics backup-done`): {len(to_back_up)}",
    ]
    lines += [f"- {r['path']}" for r in to_back_up[:200]]
    flag = "ALERT: " if (ctx.failures or ctx.alerts) else ""
    sent_to = notify(config, f"{flag}history fetch: {len(stored)} new, {len(ctx.failures)} failed", "\n".join(lines))
    record = {
        "started": iso(started),
        "finished": iso(utc_now()),
        "result": "ok" if not ctx.failures else "failures",
        "reason": "history fetch, CPI table 07 " + ",".join(map(str, years)),
        "stored": len(stored),
        "unchanged": len([r for r in ctx.results if r.status == "unchanged"]),
        "failures": ctx.failures,
        "alerts": len(ctx.alerts),
        "report": sent_to,
    }
    archive.append_run(record)
    return record


def mark_backup_done(config: Config) -> str:
    """Record now as the backup mark in the job's state, and return it as an ISO time.

    Files stored after it count as not yet backed up.
    """
    state = load_state(config.archive_dir)
    state["backup_mark"] = iso(utc_now())
    save_state(config.archive_dir, state)
    return state["backup_mark"]
