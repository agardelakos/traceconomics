from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from traceconomics import job
from traceconomics.archive.store import Archive, stamp
from traceconomics.config import Config
from traceconomics.sources import base, ec_empl, eurostat

pytestmark = pytest.mark.integration

ATH = ZoneInfo("Europe/Athens")
FIX = Path(__file__).parent / "fixtures"


def cfg(tmp_path, **kw):
    return Config(archive_dir=tmp_path / "archive", user_agent="test", **kw)


def at(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=ATH)


def state_with(dates, last):
    return {"release_dates": {"elstat-cpi": [d.isoformat() for d in dates]}, "last_good_run": last}


# -- when a run is due ------------------------------------------------------


def test_first_run_is_due(tmp_path):
    """PY-JOB-001: the first run is always due

    Given no job state (no good run yet)
    When the scheduled job checks whether a run is due, in the morning before the run time
    Then a run is due
    """
    assert job.check_due({}, cfg(tmp_path), at(2026, 10, 18, 9)).due


@pytest.mark.parametrize("hh, mm, due", [(12, 59, False), (13, 0, True)], ids=["12:59", "13:00"])
def test_release_day_due_only_after_run_time(tmp_path, hh, mm, due):
    """PY-JOB-002: on a release day the run is due only from the run time

    Given a known release day after the last good run
    When the scheduled job checks that day, at 12:59 or at 13:00 Greek time
    Then at 12:59 no run is due
    And at 13:00 a run is due for that release day, with no missed days
    """
    s = state_with([date(2026, 11, 10)], "2026-10-18")
    d = job.check_due(s, cfg(tmp_path), at(2026, 11, 10, hh, mm))
    assert d.due is due
    if due:
        assert d.release_days == [date(2026, 11, 10)] and d.missed == []


def test_missed_release_day_is_caught_up_and_reported(tmp_path):
    """PY-JOB-003: a missed release day is caught up and reported as missed

    Given a release day that passed with no run since the last good run
    When the scheduled job checks two days later, before the run time
    And the run's report is written
    Then a run is due
    And that release day is listed as missed
    And the report has a MISSED line naming that day
    """
    s = state_with([date(2026, 11, 10)], "2026-10-18")
    c = cfg(tmp_path)
    now = at(2026, 11, 12, 8)
    d = job.check_due(s, c, now)
    assert d.due and d.missed == [date(2026, 11, 10)]
    ctx = SimpleNamespace(alerts=[], failures=[], failed=[], notes=[])
    report = job.render_report(c, now, d, False, [], [], ctx, [])
    assert "MISSED (no run on the day): 2026-11-10" in report.splitlines()


def test_not_due_without_release(tmp_path):
    """PY-JOB-004: no run is due without a release since the last good run

    Given a last good run on the latest known release day
    When the scheduled job checks the next day after the run time
    Then no run is due
    """
    s = state_with([date(2026, 11, 10)], "2026-11-10")
    assert not job.check_due(s, cfg(tmp_path), at(2026, 11, 11, 14)).due


def test_extra_dates_count(tmp_path):
    """PY-JOB-005: extra release dates in the configuration make a run due

    Given no known release dates but an extra release date in the configuration
    When the scheduled job checks on that date after the run time
    Then a run is due
    """
    s = state_with([], "2026-10-18")
    c = cfg(tmp_path, extra_release_dates=(date(2026, 10, 20),))
    assert job.check_due(s, c, at(2026, 10, 20, 14)).due


# -- whole runs against fake publishers -------------------------------------


class FakeHttp:
    """Serves fixtures instead of the network and records what was asked for."""

    def __init__(self, files):
        self.files = files
        self.requested = []

    def download(self, url, dest):
        self.requested.append(url)
        for key, content in self.files.items():
            if key in url:
                dest.write_bytes(content)
                return base.Response(url=url, status=200, headers={}, retrieved_at=base.utc_now())
        raise base.FetchError(f"{url}: 404")

    def get_bytes(self, url, tmp):
        self.download(url, tmp)
        data = tmp.read_bytes()
        tmp.unlink()
        return None, data


def eurostat_terms(terms=b"reuse allowed", banner=b""):
    """Eurostat's terms page as the watch reads it: the terms in their article element, a banner outside."""
    return (
        b"<html><body><div class='banner'>" + banner + b"</div>"
        b"<div class='journal-content-article '><p>" + terms + b"</p></div></body></html>"
    )


def fake_files():
    page = (FIX / "elstat_cpi_page.html").read_bytes()
    return {
        "/en/calendar": (FIX / "elstat_calendar.html").read_bytes(),
        "DKT87": page,
        "DKT90": page,
        "SFA05": page,
        "documentID=": b"xlsx bytes",
        "puf_en.jsp": (FIX / "elstat_puf_catalogue.html").read_bytes(),
        "eventsJson": (FIX / "eurostat_calendar.json").read_bytes(),
        "/dataflow/": (FIX / "eurostat_dataflow_prc_hicp_minr.xml").read_bytes(),
        "format=TSV": b"tsv.gz bytes",
        "prc_hicp_esms": b"<html><body><p>metadata</p></body></html>",
        "copyright-notice": eurostat_terms(),
        "legal-notice": b"<html><body><div class='ecl-col-l-9'><p>reuse allowed</p></div></body></html>",
        "annual-statistical-reports-natural-persons": (
            FIX / "aade_annual_reports_natural_persons_en.html"
        ).read_bytes(),
        "/sites/default/files/": b"xlsx bytes",
        "terms-use-iaprs-website": b"<html><body><p>use allowed if accurately reproduced</p></body></html>",
        "pneumatika": b"<html><body><div class='journal-content-article'><p>reuse allowed</p></div></body></html>",
        "Copyright_Reuse_Policy": b"%PDF terms",
    }


@pytest.fixture
def fake_http(monkeypatch):
    http = FakeHttp(fake_files())
    monkeypatch.setattr(job, "HttpClient", lambda *a, **k: http)
    return http


def outbox(c):
    return sorted((c.archive_dir / "outbox").iterdir(), key=lambda p: p.stat().st_mtime_ns)


def test_full_run_then_second_run_stores_nothing(tmp_path, fake_http):
    """PY-JOB-006: a full run stores the sources, and a second run stores nothing new

    Given fake publishers serving trimmed real pages and files
    When the scheduled job runs for the first time
    And a forced second run follows the same day
    Then the first run is ok with more than 10 files stored
    And its report in the outbox lists the files to back up
    And the second run is ok with nothing stored
    And Eurostat's and DG EMPL's data files were downloaded only once each, since their last update didn't change
    """
    c = cfg(tmp_path)
    first = job.run(c, now=at(2026, 10, 18, 14))
    assert first["result"] == "ok", first
    assert first["stored"] > 10
    assert "Files to back up" in outbox(c)[0].read_text(encoding="utf-8")

    second = job.run(c, now=at(2026, 10, 18, 15), force=True)
    assert second["stored"] == 0 and second["result"] == "ok"
    # Eurostat's "last data update" didn't change, so the big files weren't downloaded again.
    tsv = [u for u in fake_http.requested if "format=TSV" in u]
    assert len(tsv) == len(eurostat.LIVE) + len(eurostat.FROZEN) + len(ec_empl.LIVE)


def test_the_daily_run_never_asks_aade(tmp_path, fake_http):
    """PY-JOB-021: the daily run never asks AADE, so its CDN's refusal can't stop a release

    Given fake publishers that would serve AADE's statistics page, workbooks and terms page
    When the scheduled job runs
    Then the run is ok
    And no address on www.aade.gr was requested
    """
    c = cfg(tmp_path)
    assert job.run(c, now=at(2026, 10, 18, 14))["result"] == "ok"
    assert fake_http.requested
    assert not [u for u in fake_http.requested if "aade.gr" in u]


def test_changed_terms_raise_an_alert(tmp_path, fake_http):
    """PY-JOB-007: changed reuse terms raise an alert

    Given a first run that stored a publisher's reuse terms page
    When the page changes and a forced run follows
    Then the latest outbox message is an alert
    And it says the reuse terms changed
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    fake_http.files["copyright-notice"] = eurostat_terms(b"new terms")
    job.run(c, now=at(2026, 10, 18, 15), force=True)
    last = outbox(c)[-1]
    assert "alert" in last.name
    assert "Reuse terms changed" in last.read_text(encoding="utf-8")


# -- a release day must bring its release ------------------------------------


CPI_ROW = b'contentDay">12/02/26</td> <td class="contentIndicator"><a href="https://www.statistics.gr/documents/20181/daeaf450'


def cpi_release_on_nov_10(fake_http):
    """ELSTAT's calendar (the saved page, changed in memory) with its CPI row moved to 2026-11-10."""
    page = fake_http.files["/en/calendar"]
    assert page.count(CPI_ROW) == 1
    fake_http.files["/en/calendar"] = page.replace(CPI_ROW, CPI_ROW.replace(b"12/02/26", b"10/11/26"))


