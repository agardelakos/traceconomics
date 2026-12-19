"""Generated blocks inside the wiki's hand-written pages: the facts a page states about the repository,
written from the repository itself.

    python -I tests/catalog/wiki_blocks.py --write [--wiki DIR]   # rewrite every block in place
    python -I tests/catalog/wiki_blocks.py --check [--wiki DIR]   # list the blocks that are out of date
    python -I tests/catalog/wiki_blocks.py --figures [--wiki DIR] # the numbers typed outside blocks

A hand-written page (wiki/*.md) marks a fact it takes from the repository with

    <!-- gen: <block> <arguments> -->…<!-- /gen -->

and this script writes what is between the markers. On one line the block is inline, inside a
sentence; with the opening marker alone on its line, the block is whole paragraphs or a list, indented
like the marker. The markers don't show on the wiki. tests/test_wiki_pages.py fails while any block
differs from what this script writes, so a change to the code that a page describes fails its own
pull request until `--write` is run; the wiki's workflow runs `--write` on its copy too.

The blocks (each reads the files it names; nothing of the package is imported or run):

    value <file> <NAME> [suffix]     a constant: `NAME = …` (Python) or `export const NAME = …;`
    argdefault <file> <--flag>       a command-line flag's default
    cases <PREFIX-AREA>              an area's test case IDs, linked to the area on its suite's page
    docstring <module> code|list <n> the n-th indented block (fenced) or bullet list of a docstring
    token <--name>                   a design token from site/src/styles/tokens.css, in px
    tokens <prefix>                  the numbered tokens `--<prefix>-N`: the first and last, every value in px
    breakpoint <n>                   the n-th agreed screen width, from site/stylelint.config.mjs
    required-checks                  the required checks, from tests/catalog/checks.toml
    data-states                      the made-up data's states, from tests/sitedata.py
    poll                             when the release-day poll runs, from the job, config and schedule
    daily-check                      how often the daily check reads each ELSTAT page, from the ELSTAT adapter
    auto-promote                     the settings of `[release] auto_promote`, from the config code
    modules <dir> [glob]             a folder's modules and packages, each with its docstring's first line
    pagefinder <table>               the page finder's results, from its saved runs (tests/pagefinder/tables.py)

`--figures` serves the typed-numbers ratchet: every number a page types outside a block, a code span,
a link or a date, which tests/wiki_figures.toml must list with its reason.

Standard library only. The same repository gives the same bytes.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import re
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # run with `python -I`: its folder isn't on the path
from code_reference import first_line, inline
from rules_page import SUITE_PAGES, declared_ids

ROOT = Path(__file__).resolve().parents[2]
WIKI = ROOT / "wiki"
OPEN = re.compile(r"<!-- gen: ([^>]*?) -->")
CLOSE = "<!-- /gen -->"
FIX = "python -I tests/catalog/wiki_blocks.py --write"
# Pages the typed-numbers ratchet leaves out: the method pages state method and data facts (survey
# years, sample sizes, published shares) that hold as long as the method does, and their code blocks
# are generated already. The sidebar holds only links.
FIGURES_EXEMPT = {"Price-index-methods", "Household-group-methods", "Consistency-checks-methods", "_Sidebar"}
# A rem is 16px: the browser's default, which the site never changes (no font-size on html or :root).
REM_PX = 16


class BlockError(Exception):
    """A block that can't be written: an unknown name, a wrong argument, a source that changed shape."""


def _read(path: str) -> str:
    file = ROOT / path
    if not file.is_file():
        raise BlockError(f"no file {path}")
    return file.read_text(encoding="utf-8")


def _number(text: str) -> str:
    """`90.0` as `90`, `1.5` as `1.5`; anything else as written, without quotes."""
    text = text.strip().strip("\"'")
    try:
        return f"{float(text):g}"
    except ValueError:
        return text


