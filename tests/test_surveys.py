"""The survey run (`surveys run`): silc run, weights run, check inputs and a release build as one
command, and the one message each ending sends.

The survey code, the check and the build are replaced by stand-ins with known results, so no survey
data is read and no pandas is needed; messages go to the outbox (the test config sets no email).
"""

import sys
from types import SimpleNamespace

import pytest
from clitools import run, setup  # noqa: F401 - fixtures

from traceconomics import job, release, surveys
from traceconomics.local import inputs as real_inputs

pytestmark = pytest.mark.unit

SILC_LINE = {"year": 2025, "result": "stored", "renters_households": 0.2453, "rent_paid_eur": 1}
WEIGHTS_LINE = {"year": 2024, "weights": "stored", "groups": "stored", "limits": "unchanged"}


class Chain:
    """Stand-ins for the steps. `calls` lists the steps in the order they ran, with the job's lock
    holder each saw; `fail` names a step that raises; `stale` makes check inputs find stale tables;
    `build` is the build's result."""

    def __init__(self, cfg, monkeypatch):
        self.cfg = cfg
        self.calls = []
        self.fail = None
        self.stale = False
        self.build = "ok"
        self.reason = None
        lock = cfg.archive_dir / job.LOCK_FILE

        def step(name, result):
            def work(*args, **kwargs):
                self.calls.append((name, job.lock_holder(lock)))
                if self.fail == name:
                    raise RuntimeError(f"{name} broke")
                return result(*args, **kwargs) if callable(result) else result

            return work

        def check(archive):
            if self.stale:
                return real_inputs.Report(problems=["household budget survey 2024: weights from older code"])
            return real_inputs.Report(checked=["household budget survey 2024: all 6 tables match"])

        def build(cfg, config_path=None, *, reason="manual", **kwargs):
            self.calls.append(("release build", job.lock_holder(lock)))
            self.reason = reason
            if self.fail == "release build":
                raise RuntimeError("release build broke")
            return {"id": None if self.build == "queued" else "20261129T120000Z", "result": self.build}

        for module, stub in (
            ("silc", SimpleNamespace(run=step("silc run", [SILC_LINE]))),
            ("weights", SimpleNamespace(run=step("weights run", lambda archive, years: [WEIGHTS_LINE]))),
            ("inputs", SimpleNamespace(check=step("check inputs", check))),
        ):
            monkeypatch.setitem(sys.modules, f"traceconomics.local.{module}", stub)
            monkeypatch.setattr(f"traceconomics.local.{module}", stub, raising=False)
        monkeypatch.setattr(release, "build", build)

    def steps(self):
        return [name for name, _ in self.calls]

    def outbox(self):
        folder = self.cfg.archive_dir / "outbox"
        return sorted(folder.iterdir()) if folder.exists() else []


@pytest.fixture
def chain(setup, monkeypatch):
    # The test config has a releases folder but no site: a build needs one.
    cfg = setup.cfg
    object.__setattr__(cfg.release, "site_dir", cfg.release.releases_dir.parent / "site")
    return Chain(cfg, monkeypatch)


def go(chain, **kwargs):
    printed = []
    code = surveys.run(chain.cfg, None, out=printed.append, **kwargs)
    return code, printed


def message(chain):
    [only] = chain.outbox()
    return only.name, only.read_text(encoding="utf-8")


def test_the_whole_chain_runs_in_order_and_the_build_reports(chain):
    """PY-SURVEYS-001: with --silc and --build, the steps run in order and the build's own report is the only message

    Given every step passing
    When surveys run is run with --silc and --build
    Then silc run, weights run, check inputs and the release build run in that order
    And it prints each year's JSON line, as silc run and weights run do
    And the build's reason names the survey run and its years
    And it exits with code 0 and sends no message of its own (the build sends its report)
    """
    code, printed = go(chain, silc_first=True, build=True)
    assert chain.steps() == ["silc run", "weights run", "check inputs", "release build"]
    assert '{"year": 2025, "result": "stored", "renters_households": 0.2453, "rent_paid_eur": 1}' in printed
    assert '{"year": 2024, "weights": "stored", "groups": "stored", "limits": "unchanged"}' in printed
    assert chain.reason == "survey tables rebuilt (silc 1 years, weights 1 years)"
    assert code == 0 and chain.outbox() == []


def test_without_a_build_it_sends_a_summary(chain):
    """PY-SURVEYS-002: without --build, a passing run sends one summary and starts no build

    Given every step passing
    When surveys run is run without --silc or --build
    Then weights run and check inputs run, and neither silc run nor a build
    And one message goes out: the tables rebuilt and checked, with the years and how many got new copies
    And it exits with code 0
    """
    code, _ = go(chain)
    assert chain.steps() == ["weights run", "check inputs"]
    name, text = message(chain)
    assert "survey tables rebuilt and checked" in name + text and "ALERT" not in name
    assert "weights run: 1 years (2024-2024), new copies for 1" in text
    assert code == 0


@pytest.mark.parametrize("step", ["silc run", "weights run", "check inputs"])
def test_a_step_that_raises_stops_the_chain_and_alerts(chain, step):
    """PY-SURVEYS-003: a step that raises stops the chain, sends one alert naming the step, and frees the job's lock

    Given silc run, weights run or check inputs raising an error
    When surveys run is run with --silc and --build
    Then no later step runs, and no build starts
    And one alert goes out naming the step, with its error and what the steps before it archived
    And it exits with code 1, and the job's lock is gone
    """
    chain.fail = step
    code, _ = go(chain, silc_first=True, build=True)
    order = ["silc run", "weights run", "check inputs"]
    assert chain.steps() == order[: order.index(step) + 1]
    name, text = message(chain)
    assert f"ALERT: surveys run failed at {step}" in name + text and f"{step} broke" in text
    assert code == 1 and not (chain.cfg.archive_dir / job.LOCK_FILE).exists()