def report_of(c):
    return outbox(c)[-1].read_text(encoding="utf-8")


LATE_CPI = "ELSTAT's CPI: release day 2026-11-10, but no new file by 14:00"


def test_a_release_day_without_its_files_alerts_and_stays_due(tmp_path, fake_http):
    """PY-JOB-023: a release day whose files haven't changed raises an alert and stays due

    Given a first run that archived ELSTAT's CPI documents
    And ELSTAT's CPI release day on 2026-11-10
    When the 13:00 run that day finds every CPI document unchanged (the release is late)
    Then the run is ok, and its report alerts that the CPI release day brought no new file
    And the next day after 13:00 a run is due, waiting for the late release
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    r = job.run(c, now=at(2026, 11, 10, 14))
    assert r["result"] == "ok" and r["reason"] == "release day"
    assert LATE_CPI in report_of(c) and outbox(c)[-1].name.find("alert") >= 0
    d = job.check_due(job.load_state(c.archive_dir), c, at(2026, 11, 11, 14))
    assert d.due and d.reason == "waiting for a late release" and date(2026, 11, 10) in d.release_days


def test_late_files_end_the_wait_and_every_document_is_read_again(tmp_path, fake_http):
    """PY-JOB-024: the late release arriving the next day ends the wait; every document is read again

    Given a CPI release day on 2026-11-10 that brought no new file
    When ELSTAT's documents change and the next day's run happens
    Then that run downloads every document on the CPI page again, old IDs included (ELSTAT updates some in place)
    And its report has no late-release alert
    And the CPI's confirmed release day is 2026-11-10, and no run is due the day after
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    job.run(c, now=at(2026, 11, 10, 14))
    fake_http.files["documentID="] = b"xlsx bytes, the October release"
    asked = len(fake_http.requested)
    r = job.run(c, now=at(2026, 11, 11, 14))
    docs = {u.split("documentID=")[1].split("&")[0] for u in fake_http.requested[asked:] if "documentID=" in u}
    assert {"114858", "114862", "585410", "588584", "591429", "594835"} <= docs
    assert r["reason"] == "waiting for a late release" and "ELSTAT's CPI" not in report_of(c)
    state = job.load_state(c.archive_dir)
    assert state["release_confirmed"]["elstat-cpi"] == "2026-11-10"
    assert "elstat-cpi" not in job.awaited(state, date(2026, 11, 12))


def test_a_release_on_time_is_confirmed_without_an_alert(tmp_path, fake_http):
    """PY-JOB-025: a release day whose files arrive in time is confirmed, with no alert about it

    Given a first run that archived ELSTAT's CPI documents
    When ELSTAT's documents change and the 13:00 run on the CPI release day 2026-11-10 happens
    Then its report has no late-release alert
    And the CPI's confirmed release day is 2026-11-10, and no run is due the next day
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    fake_http.files["documentID="] = b"xlsx bytes, the October release"
    job.run(c, now=at(2026, 11, 10, 14))
    assert "ELSTAT's CPI" not in report_of(c)
    state = job.load_state(c.archive_dir)
    assert state["release_confirmed"]["elstat-cpi"] == "2026-11-10"
    assert "elstat-cpi" not in job.awaited(state, date(2026, 11, 11))


def test_a_page_edit_is_not_the_release(tmp_path, fake_http):
    """PY-JOB-026: a changed publication page with unchanged documents doesn't count as the release

    Given a first run that archived ELSTAT's CPI page and documents
    When on the CPI release day a document's title changes on the page, but no document changes
    Then the new page is stored
    And the report still alerts that the CPI release day brought no new file
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    page = fake_http.files["DKT87"]
    fake_http.files["DKT87"] = page.replace(b"User oriented quality report", b"User-oriented quality report")
    assert fake_http.files["DKT87"] != page
    job.run(c, now=at(2026, 11, 10, 14))
    stored = Archive(c.archive_dir).snapshots("elstat", "page-cpi")
    assert len(stored) == 2
    assert LATE_CPI in report_of(c)


def test_eurostat_hicp_release_days_without_new_files_alert(tmp_path, fake_http):
    """PY-JOB-027: Eurostat's HICP release days alert while the datasets' last data update stays the same

    Given a first run that archived Eurostat's HICP datasets
    And Eurostat's calendar with HICP release days on 2026-11-04 and 2026-11-18
    When the run on 2026-11-18 finds the datasets' "last data update" unchanged
    Then its report alerts that both HICP release days brought no new file
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    job.run(c, now=at(2026, 11, 18, 14))
    assert "Eurostat's HICP: release day 2026-11-04, 2026-11-18, but no new file" in report_of(c)


def test_eurostat_hicp_release_is_confirmed_when_its_files_change(tmp_path, fake_http):
    """PY-JOB-031: Eurostat's HICP release is confirmed once its last data update moves and its files change

    Given HICP release days on 2026-11-04 and 2026-11-18 that brought no new file
    When the datasets' last data update moves, their files change, and the next day's run happens
    Then the HICP's confirmed release day is 2026-11-18
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    job.run(c, now=at(2026, 11, 18, 14))
    flow = fake_http.files["/dataflow/"]
    fake_http.files["/dataflow/"] = flow.replace(b"2026-10-16T23:00:00+0200", b"2026-11-18T11:00:00+0100")
    assert fake_http.files["/dataflow/"] != flow
    fake_http.files["format=TSV"] = b"tsv.gz bytes, the October release"
    job.run(c, now=at(2026, 11, 19, 14))
    assert job.load_state(c.archive_dir)["release_confirmed"]["eurostat-hicp"] == "2026-11-18"


def test_state_from_before_the_rule_raises_nothing_for_past_days(tmp_path, fake_http):
    """PY-JOB-028: a job state written before this rule counts every past release day as arrived

    Given a job state with a CPI release day on 2026-11-10, a last good run that day, and no confirmed days
    When a forced run happens the next day with nothing new
    Then its report has no late-release alert
    And the CPI's confirmed release day starts at the last good run, 2026-11-10
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    s = job.load_state(c.archive_dir)
    s.pop("release_confirmed")
    s["release_dates"]["elstat-cpi"].append("2026-11-10")
    s["last_good_run"] = "2026-11-10"
    job.save_state(c.archive_dir, s)
    job.run(c, now=at(2026, 11, 11, 14), force=True)
    assert "but no new file" not in report_of(c)
    assert job.load_state(c.archive_dir)["release_confirmed"]["elstat-cpi"] == "2026-11-10"


def test_a_failed_run_reports_its_failure_not_a_late_release(tmp_path, fake_http):
    """PY-JOB-029: a run where a release input failed reports the failure, not a late release

    Given a CPI release day on 2026-11-10
    When that day's run fails on a release input (Eurostat's dataflow) and brings no new CPI file
    Then the report names the failure as blocking the release, but not a late release
    And the CPI release day is still awaited the next day
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    del fake_http.files["/dataflow/"]
    r = job.run(c, now=at(2026, 11, 10, 14))
    assert r["result"] == "failures" and "but no new file" not in report_of(c)
    assert "FAILURES, blocking the release:" in report_of(c)
    assert job.awaited(job.load_state(c.archive_dir), date(2026, 11, 11))["elstat-cpi"] == [date(2026, 11, 10)]


def test_the_run_log_names_the_release_build_before_it_starts(tmp_path, fake_http, monkeypatch):
    """PY-JOB-030: the run's line in runs.jsonl names the release build it starts

    Given release builds turned on, and a stand-in release build that records its start time
    When the scheduled job runs and stores new files
    Then the build is started with a start time
    And the run's line in runs.jsonl, written before the build starts, names the build by that time
    """
    c, _, _ = _follow_ups(tmp_path, monkeypatch)
    from traceconomics import release

    started = []

    def build(config, reason, now, released):
        started.append(now)
        assert Archive(c.archive_dir).runs()[-1]["release"] == stamp(now)  # logged already
        return {"id": stamp(now)}

    monkeypatch.setattr(release, "build", build)
    job.run(c, now=at(2026, 10, 18, 14))
    assert len(started) == 1
    assert Archive(c.archive_dir).runs()[-1]["release"] == stamp(started[0])


def test_a_banner_on_the_terms_page_is_a_note_not_an_alert(tmp_path, fake_http):
    """PY-JOB-022: a change outside the terms block is stored and noted, without an alert

    Given a first run that stored Eurostat's reuse terms page
    When a maintenance banner appears outside the terms block and a forced run follows
    Then the new copy of the page is stored
    And no alert of the run is about the terms
    And the report has a note that the terms block is the same
    """
    c = cfg(tmp_path)
    first = job.run(c, now=at(2026, 10, 18, 14))
    fake_http.files["copyright-notice"] = eurostat_terms(banner=b"Warning: the website will be unavailable")
    second = job.run(c, now=at(2026, 10, 18, 15), force=True)
    assert second["stored"] == 1
    # The fake calendar has no future release date, which raises its own alert on every run.
    assert second["alerts"] == first["alerts"]
    report = outbox(c)[-1].read_text(encoding="utf-8")
    alerts = report.split("ALERTS:", 1)[-1].split("\n\n", 1)[0] if "ALERTS:" in report else ""
    assert "terms" not in alerts.lower()
    assert "NOTES:" in report and "Terms page changed outside the terms" in report