def _join(items: list[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def value(path: str, name: str, suffix: str = "") -> str:
    """A module-level constant of a Python or JavaScript file."""
    m = re.search(rf"^(?:export const )?{re.escape(name)}(?:: \w+)?\s*=\s*([^;#\n]+)", _read(path), re.M)
    if not m:
        raise BlockError(f"no constant {name} in {path}")
    return _number(m.group(1)) + suffix


def argdefault(path: str, flag: str) -> str:
    """The default of a command-line flag, from its `add_argument` call."""
    m = re.search(rf"add_argument\(\s*\"{re.escape(flag)}\"[^)]*?default=([^,)]+)", _read(path))
    if not m:
        raise BlockError(f"no default for {flag} in {path}")
    return _number(m.group(1))


def cases(prefix: str, ids: set[str] | None = None) -> str:
    """Every declared ID of one area (of `ids`, by default every ID the tests declare), as full ranges,
    linked to the area's part of its suite's page."""
    suite, _, area = prefix.partition("-")
    if suite not in SUITE_PAGES or not area:
        raise BlockError(f"not a case area: {prefix} (write it as PY-ENG, PW-NAV, ...)")
    numbers = sorted(
        int(i.rsplit("-", 1)[1]) for i in (declared_ids(ROOT) if ids is None else ids) if i.rsplit("-", 1)[0] == prefix
    )
    if not numbers:
        raise BlockError(f"no test declares a {prefix} case")
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][-1] + 1:
            runs[-1].append(n)
        else:
            runs.append([n])
    parts = [f"{prefix}-{r[0]:03d}" + (f" to {prefix}-{r[-1]:03d}" if len(r) > 1 else "") for r in runs]
    return f"[{', '.join(parts)}]({SUITE_PAGES[suite]}#{area.lower()})"


def module_docstring(dotted: str) -> str | None:
    """The docstring of a module of the package, read from its source; None if there is no such module."""
    rel = Path(*dotted.split("."))
    for path in (ROOT / "src" / rel.with_suffix(".py"), ROOT / "src" / rel / "__init__.py"):
        if path.is_file():
            return ast.get_docstring(ast.parse(path.read_text(encoding="utf-8"))) or ""
    return None


def docstring(module: str, kind: str, n: str) -> str:
    """The n-th code block (lines indented four spaces, fenced) or bullet list of a module's docstring."""
    doc = module_docstring(module)
    if doc is None:
        raise BlockError(f"no module {module}")
    groups: list[list[str]] = []
    inside = False
    for line in doc.splitlines():
        if kind == "code":
            belongs = line.startswith("    ")
        elif kind == "list":
            belongs = line.startswith("- ") or (inside and line.startswith("  ") and line.strip() != "")
        else:
            raise BlockError(f"docstring {module}: `code` or `list`, not {kind!r}")
        if belongs and not inside:
            groups.append([])
        if belongs:
            groups[-1].append(line[4:] if kind == "code" else line)
        inside = belongs
    if not n.isdigit() or not 1 <= int(n) <= len(groups):
        raise BlockError(f"docstring {module} has {len(groups)} {kind} block(s), not a number {n}")
    lines = groups[int(n) - 1]
    return "\n".join(["```text", *lines, "```"] if kind == "code" else lines)


def _tokens() -> dict[str, str]:
    """The tokens of the light theme's `:root` block: name to value."""
    m = re.search(r"^:root \{(.*?)^\}", _read("site/src/styles/tokens.css"), re.M | re.S)
    if not m:
        raise BlockError("no `:root {` block in site/src/styles/tokens.css")
    return dict(re.findall(r"^\s*(--[\w-]+):\s*([^;]+);", m.group(1), re.M))


def _px(name: str, raw: str) -> float:
    m = re.fullmatch(r"([0-9.]+)(px|rem)", raw.strip())
    if not m:
        raise BlockError(f"token {name} is {raw!r}, not a length in px or rem")
    return float(m.group(1)) * (REM_PX if m.group(2) == "rem" else 1)


def token(name: str) -> str:
    """One length token, in px."""
    found = _tokens()
    if name not in found:
        raise BlockError(f"no token {name} in site/src/styles/tokens.css")
    return f"{_px(name, found[name]):g}px"


def tokens(prefix: str) -> str:
    """Every token `--<prefix>-N`, first and last named, then all in px: `--space-1` to `--space-3` (4, 8, 12 px)."""
    found = [(k, v) for k, v in _tokens().items() if re.fullmatch(rf"--{re.escape(prefix)}-\d+", k)]
    if not found:
        raise BlockError(f"no token --{prefix}-N in site/src/styles/tokens.css")
    values = ", ".join(f"{_px(k, v):g}" for k, v in found) + " px"
    return f"`{found[0][0]}` to `{found[-1][0]}` ({values})"


def breakpoint(n: str) -> str:  # noqa: A001  named after the wiki block it fills, like every block here
    """The n-th screen width Stylelint allows in a media query."""
    m = re.search(
        r"\"media-feature-name-value-allowed-list\":\s*\{\s*width:\s*\[([^\]]*)\]", _read("site/stylelint.config.mjs")
    )
    if not m:
        raise BlockError("no allowed widths in site/stylelint.config.mjs")
    widths = re.findall(r"\"([^\"]+)\"", m.group(1))
    if not n.isdigit() or not 1 <= int(n) <= len(widths):
        raise BlockError(f"site/stylelint.config.mjs allows {len(widths)} widths, not a number {n}")
    return widths[int(n) - 1]


def required_checks() -> str:
    """The pipeline's required checks, as the registry lists them (checked against the branch rules on every wiki run)."""
    ci = tomllib.loads(_read("tests/catalog/checks.toml")).get("ci", [])
    names = [f"`{e['key']}`" for e in ci if e.get("required") is True]
    if any(e.get("required") == "code scanning" for e in ci):
        names.append("code scanning's results")
    if not names:
        raise BlockError("no required check in tests/catalog/checks.toml")
    return _join(names)


def data_states() -> str:
    """The made-up data's states, each with the comment above it in tests/sitedata.py."""
    text = _read("tests/sitedata.py")
    m = re.search(r"^STATES = \{\n(.*?)^\}", text, re.M | re.S)
    default = re.search(r"^DEFAULT_STATE = \"([\w-]+)\"", text, re.M)
    if not m or not default:
        raise BlockError("no STATES or DEFAULT_STATE in tests/sitedata.py")
    out, comment = [], []
    for line in m.group(1).splitlines():
        if line.strip().startswith("#"):
            comment.append(line.strip().lstrip("#").strip())
        elif key := re.match(r"^    \"([\w-]+)\":", line):  # a state, not one of its fields
            name = key.group(1)
            label = f"`{name}`" + (" (the default)" if name == default.group(1) else "")
            out.append(f"- {label}: {' '.join(comment)}" if comment else f"- {label}")
            comment = []
    if not out:
        raise BlockError("no states in tests/sitedata.py")
    return "\n".join(out)


def _time(path: str, pattern: str) -> tuple[int, int]:
    m = re.search(pattern, _read(path), re.M)
    if not m:
        raise BlockError(f"no {pattern!r} in {path}")
    return int(m.group(1)), int(m.group(2))


def poll() -> str:
    """When the poll runs: from the release time to the daily run, every few minutes."""
    start = _time("src/traceconomics/job.py", r"^RELEASE_TIME = time\((\d+), (\d+)\)")
    run = _time("src/traceconomics/config.py", r"run_after: time = time\((\d+), (\d+)\)")
    every = int(value("src/traceconomics/schedule.py", "POLL_EVERY"))
    checks = ((run[0] - start[0]) * 60 + run[1] - start[1]) // every
    return (
        f"every {every} minutes from {start[0]:02d}:{start[1]:02d}, at most {checks} checks per topic "
        f"before the daily run at {run[0]:02d}:{run[1]:02d}"
    )


ELSTAT_PAGES = {"cpi": "CPI", "hicp": "HICP", "hbs": "household budget survey"}


def daily_check() -> str:
    """How often the daily check downloads each ELSTAT page's documents again."""
    path = "src/traceconomics/sources/elstat/__init__.py"
    for node in ast.parse(_read(path)).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "CHECK_EVERY_DAYS" for t in node.targets):
            every = ast.literal_eval(node.value)
            break
    else:
        raise BlockError(f"no CHECK_EVERY_DAYS in {path}")
    unknown = set(every) - set(ELSTAT_PAGES)
    if unknown:
        raise BlockError(f"CHECK_EVERY_DAYS names pages with no name here: {', '.join(sorted(unknown))}")
    out = []
    for days in sorted(set(every.values())):
        names = [ELSTAT_PAGES[t] for t in every if every[t] == days]
        when = "every day" if days == 1 else f"every {days} days"
        out.append(f"the {_join(names)} {'page' if len(names) == 1 else 'pages'} {when}")
    return "; ".join(out)