def test_stale_tables_stop_the_build_and_alert(chain):
    """PY-SURVEYS-004: check inputs finding stale tables sends one alert listing them and starts no build

    Given check inputs finding a stale table after the survey runs
    When surveys run is run with --build
    Then no build starts
    And one alert goes out listing the stale table and what to run
    And it exits with code 1
    """
    chain.stale = True
    code, _ = go(chain, build=True)
    assert "release build" not in chain.steps()
    name, text = message(chain)
    assert "ALERT: surveys run failed at check inputs" in name + text
    assert "STALE household budget survey 2024: weights from older code" in text and "Fix: " in text
    assert code == 1


def test_a_build_that_raises_alerts(chain):
    """PY-SURVEYS-005: a build that raises before its own report sends one alert

    Given the survey steps passing and the release build raising an error
    When surveys run is run with --build
    Then one alert goes out naming the release build, with its error
    And it exits with code 1
    """
    chain.fail = "release build"
    code, _ = go(chain, build=True)
    name, text = message(chain)
    assert "ALERT: surveys run failed at release build" in name + text and "release build broke" in text
    assert code == 1


@pytest.mark.parametrize("result, expected", [("failed", 1), ("queued", 0)])
def test_a_build_that_reports_itself_gets_no_second_message(chain, result, expected):
    """PY-SURVEYS-006: a build that fails, or is queued behind another, sends its own report: the run adds none

    Given the survey steps passing and the build ending failed, or queued behind a running build
    When surveys run is run with --build
    Then the run sends no message of its own
    And it exits with code 1 for the failed build, 0 for the queued one
    """
    chain.build = result
    code, printed = go(chain, build=True)
    assert chain.outbox() == [] and code == expected
    assert printed[-1].startswith(f"release build: {result}")


def test_it_holds_the_jobs_lock_through_the_check_and_frees_it_for_the_build(chain):
    """PY-SURVEYS-007: the job's lock is held, named "surveys run", from silc run to check inputs, and free for the build

    Given no other run and no build
    When surveys run is run with --silc and --build
    Then silc run, weights run and check inputs each see the job's lock held by "surveys run"
    And the build sees it free (the build takes the release builds' lock itself)
    And the lock is gone afterwards
    """
    go(chain, silc_first=True, build=True)
    assert chain.calls == [
        ("silc run", surveys.HOLDER),
        ("weights run", surveys.HOLDER),
        ("check inputs", surveys.HOLDER),
        ("release build", None),
    ]
    assert not (chain.cfg.archive_dir / job.LOCK_FILE).exists()


def test_it_refuses_beside_another_run_and_alerts(chain):
    """PY-SURVEYS-008: beside another run holding the job's lock, it refuses, alerts and runs nothing

    Given the daily run holding the job's lock
    When surveys run is run with --build
    Then no step runs
    And one alert goes out naming the holder and saying nothing was archived
    And it exits with code 1, and the daily run's lock is left in place
    """
    with job.RunLock(chain.cfg.archive_dir):
        code, _ = go(chain, build=True)
        assert job.lock_holder(chain.cfg.archive_dir / job.LOCK_FILE) == "archive run"
    assert chain.steps() == []
    name, text = message(chain)
    assert "ALERT: surveys run refused: another run (archive run) holds the job's lock" in name + text
    assert "Nothing was archived" in text and code == 1


def test_it_refuses_while_a_release_build_runs_and_alerts(chain):
    """PY-SURVEYS-009: while a release build runs, it refuses, alerts, runs nothing and takes no lock

    Given a release build holding the release builds' lock
    When surveys run is run
    Then no step runs, and it took no lock in the archive
    And one alert goes out saying a release build is running

    A build's steps read the survey tables, so they must not change under it.
    """
    with job.RunLock(chain.cfg.release.releases_dir, holder="release build"):
        code, _ = go(chain)
    assert chain.steps() == [] and not (chain.cfg.archive_dir / job.LOCK_FILE).exists()
    name, text = message(chain)
    assert "ALERT: surveys run refused: a release build is running" in name + text and code == 1


def test_a_build_asked_for_where_no_release_is_set_up_is_refused(setup, monkeypatch):
    """PY-SURVEYS-010: --build where the config sets up no release is refused with an alert, before anything runs

    Given a config with no release site folder
    When surveys run is run with --build
    Then no step runs and one alert says no release is set up here
    And it exits with code 1
    """
    c = Chain(setup.cfg, monkeypatch)
    code, _ = go(c, build=True)
    assert c.steps() == []
    name, text = message(c)
    assert "ALERT: surveys run refused: no release is set up here" in name + text and code == 1


def test_the_command_line_passes_its_options_through(run, monkeypatch):
    """PY-SURVEYS-011: `surveys run --silc --years 2023-2024 --build` passes its options to the run and returns its code

    Given a stand-in for the run that records its options and returns 1
    When the command line runs surveys run with --silc, --years 2023-2024 and --build
    And again with no options
    Then the first call has silc first, the years 2023 and 2024 and a build, and the command exits with code 1
    And the second has none of them
    """
    seen = []

    def stand_in(cfg, config_path, **options):
        seen.append(options)
        return 1

    monkeypatch.setattr(surveys, "run", stand_in)
    assert run("surveys", "run", "--silc", "--years", "2023-2024", "--build")[0] == 1
    run("surveys", "run")
    assert seen == [
        {"silc_first": True, "years": [2023, 2024], "build": True},
        {"silc_first": False, "years": None, "build": False},
    ]