def test_new_puf_year_raises_an_alert(tmp_path, fake_http):
    """PY-JOB-008: a new year in ELSTAT's microdata catalogue is reported

    Given a first run that stored ELSTAT's microdata catalogue listing HBS 2008 - 2024
    When the catalogue lists 2008 - 2025 and a forced run follows
    Then the latest outbox message names the new listing, "Household Budget Survey (HBS) | 2008 - 2025"
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    page = fake_http.files["puf_en.jsp"].replace(b"2008 - 2024", b"2008 - 2025")
    fake_http.files["puf_en.jsp"] = page
    job.run(c, now=at(2026, 10, 18, 15), force=True)
    assert "now: Household Budget Survey (HBS) | 2008 - 2025" in outbox(c)[-1].read_text(encoding="utf-8")


def test_failures_keep_the_run_due(tmp_path, fake_http):
    """PY-JOB-009: a run where a release input failed doesn't count as a good run

    Given fake publishers where Eurostat's HICP dataflow is missing (a release input)
    When the scheduled job runs
    Then the result is "failures"
    And no last good run is saved in the job state
    """
    c = cfg(tmp_path)
    del fake_http.files["/dataflow/"]
    r = job.run(c, now=at(2026, 10, 18, 14))
    assert r["result"] == "failures"
    assert "last_good_run" not in job.load_state(c.archive_dir)


def test_a_source_feeding_no_release_input_fails_and_the_build_goes_ahead(tmp_path, fake_http, monkeypatch):
    """PY-JOB-048: a failed source that feeds no release input leaves the run good, and the build goes ahead

    Given release builds turned on, and fake publishers where ELSTAT's microdata catalogue page is missing
    When the scheduled job runs and stores new files
    Then the result is "ok-with-failures" and the last good run is saved
    And one release build starts, its reason naming the catalogue as not refreshed
    And the heartbeat carries the same result
    And the report, flagged as an alert, lists the failure as not blocking
    """
    c, beats, builds = _follow_ups(tmp_path, monkeypatch)
    del fake_http.files["puf_en.jsp"]
    r = job.run(c, now=at(2026, 10, 18, 14))
    assert r["result"] == "ok-with-failures" and r["release"] == "R1"
    assert job.load_state(c.archive_dir)["last_good_run"] == "2026-10-18"
    assert len(builds) == 1 and builds[0].endswith("; not refreshed: elstat/puf-catalogue")
    assert beats == ["ok-with-failures"]
    report = report_of(c)
    assert "FAILURES, not blocking:" in report and "FAILURES, blocking the release:" not in report
    assert "alert" in outbox(c)[-1].name


def dg_empl_down(fake_http, monkeypatch):
    """DG EMPL's server answers every request with its outage page; the other publishers are up."""
    download = fake_http.download

    def answer(url, dest):
        if url.startswith(ec_empl.API):
            raise base.Unavailable(f"{url}: the publisher's server is unavailable")
        return download(url, dest)

    monkeypatch.setattr(fake_http, "download", answer)


def test_an_outage_at_dg_empl_does_not_hold_back_a_release(tmp_path, fake_http, monkeypatch):
    """PY-JOB-061: on a release day with DG EMPL's server down, its archived copy stands in and the build goes ahead

    Given release builds turned on, and an archive filled by a first run, DG EMPL's table included
    When Eurostat's HICP release comes while DG EMPL's server is down
    Then the result is "ok-with-failures" and the last good run is that day
    And a second release build starts, its reason naming DG EMPL's table as not refreshed
    And the report, flagged as an alert, says the server is unavailable and lists the failure as not blocking
    """
    c, _beats, builds = _follow_ups(tmp_path, monkeypatch)
    job.run(c, now=at(2026, 10, 18, 14))
    eurostat_update(fake_http)
    dg_empl_down(fake_http, monkeypatch)
    r = job.run(c, now=at(2026, 11, 4, 14))
    assert r["result"] == "ok-with-failures"
    assert job.load_state(c.archive_dir)["last_good_run"] == "2026-11-04"
    assert len(builds) == 2 and builds[1].endswith("; not refreshed: ec-empl/lmp_rjru")
    report = report_of(c)
    assert "FAILURES, not blocking:" in report and "FAILURES, blocking the release:" not in report
    assert "ec-empl/lmp_rjru: " in report and "the publisher's server is unavailable" in report
    assert "alert" in outbox(c)[-1].name


def test_an_outage_at_dg_empl_blocks_while_no_copy_is_archived(tmp_path, fake_http, monkeypatch):
    """PY-JOB-062: DG EMPL's server being down blocks the build while its table was never archived

    Given release builds turned on, an empty archive, and DG EMPL's server down
    When the scheduled job runs for the first time
    Then the result is "failures" and no release build starts
    And the report lists the failure as blocking the release
    """
    c, _beats, builds = _follow_ups(tmp_path, monkeypatch)
    dg_empl_down(fake_http, monkeypatch)
    assert job.run(c, now=at(2026, 10, 18, 14))["result"] == "failures"
    assert builds == [] and "FAILURES, blocking the release:" in report_of(c)


def test_a_changed_format_at_dg_empl_still_blocks(tmp_path, fake_http, monkeypatch):
    """PY-JOB-063: a changed format at DG EMPL blocks the build, though a copy of its table is archived

    Given release builds turned on, and an archive filled by a first run, DG EMPL's table included
    When Eurostat's HICP release comes while DG EMPL's dataflow has lost its update date
    Then the result is "failures" and no second build starts
    And the report lists the failure, as a possible format change, under those blocking the release
    """
    c, _beats, builds = _follow_ups(tmp_path, monkeypatch)
    job.run(c, now=at(2026, 10, 18, 14))
    eurostat_update(fake_http)
    fake_http.files = {"/dataflow/EMPL/": b"<Structure/>", **fake_http.files}
    assert job.run(c, now=at(2026, 11, 4, 14))["result"] == "failures"
    assert len(builds) == 1
    blocking = report_of(c).split("FAILURES, blocking the release:")[1]
    assert "ec-empl/lmp_rjru: no UPDATE_DATA" in blocking


def test_the_daily_check_builds_through_an_outage_at_dg_empl(tmp_path, fake_http, monkeypatch):
    """PY-JOB-064: the daily check starts a build for a corrected file while DG EMPL's server is down

    Given the daily check and release builds on, and an archive filled by a first run
    When Eurostat corrected its HICP off the calendars while DG EMPL's server is down
    Then a release build starts, its reason naming DG EMPL's table as not refreshed
    And an alert email reports the failure
    """
    c, _beats, builds = _follow_ups(tmp_path, monkeypatch)
    c = checking(c)
    job.run(c, now=at(2026, 10, 18, 14))
    eurostat_update(fake_http, when=b"2026-10-19T11:00:00+0200", content=b"tsv.gz bytes, corrected")
    dg_empl_down(fake_http, monkeypatch)
    r = job.run(c, now=at(2026, 10, 19, 14))
    assert len(r["check"]["failures"]) == 1
    assert len(builds) == 2 and builds[1].endswith("; not refreshed: ec-empl/lmp_rjru")
    assert "alert" in outbox(c)[-1].name


def test_a_failed_terms_page_does_not_hide_a_late_release(tmp_path, fake_http):
    """PY-JOB-049: a terms page failing on a release day doesn't hide that the release is late

    Given a first run that archived ELSTAT's CPI documents
    And ELSTAT's CPI release day on 2026-11-10
    When the run that day finds every CPI document unchanged and ELSTAT's reuse terms page fails
    Then the result is "ok-with-failures"
    And the report still alerts that the CPI release day brought no new file
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    del fake_http.files["pneumatika"]
    r = job.run(c, now=at(2026, 11, 10, 14))
    assert r["result"] == "ok-with-failures"
    assert LATE_CPI in report_of(c)


def test_every_source_failure_names_its_dataset():
    """PY-JOB-050: no adapter appends to a run's failures directly

    Given the source adapters and the job module
    When their code is searched for direct appends to `failures`
    Then only `RunContext.fail` in sources/base.py appends, so every failure names its dataset
    And the job can tell a failed release input from a source that feeds nothing
    """
    root = Path(__file__).resolve().parent.parent / "src" / "traceconomics"
    files = [*sorted((root / "sources").rglob("*.py")), root / "job.py"]
    found = [p.relative_to(root).as_posix() for p in files if ".failures.append(" in p.read_text(encoding="utf-8")]
    assert found == ["sources/base.py"]


def test_dry_run_stores_nothing(tmp_path, fake_http):
    """PY-JOB-010: a dry run plans but fetches and stores nothing

    Given fake publishers
    When the scheduled job runs as a dry run
    Then the result is "dry-run" with a non-empty plan
    And no request was made
    And the archive has no index
    """
    c = cfg(tmp_path)
    r = job.run(c, dry_run=True, now=at(2026, 10, 18, 14))
    assert r["result"] == "dry-run" and r["planned"]
    assert not fake_http.requested
    assert not (c.archive_dir / "raw" / "index.jsonl").exists()


def test_morning_run_doesnt_cover_that_days_release(tmp_path, fake_http):
    """PY-JOB-011: a morning run doesn't cover that day's release

    Given fake publishers
    When a forced run happens at 09:00, before the run time
    Then the last good run saved is the day before
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 9), force=True)
    assert job.load_state(c.archive_dir)["last_good_run"] == "2026-10-17"


