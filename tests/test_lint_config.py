"""The formatters and linters never reach files that must stay as they are.

Saved publisher files (tests/fixtures/) are kept byte for byte so each can be checked against the
original; the reference data tables, the site's served files and generated output are not source
code; the Code of Conduct is kept as published. Each tool's configuration keeps them out. These tests
read those configurations, so an exclusion removed by mistake fails here before any tool rewrites a
protected file. They also keep mypy's list of strict modules (a ratchet) in shape. They read
files only: no formatter, linter or type checker runs.
"""

import json
import re
import tomllib
from pathlib import Path, PurePosixPath

import pytest
from sensors import tracked_files

pytestmark = pytest.mark.repository

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def ruff() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["ruff"]


def mypy() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["mypy"]


# What mypy's --strict switches on (`mypy --help`, mypy 2.4). The first three are set for every
# module; the rest are per-module flags the strict override must list itself, since `strict = true`
# in an override would switch strict mode on everywhere.
STRICT_GLOBAL = ("check_untyped_defs", "warn_unused_ignores", "warn_redundant_casts")
STRICT_PER_MODULE = {
    "disallow_any_generics": True,
    "disallow_subclassing_any": True,
    "disallow_untyped_calls": True,
    "disallow_untyped_defs": True,
    "disallow_incomplete_defs": True,
    "disallow_untyped_decorators": True,
    "warn_return_any": True,
    "implicit_reexport": False,
    "strict_equality": True,
    "extra_checks": True,
}


def prettier_ignored() -> set[str]:
    lines = (SITE / ".prettierignore").read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def scripts() -> dict[str, str]:
    return json.loads((SITE / "package.json").read_text(encoding="utf-8"))["scripts"]


def test_ruff_reaches_only_the_projects_python():
    """PY-STYLE-001: Ruff formats and lints only the project's own Python, never the fixtures

    Given Ruff's settings in pyproject.toml
    When its file scope is read
    Then it includes only the package, the tests and the CI scripts
    And it excludes tests/fixtures/
    And the exclusion holds even for a path given on the command line (force-exclude)
    """
    cfg = ruff()
    assert cfg["include"] == ["src/**/*.py", "tests/**/*.py", ".github/scripts/**/*.py"]
    assert "tests/fixtures" in cfg["extend-exclude"]
    assert cfg["force-exclude"] is True


def test_prettier_ignores_every_protected_path():
    """PY-STYLE-002: Prettier's ignore file lists every path that must not be rewritten

    Given the site's .prettierignore
    When its entries are read
    Then it lists the fixtures and the Code of Conduct
    And it lists the served files, the build output and the coverage reports
    And it lists the files npm writes
    """
    required = {
        "../tests/fixtures/",
        "../CODE_OF_CONDUCT.md",
        "public/",
        "dist/",
        "coverage/",
        "package.json",
        "package-lock.json",
    }
    assert required <= prettier_ignored(), sorted(required - prettier_ignored())


def test_prettier_scripts_check_what_they_write():
    """PY-STYLE-003: the format and format:check scripts cover the same files with the same settings

    Given the site's npm scripts
    When format and format:check are compared
    Then they differ only in --write against --check
    And both name the config file and the ignore file (files outside site/ would find neither)
    And none of their file patterns reaches the reference data tables
    """
    fmt, check = scripts()["format"], scripts()["format:check"]
    assert fmt.replace("--write", "--check") == check
    assert "--config .prettierrc.json" in check and "--ignore-path .prettierignore" in check
    patterns = re.findall(r'"([^"]+)"', check)
    assert patterns, check
    # Under ../src/ only the package README is formatted; nothing reaches the data tables.
    outside = [
        p for p in patterns if "traceconomics/data" in p or (p.startswith("../src/") and not p.endswith("README.md"))
    ]
    assert not outside, outside


def expand_braces(pattern: str) -> list[str]:
    """A glob's `{a,b}` alternatives spelled out, since pathlib's matching has no braces."""
    found = re.search(r"\{([^{}]*)\}", pattern)
    if not found:
        return [pattern]
    head, tail = pattern[: found.start()], pattern[found.end() :]
    return [p for alt in found.group(1).split(",") for p in expand_braces(head + alt + tail)]


def from_site(path: str) -> str:
    """A path written relative to site/ (where Prettier runs), as a path from the repository root."""
    return path.removeprefix("../") if path.startswith("../") else "site/" + path


def test_prettier_reaches_every_yaml_file():
    """PY-STYLE-005: every YAML file in the repository is formatted, or left out on purpose

    Given the files git tracks, and new ones not ignored yet
    When each .yml, .yaml and .cff file is matched against the format:check patterns and .prettierignore
    Then every one is matched by a pattern or listed in the ignore file
    And so a new workflow, issue form or config file can't slip past the lint job unformatted
    """
    raw = re.findall(r'"([^"]+)"', scripts()["format:check"])
    patterns = [from_site(p) for pattern in raw for p in expand_braces(pattern)]
    ignored = [from_site(p) for p in prettier_ignored()]
    yaml = [f for f in tracked_files(ROOT) if f.endswith((".yml", ".yaml", ".cff"))]
    assert yaml, "no YAML file found: the file list is wrong"
    missed = [
        f
        for f in yaml
        if not any(PurePosixPath(f).full_match(p) for p in patterns)
        and not any(f == i or (i.endswith("/") and f.startswith(i)) for i in ignored)
    ]
    assert not missed, f"YAML files Prettier never checks: {missed}"


def test_eslint_ignores_served_and_generated_files():
    """PY-STYLE-004: ESLint skips the served files and generated output

    Given the site's eslint.config.mjs
    When its ignores are read
    Then they include public/, dist/ and coverage/
    And they include .wrangler/, where `wrangler dev` writes its bundles for the local host tests
    """
    text = (SITE / "eslint.config.mjs").read_text(encoding="utf-8")
    found = re.search(r"ignores:\s*\[([^\]]*)\]", text)
    assert found, "no ignores list in eslint.config.mjs"
    ignores = set(re.findall(r'"([^"]+)"', found.group(1)))
    assert {"public/", "dist/", "coverage/", ".wrangler/"} <= ignores, ignores


def test_mypy_strict_modules_are_listed_and_strict():
    """PY-STYLE-006: mypy checks a non-empty list of modules in strict mode, and only those

    Given mypy's settings in pyproject.toml
    When its overrides are read
    Then exactly one override lists modules, at least the first three, with every flag strict mode stands for
    And the flags strict mode shares with the base check are on for every module
    And no override says `strict = true`, which would make every module strict
    """
    cfg = mypy()
    assert all(cfg.get(flag) is True for flag in STRICT_GLOBAL), {f: cfg.get(f) for f in STRICT_GLOBAL}
    overrides = cfg.get("overrides", [])
    assert not [o for o in overrides if "strict" in o], "use the flags one by one: see pyproject.toml"
    strict = [o for o in overrides if o.get("disallow_untyped_defs")]
    assert len(strict) == 1, strict
    modules = strict[0]["module"]
    assert {"traceconomics.catalog", "traceconomics.checks", "traceconomics.engine.*"} <= set(modules), modules
    assert {k: strict[0].get(k) for k in STRICT_PER_MODULE} == STRICT_PER_MODULE