def auto_promote() -> str:
    """The settings `[release] auto_promote` accepts."""
    m = re.search(r"auto_promote not in \(([^)]*)\)", _read("src/traceconomics/config.py"))
    if not m:
        raise BlockError("no auto_promote settings in src/traceconomics/config.py")
    return _join([f"`{s}`" for s in re.findall(r"\"(\w+)\"", m.group(1))])


def modules(folder: str, pattern: str = "*") -> str:
    """A folder's modules and packages, each with the first line of its docstring."""
    base = ROOT / folder
    if not base.is_dir():
        raise BlockError(f"no folder {folder}")
    out = []
    for path in sorted(base.iterdir()):
        if not fnmatch.fnmatch(path.name, pattern):
            continue
        if path.is_dir() and (path / "__init__.py").is_file():
            name, source = path.name + "/", path / "__init__.py"
        elif path.suffix == ".py" and path.name != "__init__.py":
            name, source = path.name, path
        else:
            continue
        about = first_line(ast.get_docstring(ast.parse(source.read_text(encoding="utf-8"))) or "")
        out.append(f"- `{name}`: {inline(about)}" if about else f"- `{name}`")
    if not out:
        raise BlockError(f"no module in {folder} matching {pattern}")
    return "\n".join(out)


def pagefinder(table: str) -> str:
    """One table or figure of the page finder's results, made from its saved runs."""
    # Imported here: the page finder is the testing showcase's, and no other block needs it.
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from pagefinder import tables
    finally:
        sys.path.pop(0)
    if table not in tables.TABLES:
        raise BlockError(f"no page finder table {table!r} (known: {', '.join(tables.TABLES)})")
    try:
        return tables.TABLES[table]()
    except (OSError, ValueError, KeyError) as e:
        raise BlockError(f"page finder table {table}: {e}") from None