def test_backup_mark(tmp_path, fake_http):
    """PY-JOB-012: marking the backup done leaves nothing stored since the mark

    Given an archive filled by a run
    When the backup is marked done
    Then the archive lists no file stored since that mark
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    job.mark_backup_done(c)
    mark = job.load_state(c.archive_dir)["backup_mark"]
    assert Archive(c.archive_dir).stored_since(mark) == []


def _follow_ups(tmp_path, monkeypatch):
    """Release builds on, with stand-ins for the heartbeat, the backup and the release build."""
    from traceconomics import release
    from traceconomics.config import ReleaseConfig

    beats, builds = [], []
    monkeypatch.setattr(job.heartbeat, "send", lambda record: beats.append(record["result"]) or "sent")
    monkeypatch.setattr(job.backup, "sync", lambda root: {"result": "ok", "sent": 1})
    monkeypatch.setattr(release, "build", lambda config, reason, now, released: builds.append(reason) or {"id": "R1"})
    on = ReleaseConfig(enabled=True, releases_dir=tmp_path / "rel", site_dir=tmp_path / "site")
    return cfg(tmp_path, release=on), beats, builds


def test_heartbeat_backup_and_release_follow_a_run_with_new_data(tmp_path, fake_http, monkeypatch):
    """PY-JOB-013: the heartbeat, backup and release build follow a run with new data

    Given release builds turned on, and stand-ins for the heartbeat, the backup and the release build
    When the scheduled job runs and stores new files
    Then the heartbeat is sent, the backup is ok and the release build's id is recorded
    And there was one release build, and its reason names the Eurostat HICP dataset
    And one heartbeat, for an ok run
    """
    c, beats, builds = _follow_ups(tmp_path, monkeypatch)
    first = job.run(c, now=at(2026, 10, 18, 14))
    assert first["heartbeat"] == "sent" and first["backup"]["result"] == "ok" and first["release"] == "R1"
    assert len(builds) == 1 and "eurostat/prc_hicp_minr" in builds[0]
    assert beats == ["ok"]


def test_a_run_with_nothing_new_has_no_release_and_no_backup(tmp_path, fake_http, monkeypatch):
    """PY-JOB-019: a run with nothing new has no release and no backup

    Given release builds turned on, stand-ins for the follow-ups, and an archive filled by a run
    When a forced run the same day stores nothing new
    Then its record has no release and no backup
    And no release build started after the first run's
    And its heartbeat is sent, for an ok run
    """
    c, beats, builds = _follow_ups(tmp_path, monkeypatch)
    job.run(c, now=at(2026, 10, 18, 14))
    again = job.run(c, now=at(2026, 10, 18, 15), force=True)
    assert again["stored"] == 0
    assert "release" not in again and "backup" not in again
    assert len(builds) == 1
    assert beats == ["ok", "ok"]


def test_a_day_with_no_run_due_still_sends_its_heartbeat(tmp_path, fake_http, monkeypatch):
    """PY-JOB-020: a day with no run due still sends its heartbeat

    Given release builds turned on, stand-ins for the follow-ups, and an archive filled by a run
    When the next day's job finds no run due
    Then its result is "not-due" and its heartbeat is sent, for a not-due day
    And no release build started after the first run's

    The heartbeat goes out every day, due or not, so the watchdog can tell a quiet day from a dead
    machine.
    """
    c, beats, builds = _follow_ups(tmp_path, monkeypatch)
    job.run(c, now=at(2026, 10, 18, 14))
    quiet = job.run(c, now=at(2026, 10, 19, 14))
    assert quiet["result"] == "not-due" and quiet["heartbeat"] == "sent"
    assert len(builds) == 1
    assert beats == ["ok", "not-due"]


def test_release_is_off_by_default(tmp_path, fake_http, monkeypatch):
    """PY-JOB-014: release builds are off by default

    Given a configuration with no release section
    When the scheduled job runs and stores new files
    Then no release build starts
    And the run record has no release
    """
    from traceconomics import release

    monkeypatch.setattr(release, "build", lambda *a, **k: pytest.fail("no release on a machine without [release]"))
    assert "release" not in job.run(cfg(tmp_path), now=at(2026, 10, 18, 14))


# -- visit counts (exported every day, due or not) ---------------------------


def _not_due_state(tmp_path):
    root = tmp_path / "archive"
    (root / "state").mkdir(parents=True)
    job.save_state(root, state_with([date(2026, 11, 10)], "2026-11-10"))


def test_a_quiet_day_still_exports_visit_counts_and_backs_them_up(tmp_path, monkeypatch):
    """PY-JOB-015: a day with no run due still exports visit counts and backs them up

    Given a job state with no release due, an analytics stand-in that stores one day of visits and has downloads off, and stand-ins for the backup and heartbeat
    When the scheduled job runs
    Then the result is "not-due", with one analytics file stored and the backup ok
    And the downloads export is "off"
    And the visits export ran once, for today, and the backup ran once
    And the saved visits bookmark is the stored day
    """
    _not_due_state(tmp_path)
    seen, synced = [], []

    def fake_export(archive, state, today, feed):
        if feed is not job.analytics.VISITS:
            return {"result": "off"}
        seen.append(today)
        archive.store_bytes(
            "cloudflare",
            "web-analytics",
            b'{"day": "2026-11-11"}\n',
            url=None,
            retrieved_at=datetime(2026, 11, 12, 11, tzinfo=ZoneInfo("UTC")),
            ext=".json",
            extra={"day": "2026-11-11"},
        )
        state["analytics_through"] = "2026-11-11"
        return {"result": "ok", "days": ["2026-11-11"], "stored": 1}

    monkeypatch.setattr(job.analytics, "export", fake_export)
    monkeypatch.setattr(job.backup, "sync", lambda root: synced.append(root) or {"result": "ok", "sent": 1})
    monkeypatch.setattr(job.heartbeat, "send", lambda record: "sent")
    rec = job.run(cfg(tmp_path), now=at(2026, 11, 12, 13))
    assert rec["result"] == "not-due" and rec["analytics"]["stored"] == 1 and rec["backup"]["result"] == "ok"
    assert rec["downloads"] == {"result": "off"}
    assert seen == [date(2026, 11, 12)] and len(synced) == 1
    assert job.load_state(tmp_path / "archive")["analytics_through"] == "2026-11-11"


def test_the_bookmark_is_rebuilt_from_the_archive(tmp_path, monkeypatch):
    """PY-JOB-016: a lost analytics bookmark is rebuilt from the archive

    Given no bookmark in the job state, and stored visit days of which one was a later manual fill of an older day and one is today's
    When the analytics export runs
    Then the bookmark it is given is the latest finished day in the archive, not the last stored nor today's
    """
    archive = Archive(tmp_path / "archive")
    # Stored last but not the latest day (a manual fill), and today's, not over yet: neither counts.
    for day, stored_hour in (("2026-11-09", 11), ("2026-11-05", 12), ("2026-11-12", 13)):
        archive.store_bytes(
            "cloudflare",
            "web-analytics",
            f'{{"day": "{day}"}}\n'.encode(),
            url=None,
            retrieved_at=datetime(2026, 11, 12, stored_hour, tzinfo=ZoneInfo("UTC")),
            ext=".json",
            extra={"day": day},
        )
    seen = []
    monkeypatch.setattr(
        job.analytics, "export", lambda archive, state, today, feed: seen.append(dict(state)) or {"result": "off"}
    )
    job.export_analytics(cfg(tmp_path), archive, {}, at(2026, 11, 12, 13))
    assert seen[0]["analytics_through"] == "2026-11-09"


@pytest.mark.parametrize("through, alerts", [("2026-11-10", 0), ("2026-11-07", 1), (None, 1)])
def test_a_failing_export_alerts_only_when_days_are_running_out(tmp_path, monkeypatch, through, alerts):
    """PY-JOB-017: a failing analytics export alerts only when days are running out

    Given a visits bookmark that is recent, several days old, or missing
    And an analytics export that fails
    When the analytics export runs
    Then an alert is sent only for the old or missing bookmark, never for the recent one
    And every alert's subject starts with "ALERT: analytics export"
    """
    sent = []
    monkeypatch.setattr(job, "notify", lambda config, subject, body: sent.append(subject) or "outbox")
    monkeypatch.setattr(
        job.analytics, "export", lambda archive, state, today, feed: {"result": "failed", "error": "401"}
    )
    state = {} if through is None else {"analytics_through": through}
    job.export_analytics(cfg(tmp_path), Archive(tmp_path / "archive"), state, at(2026, 11, 12, 13))
    assert len(sent) == alerts and all(s.startswith("ALERT: analytics export") for s in sent)


def test_each_feed_has_its_own_bookmark_and_alert(tmp_path, monkeypatch):
    """PY-JOB-018: each analytics feed has its own bookmark and alert

    Given a visits bookmark, no downloads bookmark and a stored downloads day five days back
    And a downloads export that fails
    When the downloads export runs
    Then it is given the visits bookmark untouched plus a downloads bookmark rebuilt from the archive
    And one alert is sent, titled "ALERT: analytics export (downloads) failing, 4 days not copied"
    And its body says how many days Cloudflare keeps (31) and gives the command with "--feed downloads"
    """
    archive = Archive(tmp_path / "archive")
    archive.store_bytes(
        "cloudflare",
        "downloads",
        b'{"day": "2026-11-07"}\n',
        url=None,
        retrieved_at=datetime(2026, 11, 9, 11, tzinfo=ZoneInfo("UTC")),
        ext=".json",
        extra={"day": "2026-11-07"},
    )
    sent, seen = [], []
    monkeypatch.setattr(job, "notify", lambda config, subject, body: sent.append((subject, body)) or "outbox")
    monkeypatch.setattr(
        job.analytics,
        "export",
        lambda archive, state, today, feed: seen.append(dict(state)) or {"result": "failed", "error": "403"},
    )
    state = {"analytics_through": "2026-11-11"}
    job.export_analytics(cfg(tmp_path), archive, state, at(2026, 11, 12, 13), job.analytics.DOWNLOADS)
    assert seen[0] == {"analytics_through": "2026-11-11", "downloads_through": "2026-11-07"}
    ((subject, body),) = sent
    assert subject == "ALERT: analytics export (downloads) failing, 4 days not copied"
    assert "31 days" in body and "--feed downloads" in body


# -- next year's release days from the calendar PDF ------------------------

PDF_2027 = "RELEASES_CALENDAR_2027_EN"
PDF_2026 = "CALENDAR_2026_ENG"
DEC_CPI_ROW = b'contentDay">09/12/26</td> <td class="contentIndicator">Consumer price index</td>'
TYPO_ALERT = 'the row "Harmonized index of consumer prices" has a date that can\'t be read ("10/11/2 6")'
NO_FUTURE_CPI = "no future CPI release date found"


def calendar_with_pdfs(fake_http):
    """ELSTAT's calendar page as archived on 2026-11-10 (it links the 2026 and 2027 PDFs), and both PDFs."""
    fake_http.files["/en/calendar"] = (FIX / "elstat_calendar_2026-11-10.html").read_bytes()
    fake_http.files[PDF_2027] = (FIX / "elstat_calendar_2027_en.pdf").read_bytes()
    fake_http.files[PDF_2026] = (FIX / "elstat_calendar_2026_en.pdf").read_bytes()


def elstat_days(c, topic="cpi"):
    return job.load_state(c.archive_dir)["release_dates"][f"elstat-{topic}"]


def test_december_knows_next_years_release_days_from_the_pdf(tmp_path, fake_http):
    """PY-JOB-032: in December the job knows next year's release days from ELSTAT's calendar PDF

    Given ELSTAT's calendar page showing 2026 only, linking the 2026 and 2027 calendar PDFs
    When the job runs on 2026-12-15, after the last CPI release of 2026
    Then the CPI's release days include all of 2027's, from 2027-01-13 to 2027-12-10, and the HBS's 2027-09-30
    And the report has no "no future CPI release date" alert
    And it alerts the page's HICP row whose date can't be read ("10/11/2 6")
    And it notes that the page and the 2026 PDF differ on the HICP of 2026-11-10 (the page's dates are used)
    And both PDFs are archived, each as its year's calendar
    """
    c = cfg(tmp_path)
    calendar_with_pdfs(fake_http)
    r = job.run(c, now=at(2026, 12, 15, 14))
    assert r["result"] == "ok", r
    cpi = elstat_days(c)
    assert {"2027-01-13", "2027-12-10"} <= set(cpi) and len([d for d in cpi if d.startswith("2027")]) == 12
    assert "2027-09-30" in elstat_days(c, "hbs")
    report = report_of(c)
    assert NO_FUTURE_CPI not in report and TYPO_ALERT in report
    assert "the page and the PDF differ on HICP 2026-11-10; the page's dates are used" in report
    archive = Archive(c.archive_dir)
    assert archive.latest("elstat", "calendar-pdf-2027") and archive.latest("elstat", "calendar-pdf-2026")


def test_each_calendar_pdf_is_downloaded_once(tmp_path, fake_http):
    """PY-JOB-033: each calendar PDF is downloaded once; later runs read the archived copy

    Given a first run that archived the 2026 and 2027 calendar PDFs
    When a forced run follows the same day, and another run the next day
    Then neither PDF is asked for again
    And 2027's release days are still known
    """
    c = cfg(tmp_path)
    calendar_with_pdfs(fake_http)
    job.run(c, now=at(2026, 12, 15, 14))
    job.run(c, now=at(2026, 12, 15, 15), force=True)
    job.run(c, now=at(2026, 12, 16, 14), force=True)
    assert len([u for u in fake_http.requested if PDF_2027 in u]) == 1
    assert len([u for u in fake_http.requested if PDF_2026 in u]) == 1
    assert "2027-01-13" in elstat_days(c)


def test_january_before_the_page_switches(tmp_path, fake_http):
    """PY-JOB-034: in early January, before the page shows the new year, the year's PDF gives its release days

    Given ELSTAT's calendar page still showing 2026, linking the 2027 calendar PDF
    When the job runs on 2027-01-05
    Then the CPI's release days include 2027-01-13
    And the report has no "no future CPI release date" alert
    """
    c = cfg(tmp_path)
    calendar_with_pdfs(fake_http)
    job.run(c, now=at(2027, 1, 5, 14))
    assert "2027-01-13" in elstat_days(c)
    assert NO_FUTURE_CPI not in report_of(c)
    assert job.check_due(job.load_state(c.archive_dir), c, at(2027, 1, 13, 14)).due


def test_a_moved_release_day_is_dropped_and_past_ones_kept(tmp_path, fake_http):
    """PY-JOB-035: a future release day ELSTAT moved is dropped; past release days stay

    Given a first run on 2026-11-20 whose calendar page had the November CPI release on 2026-12-11
    When the page moves it back to 2026-12-09 and the job runs on 2026-11-21
    Then the CPI's release days include 2026-12-09 and no longer 2026-12-11
    And the past ones, such as 2026-01-13, are still there
    """
    c = cfg(tmp_path)
    calendar_with_pdfs(fake_http)
    page = fake_http.files["/en/calendar"]
    assert page.count(DEC_CPI_ROW) == 1
    fake_http.files["/en/calendar"] = page.replace(DEC_CPI_ROW, DEC_CPI_ROW.replace(b"09/12/26", b"11/12/26"))
    job.run(c, now=at(2026, 11, 20, 14))
    assert "2026-12-11" in elstat_days(c)
    fake_http.files["/en/calendar"] = page
    job.run(c, now=at(2026, 11, 21, 14), force=True)
    cpi = elstat_days(c)
    assert "2026-12-09" in cpi and "2026-12-11" not in cpi and "2026-01-13" in cpi


def test_an_unreadable_calendar_pdf_alerts(tmp_path, fake_http):
    """PY-JOB-036: a calendar PDF that can't be read raises an alert, and its dates aren't used

    Given ELSTAT's calendar page linking a 2027 calendar "PDF" that is an HTML error page
    When the job runs on 2026-12-15
    Then the report alerts that the 2027 calendar isn't a readable PDF
    And no 2027 release day is known, so the "no future CPI release date" alert is raised too
    """
    c = cfg(tmp_path)
    calendar_with_pdfs(fake_http)
    fake_http.files[PDF_2027] = b"<html><body>Service unavailable</body></html>"
    job.run(c, now=at(2026, 12, 15, 14))
    report = report_of(c)
    assert "ELSTAT calendar 2027 (pdf): not a readable PDF" in report and NO_FUTURE_CPI in report
    assert not [d for d in elstat_days(c) if d.startswith("2027")]