BLOCKS = {
    "value": value,
    "argdefault": argdefault,
    "cases": cases,
    "docstring": docstring,
    "token": token,
    "tokens": tokens,
    "breakpoint": breakpoint,
    "required-checks": required_checks,
    "data-states": data_states,
    "poll": poll,
    "daily-check": daily_check,
    "auto-promote": auto_promote,
    "modules": modules,
    "pagefinder": pagefinder,
}


def render(spec: str) -> str:
    """What one block writes, from its marker's text: `cases PY-ENG`."""
    name, *args = spec.split()
    if name not in BLOCKS:
        raise BlockError(f"unknown block {name!r} (known: {', '.join(BLOCKS)})")
    try:
        return BLOCKS[name](*args)
    except TypeError as e:
        raise BlockError(f"block {name}: wrong arguments {args} ({e})") from None


def fill(text: str) -> tuple[str, list[str]]:
    """The page with every block written again, and the problems that stopped a block (one line each)."""
    out, problems, pos = [], [], 0
    for m in OPEN.finditer(text):
        if m.start() < pos:
            continue  # inside a block already handled: reported below as nested
        close = text.find(CLOSE, m.end())
        nested = OPEN.search(text, m.end(), close if close != -1 else len(text))
        line = text.count("\n", 0, m.start()) + 1
        if close == -1 or nested:
            problems.append(f"line {line}: `<!-- gen: {m.group(1)} -->` has no `{CLOSE}` before the next block")
            break
        out.append(text[pos : m.end()])
        try:
            body = render(m.group(1))
        except BlockError as e:
            problems.append(f"line {line}: {e}")
            out.append(text[m.end() : close])
        else:
            start_of_line = text.rfind("\n", 0, m.start()) + 1
            indent = text[start_of_line : m.start()]
            if text.startswith("\n", m.end()) and indent.strip() == "":  # a block on lines of its own
                lines = [indent + x if x else "" for x in body.splitlines()]
                # Inside a list item Prettier keeps no blank line after the opening marker; at the
                # top level it keeps one. Written as Prettier writes it, so the two never disagree.
                lead = "\n" if indent else "\n\n"
                out.append(lead + "\n".join(lines) + "\n\n" + indent)
            elif indent.strip() == "":
                problems.append(
                    f"line {line}: an inline block can't start its line (Markdown would show the line as raw HTML)"
                )
                out.append(text[m.end() : close])
            elif "\n" in body:
                problems.append(
                    f"line {line}: block {m.group(1)!r} writes several lines: put its marker on a line of its own"
                )
                out.append(text[m.end() : close])
            else:
                out.append(body)
        pos = close
    out.append(text[pos:])
    stray = text.count(CLOSE) - len(OPEN.findall(text))
    if stray > 0 and not problems:
        problems.append(f"{stray} `{CLOSE}` without an opening marker")
    return "".join(out), problems