def test_a_reuploaded_pdf_is_downloaded_once_more(tmp_path, fake_http):
    """PY-JOB-037: a calendar PDF linked at a new address is downloaded once more, then not again

    Given a first run that archived the 2027 calendar PDF
    When the page links the same file at a new address, and the job runs on two more days
    Then the PDF is asked for once at the new address, not on every run
    """
    c = cfg(tmp_path)
    calendar_with_pdfs(fake_http)
    job.run(c, now=at(2026, 12, 15, 14))
    page = fake_http.files["/en/calendar"]
    fake_http.files["/en/calendar"] = page.replace(b"c9f54e57-dae5-33f1-0722-122b00116ff8", b"0f0f0f0f-new-upload")
    job.run(c, now=at(2026, 12, 16, 14), force=True)
    job.run(c, now=at(2026, 12, 17, 14), force=True)
    asked = [u for u in fake_http.requested if PDF_2027 in u]
    assert len(asked) == 2 and asked[1].endswith("0f0f0f0f-new-upload")


def test_a_release_build_counts_from_the_publishers_release_time():
    """PY-JOB-038: a release build's time to go live counts from 12:00 Greek time on the newest release day it covers

    Given runs covering the release days 2026-10-14 and 2026-11-10, or no release day
    When the release time handed to the build is worked out
    Then it is 12:00 Greek time on the newest day: 10:00 UTC in November, 09:00 UTC in October (summer time)
    And a run on no release day hands none
    """

    def due(*days):
        return job.Due(bool(days), list(days), [], "release day")

    assert job.released_at(due(date(2026, 10, 14), date(2026, 11, 10)), ATH) == datetime(2026, 11, 10, 10, tzinfo=UTC)
    assert job.released_at(due(date(2026, 10, 14)), ATH) == datetime(2026, 10, 14, 9, tzinfo=UTC)
    assert job.released_at(due(), ATH) is None


# -- the release-day poll -----------------------------------------------------

CPI_PAGE = "DKT87"


def page_requests(fake_http, since=0):
    return [u for u in fake_http.requested[since:] if "/publication/" in u]


def test_the_poll_asks_nothing_outside_its_window_or_on_other_days(tmp_path, fake_http):
    """PY-JOB-039: the poll sends no request before 12:00, from the run time on, or on a day without a release

    Given a first run that archived ELSTAT's CPI documents, and ELSTAT's CPI release day on 2026-11-10
    When the poll fires at 11:55 and 13:00 that day, and at 12:30 the day before
    Then it sends no request and starts no run
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    asked, runs = len(fake_http.requested), len(Archive(c.archive_dir).runs())
    assert job.poll(c, now=at(2026, 11, 10, 11, 55))["result"] == "outside the poll window"
    assert job.poll(c, now=at(2026, 11, 10, 13))["result"] == "outside the poll window"
    assert job.poll(c, now=at(2026, 11, 9, 12, 30))["result"] == "no release awaited today"
    assert len(fake_http.requested) == asked and len(Archive(c.archive_dir).runs()) == runs


def test_a_release_seen_by_the_poll_is_archived_at_once(tmp_path, fake_http):
    """PY-JOB-040: a release on time: the poll sees a new document on the CPI page and runs the job at once

    Given a first run that archived ELSTAT's CPI documents, and ELSTAT's CPI release day on 2026-11-10
    When the poll fires at 12:00 with the page unchanged, and at 12:05 with a document ID never archived on it
    Then the 12:00 poll asks for the CPI page only, once, and starts no run
    And the 12:05 poll starts a run, which archives the new document and confirms the CPI's release day
    And both checks are logged with their time
    And the CPI is no longer awaited, so the run at 13:00 has nothing to wait for from it
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    asked = len(fake_http.requested)
    first = job.poll(c, now=at(2026, 11, 10, 12))
    assert first == {"result": "not out yet", "checked": {"elstat-cpi": []}}
    assert fake_http.requested[asked:] == [u for u in fake_http.requested[asked:] if CPI_PAGE in u] != []
    assert len(fake_http.requested) == asked + 1
    fake_http.files[CPI_PAGE] = fake_http.files[CPI_PAGE].replace(b"documentID=594835", b"documentID=604757")
    second = job.poll(c, now=at(2026, 11, 10, 12, 5))
    assert second["result"] == "out" and second["checked"] == {"elstat-cpi": ["604757"]} and second["run"] == "ok"
    assert Archive(c.archive_dir).latest("elstat", "doc-604757") is not None
    state = job.load_state(c.archive_dir)
    assert state["release_confirmed"]["elstat-cpi"] == "2026-11-10"
    assert [p["at"] for p in state["polls"]["2026-11-10"]] == ["12:00", "12:05"]
    assert "elstat-cpi" not in job.awaited(state, date(2026, 11, 10))


def test_a_release_the_poll_never_sees_is_left_to_the_run_time(tmp_path, fake_http):
    """PY-JOB-041: a late release: the poll asks at most 12 times an hour, ignores a page change without a new document, and the 13:00 run still alerts

    Given ELSTAT's CPI release day on 2026-11-10, and a CPI page whose titles changed but whose documents didn't
    When the poll fires every 5 minutes from 12:00 to 12:55
    Then it asks for the CPI page 12 times and starts no run
    And the run after the run time alerts that the CPI release day brought no new file
    """
    c = cfg(tmp_path)
    cpi_release_on_nov_10(fake_http)
    job.run(c, now=at(2026, 10, 18, 14))
    fake_http.files[CPI_PAGE] = fake_http.files[CPI_PAGE].replace(
        b"Consumer Price Index", b"Consumer Price Index (CPI)"
    )
    asked, runs = len(fake_http.requested), len(Archive(c.archive_dir).runs())
    results = [job.poll(c, now=at(2026, 11, 10, 12, m))["result"] for m in range(0, 60, 5)]
    assert results == ["not out yet"] * 12
    assert len(page_requests(fake_http, asked)) == 12 and len(Archive(c.archive_dir).runs()) == runs
    job.run(c, now=at(2026, 11, 10, 14))
    assert LATE_CPI in report_of(c)


def test_a_run_the_poll_starts_doesnt_call_todays_other_releases_late(tmp_path, fake_http):
    """PY-JOB-042: Eurostat's HICP seen by the poll; ELSTAT's CPI, due the same day, isn't called late before the run time

    Given Eurostat's HICP release day and ELSTAT's CPI release day both on 2026-11-04
    When the poll fires at 12:05 and Eurostat's dataflow shows a new last data update, but no new CPI document is listed
    Then the poll starts a run, which confirms the HICP's release day
    And its report doesn't call the CPI late
    And the CPI is still awaited, so the run after the run time is due and alerts that it is late
    """
    c = cfg(tmp_path)
    page = fake_http.files["/en/calendar"]
    fake_http.files["/en/calendar"] = page.replace(CPI_ROW, CPI_ROW.replace(b"12/02/26", b"04/11/26"))
    job.run(c, now=at(2026, 10, 18, 14))
    flow = fake_http.files["/dataflow/"]
    fake_http.files["/dataflow/"] = flow.replace(b"2026-10-16T23:00:00+0200", b"2026-11-04T11:00:00+0100")
    fake_http.files["format=TSV"] = b"tsv.gz bytes, the October flash"
    r = job.poll(c, now=at(2026, 11, 4, 12, 5))
    assert r["result"] == "out" and r["checked"]["elstat-cpi"] == [] and r["checked"]["eurostat-hicp"]
    state = job.load_state(c.archive_dir)
    assert state["release_confirmed"]["eurostat-hicp"] == "2026-11-04"
    assert "ELSTAT's CPI" not in report_of(c)
    assert job.awaited(state, date(2026, 11, 4)) == {"elstat-cpi": [date(2026, 11, 4)]}
    assert job.check_due(state, c, at(2026, 11, 4, 13)).due
    job.run(c, now=at(2026, 11, 4, 14))
    assert "ELSTAT's CPI: release day 2026-11-04, but no new file by 14:00" in report_of(c)


def test_a_build_asked_for_while_another_runs_is_queued(tmp_path, fake_http, monkeypatch):
    """PY-JOB-043: the 13:00 run during a poll's build: its build is queued, not lost

    Given release builds turned on, and a build already running (the release builds' lock held)
    When the scheduled job runs and stores new files
    Then the run records its release build as queued
    And the queued build names the run's new data, for the running build to start when it ends
    """
    from traceconomics import release
    from traceconomics.config import ReleaseConfig

    monkeypatch.setattr(job.heartbeat, "send", lambda record: "sent")
    monkeypatch.setattr(job.backup, "sync", lambda root: {"result": "ok"})
    on = ReleaseConfig(enabled=True, releases_dir=tmp_path / "rel", site_dir=tmp_path / "site")
    c = cfg(tmp_path, release=on)
    with job.RunLock(on.releases_dir):  # the running build
        r = job.run(c, now=at(2026, 10, 18, 14))
    assert r["release"] == "queued"
    wanted = release.take_wanted(on.releases_dir)
    assert "eurostat/prc_hicp_minr" in wanted["reason"] and wanted["released"] is None


# -- the job's lock -----------------------------------------------------------


def hold_lock(root: Path, holder: str) -> Path:
    """Write the job's lock as `holder` would, without holding it open: the test frees it."""
    lock = job.RunLock(root, holder=holder).__enter__()
    return lock.path


def test_the_lock_names_its_holder(tmp_path):
    """PY-JOB-044: the job's lock names what holds it; a lock from before holders were named, or a stale one, reads as such

    Given a lock taken by a weights run, a lock holding only a process id, and a lock older than the stale limit
    When the lock's holder is read
    Then the first reads "weights run", the second "unknown", and the stale one and a missing one hold nothing
    And a lock taken without a holder name is the archive run's
    """
    import os

    path = hold_lock(tmp_path / "a", "weights run")
    assert job.lock_holder(path) == "weights run"
    path.write_text("12345", encoding="utf-8")
    assert job.lock_holder(path) == "unknown"
    old = path.stat().st_mtime - job.STALE_LOCK.total_seconds() - 60
    os.utime(path, (old, old))
    assert job.lock_holder(path) is None
    assert job.lock_holder(tmp_path / "missing" / job.LOCK_FILE) is None
    with job.RunLock(tmp_path / "b") as lock:
        assert job.lock_holder(lock.path) == "archive run"


def test_a_due_run_waits_for_a_weights_run_then_runs(tmp_path, fake_http, monkeypatch):
    """PY-JOB-045: a due run that finds a weights run holding the lock waits for it, then runs

    Given a weights run holding the job's lock, which ends while the due run waits
    When the scheduled job runs
    Then it waits for the lock instead of skipping
    And once the lock is free it runs and stores the new files
    """
    c = cfg(tmp_path)
    path = hold_lock(c.archive_dir, "weights run")
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            path.unlink()  # the weights run ends

    monkeypatch.setattr(job, "_sleep", sleep)
    r = job.run(c, now=at(2026, 10, 18, 14))
    assert waits == [job.LOCK_RETRY.total_seconds()] * 3
    assert r["result"] == "ok" and r["stored"] > 10
    assert not path.exists()


def test_a_due_run_waits_for_a_surveys_run_then_runs(tmp_path, fake_http, monkeypatch):
    """PY-JOB-060: a due run that finds a surveys run holding the lock waits for it, then runs

    Given a surveys run holding the job's lock (its silc run, weights run and check inputs), which ends while the due run waits
    When the scheduled job runs
    Then it waits for the lock instead of skipping
    And once the lock is free it runs and stores the new files
    """
    from traceconomics import surveys

    c = cfg(tmp_path)
    path = hold_lock(c.archive_dir, surveys.HOLDER)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            path.unlink()  # the surveys run reaches its build and lets go of the job's lock

    monkeypatch.setattr(job, "_sleep", sleep)
    r = job.run(c, now=at(2026, 10, 18, 14))
    assert waits == [job.LOCK_RETRY.total_seconds()] * 2
    assert r["result"] == "ok" and r["stored"] > 10
    assert not path.exists()


def test_a_due_run_gives_up_on_a_survey_run_that_never_ends_and_alerts(tmp_path, fake_http, monkeypatch):
    """PY-JOB-046: a due run gives up after waiting the whole wait for a survey run, alerts and stores nothing

    Given a silc run holding the job's lock that never ends
    When the scheduled job runs
    Then it tries again until the survey wait has passed, then raises Locked marked as waited and alerted
    And an alert naming the holder goes out, and nothing was fetched
    And the survey run's lock is left in place
    """
    c = cfg(tmp_path)
    path = hold_lock(c.archive_dir, "silc run")
    waits = []
    monkeypatch.setattr(job, "_sleep", waits.append)
    with pytest.raises(job.Locked) as exc:
        job.run(c, now=at(2026, 10, 18, 14))
    assert exc.value.waited and exc.value.alert and exc.value.holder == "silc run"
    assert len(waits) == job.SURVEY_WAIT / job.LOCK_RETRY
    [alert] = outbox(c)
    assert "ALERT: archive run skipped: silc run held the lock for 60 minutes" in alert.name + alert.read_text(
        encoding="utf-8"
    )
    assert fake_http.requested == [] and job.lock_holder(path) == "silc run"


def test_a_due_run_skips_at_once_beside_another_archive_run(tmp_path, fake_http, monkeypatch):
    """PY-JOB-047: a due run that finds another archive run holding the lock skips at once, without waiting or alerting

    Given another archive run (a poll's run, say) holding the job's lock
    When the scheduled job runs
    Then it raises Locked at once, not marked as waited or alerted
    And it neither waited, nor sent an alert, nor fetched anything
    """
    c = cfg(tmp_path)
    hold_lock(c.archive_dir, "archive run")
    waits = []
    monkeypatch.setattr(job, "_sleep", waits.append)
    with pytest.raises(job.Locked) as exc:
        job.run(c, now=at(2026, 10, 18, 14))
    assert not exc.value.waited and not exc.value.alert
    assert waits == [] and not (c.archive_dir / "outbox").exists() and fake_http.requested == []


# -- the daily check between release days --------------------------------------


def checking(c):
    """The same settings with the daily check on."""
    return replace(c, daily_check=True)


def eurostat_update(fake_http, when=b"2026-11-04T11:00:00+0100", content=b"tsv.gz bytes, the October flash"):
    """Eurostat's HICP updated: a new "last data update" in its dataflows and new content in its files."""
    flow = fake_http.files["/dataflow/"]
    fake_http.files["/dataflow/"] = flow.replace(b"2026-10-16T23:00:00+0200", when)
    fake_http.files["format=TSV"] = content


def up_to_nov_9(c, fake_http):
    """A first run on 2026-10-18, then Eurostat's release of 2026-11-04 arriving on time, so no run is due before 2026-11-10."""
    job.run(c, now=at(2026, 10, 18, 14))
    eurostat_update(fake_http)
    assert job.run(c, now=at(2026, 11, 4, 14))["reason"] == "release day"
    assert not job.check_due(job.load_state(c.archive_dir), c, at(2026, 11, 9, 14)).due


def test_without_the_daily_check_a_quiet_day_asks_no_publisher(tmp_path, fake_http):
    """PY-JOB-051: with the daily check off, a day with no run due sends no request to a publisher

    Given the daily check off (the default), and an archive filled by a first run
    When the next day's job finds no run due
    Then its result is "not-due", with no check in its record
    And no request was sent
    """
    c = cfg(tmp_path)
    job.run(c, now=at(2026, 10, 18, 14))
    asked = len(fake_http.requested)
    r = job.run(c, now=at(2026, 10, 19, 14))
    assert r["result"] == "not-due" and "check" not in r
    assert len(fake_http.requested) == asked


def test_a_quiet_daily_check_reads_the_release_inputs_and_sends_no_email(tmp_path, fake_http, monkeypatch):
    """PY-JOB-052: a daily check that finds nothing changed reads every release input, sends no email and starts no build

    Given the daily check and release builds on, and an archive filled by a first run
    When the next day's job finds no run due and nothing changed at the publishers
    Then it asked for ELSTAT's three publication pages and every document they list, and for each live Eurostat and DG EMPL dataflow
    And it asked for no calendar, terms page, microdata catalogue or full data file
    And its record is "not-due", with nothing stored and nothing failed, and its heartbeat was sent
    And no email went out, no build started, and the last good run didn't move
    """
    c, beats, builds = _follow_ups(tmp_path, monkeypatch)
    c = checking(c)
    job.run(c, now=at(2026, 10, 18, 14))
    asked, mails = len(fake_http.requested), len(outbox(c))
    r = job.run(c, now=at(2026, 10, 19, 14))
    new = fake_http.requested[asked:]
    assert {p for p in ("DKT87", "DKT90", "SFA05") if any(p in u for u in new)} == {"DKT87", "DKT90", "SFA05"}
    assert {"114858", "594835"} <= {u.split("documentID=")[1].split("&")[0] for u in new if "documentID=" in u}
    assert len([u for u in new if "/dataflow/" in u]) == len(eurostat.LIVE) + len(ec_empl.LIVE)
    assert not [u for u in new if any(k in u for k in ("/en/calendar", "eventsJson", "notice", "puf_en", "TSV"))]
    assert r["result"] == "not-due" and r["check"]["stored"] == 0 and r["check"]["failures"] == []
    assert r["check"]["unchanged"] > 0 and r["heartbeat"] == "sent" and beats == ["ok", "not-due"]
    assert len(outbox(c)) == mails and len(builds) == 1
    assert job.load_state(c.archive_dir)["last_good_run"] == "2026-10-18"