# What the typed-numbers ratchet ignores: blocks, comments, code, link targets, addresses, dates, test IDs.
_IGNORED = [
    re.compile(r"<!-- gen: .*?<!-- /gen -->", re.S),
    re.compile(r"<!--.*?-->", re.S),
    re.compile(r"^```.*?^```", re.S | re.M),
    re.compile(r"`[^`\n]*`"),
    re.compile(r"\]\([^)]*\)"),
    re.compile(r"https?://\S+"),
    re.compile(r"\b(?:PY|PW|VT|SEL|TC|MAN)-[A-Z0-9]+-\d+\b"),
    re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b"),
]
_FIGURE = re.compile(r"(?<![\w.:/-])\d+(?::\d{2}|(?:[.,]\d+)*(?:e-\d+)?)(?:\s?(?:%|px|rem)(?!\w))?")


def figures(text: str) -> list[str]:
    """Every number typed into a page outside the places that can't drift, once each, in order."""
    for pattern in _IGNORED:
        text = pattern.sub(" ", text)
    text = re.sub(r"^\s*\d+\.\s", " ", text, flags=re.M)  # numbered list markers
    seen: dict[str, None] = {}
    for m in _FIGURE.finditer(text):
        seen.setdefault(re.sub(r"\s", "", m.group(0)))
    return list(seen)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="rewrite every block in place")
    mode.add_argument("--check", action="store_true", help="list the blocks that are out of date")
    mode.add_argument("--figures", action="store_true", help="list the numbers typed outside blocks")
    ap.add_argument("--wiki", type=Path, default=WIKI, help="the folder of pages (default: wiki/)")
    a = ap.parse_args(argv)
    failed = False
    for page in sorted(a.wiki.glob("*.md")):
        text = page.read_text(encoding="utf-8")
        if a.figures:
            if page.stem not in FIGURES_EXEMPT and (found := figures(text)):
                print(f"{page.name}: {', '.join(found)}")
            continue
        new, problems = fill(text)
        for p in problems:
            print(f"{page.name}: {p}")
        failed |= bool(problems)
        if new != text:
            if a.write:
                page.write_text(new, encoding="utf-8", newline="\n")
                print(f"{page.name}: written")
            else:
                print(f"{page.name}: out of date (run `{FIX}`)")
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