def test_a_file_corrected_in_place_is_archived_and_built_but_is_no_release(tmp_path, fake_http, monkeypatch):
    """PY-JOB-053: a file corrected in place between release days is archived the next day, and its build starts

    Given the daily check and release builds on, and an archive filled by a first run
    When ELSTAT replaces its documents' content under the same IDs, Eurostat's HICP is updated off its calendar, and the next day's job finds no run due
    Then the check stores the corrected files
    And a release build starts, its reason beginning "off-calendar change: ", and the record names it
    And an email reports the check, not as an alert
    And no release day was confirmed by it
    """
    c, _beats, builds = _follow_ups(tmp_path, monkeypatch)
    c = checking(c)
    job.run(c, now=at(2026, 10, 18, 14))
    confirmed = job.load_state(c.archive_dir).get("release_confirmed")
    fake_http.files["documentID="] = b"xlsx bytes, corrected"
    eurostat_update(fake_http, b"2026-10-19T09:00:00+0200", b"tsv.gz bytes, corrected")
    r = job.run(c, now=at(2026, 10, 19, 14))
    assert r["check"]["stored"] > 0 and r["release"] == "R1"
    assert len(builds) == 2 and builds[1].startswith("off-calendar change: ")
    last = outbox(c)[-1]
    assert "alert" not in last.name and "daily check" in last.read_text(encoding="utf-8")
    assert job.load_state(c.archive_dir).get("release_confirmed") == confirmed


def test_the_survey_page_is_checked_once_a_week(tmp_path, fake_http):
    """PY-JOB-054: the daily check reads the survey's page once a week, the CPI's every day

    Given the daily check on, and an archive filled by a first run
    When the job runs on each of the next eight days with no run due
    Then the CPI page is asked for on each of them
    And the survey's page on the first day and again on the eighth, seven days later, and on none between
    """
    c = checking(cfg(tmp_path))
    job.run(c, now=at(2026, 10, 18, 14))
    cpi, hbs = [], []
    for day in range(19, 27):
        asked = len(fake_http.requested)
        assert job.run(c, now=at(2026, 10, day, 14))["result"] == "not-due"
        new = fake_http.requested[asked:]
        cpi.append(any("DKT87" in u for u in new))
        hbs.append(any("SFA05" in u for u in new))
    assert cpi == [True] * 8
    assert hbs == [True, False, False, False, False, False, False, True]


def test_a_release_archived_early_by_the_check_counts_on_its_day(tmp_path, fake_http):
    """PY-JOB-055: a new document the check archives the day before its release day counts as that release

    Given ELSTAT's CPI release day on 2026-11-10, the daily check on, and an archive kept up to date to 2026-11-09
    When the CPI page lists a document ID never archived on 2026-11-09, and that day's check archives it
    Then on 2026-11-10 the poll finds no new document and starts no run
    And the run after the run time confirms the CPI's release day, without calling it late
    And the CPI page counts as read in full for 2026-11-10, so the next days don't read every document again
    """
    c = checking(cfg(tmp_path))
    cpi_release_on_nov_10(fake_http)
    up_to_nov_9(c, fake_http)
    fake_http.files[CPI_PAGE] = fake_http.files[CPI_PAGE].replace(b"documentID=594835", b"documentID=604757")
    early = job.run(c, now=at(2026, 11, 9, 14))
    assert early["result"] == "not-due" and Archive(c.archive_dir).latest("elstat", "doc-604757") is not None
    assert job.poll(c, now=at(2026, 11, 10, 12, 5))["result"] == "not out yet"
    job.run(c, now=at(2026, 11, 10, 14))
    assert "ELSTAT's CPI" not in report_of(c)
    state = job.load_state(c.archive_dir)
    assert state["release_confirmed"]["elstat-cpi"] == "2026-11-10"
    assert state["elstat_last_full"]["cpi"] == "2026-11-10"


def test_a_correction_in_place_never_makes_a_late_release_look_arrived(tmp_path, fake_http):
    """PY-JOB-056: a file corrected in place the day before a release day doesn't count as that release

    Given ELSTAT's CPI release day on 2026-11-10, the daily check on, and an archive kept up to date to 2026-11-09
    When ELSTAT corrects its documents under their old IDs on 2026-11-09, and that day's check archives them
    And nothing more changes on 2026-11-10 (the release is late)
    Then the run after the run time on 2026-11-10 alerts that the CPI release day brought no new file
    """
    c = checking(cfg(tmp_path))
    cpi_release_on_nov_10(fake_http)
    up_to_nov_9(c, fake_http)
    fake_http.files["documentID="] = b"xlsx bytes, corrected"
    assert job.run(c, now=at(2026, 11, 9, 14))["check"]["stored"] > 0
    job.run(c, now=at(2026, 11, 10, 14))
    assert LATE_CPI in report_of(c)


def test_a_failed_daily_check_alerts_and_tries_the_page_again(tmp_path, fake_http, monkeypatch):
    """PY-JOB-057: a release input failing in the daily check sends an alert, starts no build and is tried again the next day

    Given the daily check and release builds on, and an archive filled by a first run
    When the CPI page can't be fetched while a document changed, and the next day's job finds no run due
    Then the check's record names the failure, and an alert email goes out
    And no build starts, and no run becomes due
    And the next day's check asks for the CPI page again, but not for the survey's page
    """
    c, _beats, builds = _follow_ups(tmp_path, monkeypatch)
    c = checking(c)
    job.run(c, now=at(2026, 10, 18, 14))
    page = fake_http.files.pop(CPI_PAGE)
    fake_http.files["documentID="] = b"xlsx bytes, corrected"
    r = job.run(c, now=at(2026, 10, 19, 14))
    assert r["check"]["failures"] and "elstat/page-cpi" in r["check"]["failures"][0]
    assert "alert" in outbox(c)[-1].name and len(builds) == 1 and "release" not in r
    assert not job.check_due(job.load_state(c.archive_dir), c, at(2026, 10, 20, 14)).due
    fake_http.files[CPI_PAGE] = page
    asked = len(fake_http.requested)
    job.run(c, now=at(2026, 10, 20, 14))
    new = fake_http.requested[asked:]
    assert any(CPI_PAGE in u for u in new) and not any("SFA05" in u for u in new)


def test_a_daily_check_build_beside_a_running_build_is_queued(tmp_path, fake_http, monkeypatch):
    """PY-JOB-058: a build the daily check calls for while another build runs is queued, not lost

    Given the daily check and release builds on, a first run's archive, and a build running (the release builds' lock held)
    When Eurostat updates its HICP off its calendar, and the next day's job finds no run due
    Then the record names its build as queued
    And the queued build's reason says "off-calendar change: " and names the HICP dataset, with no release time
    """
    from traceconomics import release
    from traceconomics.config import ReleaseConfig

    monkeypatch.setattr(job.heartbeat, "send", lambda record: "sent")
    monkeypatch.setattr(job.backup, "sync", lambda root: {"result": "ok"})
    on = ReleaseConfig(enabled=True, releases_dir=tmp_path / "rel", site_dir=tmp_path / "site")
    c = checking(cfg(tmp_path, release=on))
    with job.RunLock(on.releases_dir):
        job.run(c, now=at(2026, 10, 18, 14))
        release.take_wanted(on.releases_dir)
        eurostat_update(fake_http, b"2026-10-19T09:00:00+0200", b"tsv.gz bytes, corrected")
        r = job.run(c, now=at(2026, 10, 19, 14))
    assert r["release"] == "queued"
    wanted = release.take_wanted(on.releases_dir)
    assert "off-calendar change: " in wanted["reason"]
    assert "eurostat/prc_hicp_minr" in wanted["reason"] and wanted["released"] is None


def test_a_dry_run_on_a_quiet_day_plans_the_check(tmp_path, fake_http):
    """PY-JOB-059: a dry run on a day with no run due lists the daily check's requests and sends none

    Given the daily check on, and an archive filled by a first run
    When the job runs as a dry run the next day, with no run due
    Then its result is "not-due" and its plan names the CPI page and a Eurostat dataflow check
    And no request was sent, and the archive's index didn't grow
    """
    c = checking(cfg(tmp_path))
    job.run(c, now=at(2026, 10, 18, 14))
    asked = len(fake_http.requested)
    index = (c.archive_dir / "raw" / "index.jsonl").read_bytes()
    r = job.run(c, dry_run=True, now=at(2026, 10, 19, 14))
    assert r["result"] == "not-due"
    assert any("page-cpi" in p for p in r["planned"]) and any("prc_hicp_minr: check" in p for p in r["planned"])
    assert len(fake_http.requested) == asked
    assert (c.archive_dir / "raw" / "index.jsonl").read_bytes() == index
