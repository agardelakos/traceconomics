"""The wiki's hand-written pages (wiki/) stay true to the repository: every path they name is tracked,
every link and anchor resolves, every fact taken from the code is a generated block that matches it,
and every number typed outside a block is listed with its reason.

So a page that describes code which moved, changed or is gone fails the change that moved it. The
blocks are written by tests/catalog/wiki_blocks.py; the typed numbers are listed in
tests/wiki_figures.toml."""

import re
import sys
import tomllib
from pathlib import Path

import pytest
from sensors import tracked_files

sys.path.insert(0, str(Path(__file__).parent / "catalog"))
import checks_page  # noqa: E402
import rules_page  # noqa: E402
import wiki_blocks  # noqa: E402
from cases import renamed  # noqa: E402
from code_map_pages import SITE  # noqa: E402
from code_reference import packages  # noqa: E402
from rules_page import SUITE_PAGES, declared_ids  # noqa: E402

pytestmark = pytest.mark.repository

ROOT = Path(__file__).resolve().parent.parent
WIKI = ROOT / "wiki"
PAGES = sorted(WIKI.glob("*.md"))
SIDEBAR = "_Sidebar"
# Where a short path in the text may start: the root, the package, its sources, the site.
BASES = ["", "src/traceconomics/", "src/traceconomics/sources/", "site/"]
EXTENSIONS = (".py", ".toml", ".md", ".ts", ".mjs", ".bib", ".json", ".yml", ".cff")
FENCE = re.compile(r"^```[a-z]*\n(.*?)\n```", re.S | re.M)
GEN_BLOCK = re.compile(r"<!-- gen: (.*?) -->(.*?)<!-- /gen -->", re.S)
# On these pages every code block is generated from a docstring, so it can't drift from the code.
METHOD_PAGES = ["Price-index-methods.md", "Household-group-methods.md"]
FIGURES = ROOT / "tests/wiki_figures.toml"
# The pages the generators write with a fixed name, and the generator that writes each: a page
# renamed there and not here fails PY-WIKI-017. The per-package pages are listed from the code.
FIXED_PAGES = {
    "Tests": "tests/catalog/wiki.py",
    "Tests-Runs": "tests/catalog/wiki.py",
    "Tests-Obsolete": "tests/catalog/wiki.py",
    "Tests-Mutation": "tests/catalog/wiki.py",
    "Code": "tests/catalog/code_reference.py",
    "Code-map": "tests/catalog/code_map_pages.py",
    "Checks": "tests/catalog/checks_page.py",
    "Rules-guides-and-sensors": "tests/catalog/rules_page.py",
    "Agent-evals": "tests/evals/page.py",
}
FOOTER = re.compile(
    r"^_This page is kept in the repository, in \[`wiki/(?P<name>[\w-]+\.md)`\]"
    r"\(https://github\.com/[\w.-]+/[\w.-]+/blob/main/wiki/(?P=name)\), and copied here automatically\."
)


def names(page: Path) -> list[str]:
    """Backticked file and folder names: with a slash, or a known extension; no placeholders."""
    out = []
    for token in re.findall(r"`([^`\s]+)`", page.read_text(encoding="utf-8")):
        if any(ch in token for ch in "<>{}*()#@"):
            continue
        if "/" in token.strip("/") or token.endswith("/") or token.endswith(EXTENSIONS):
            out.append(token)
    return out


TRACKED = tracked_files(ROOT)
# The tracked files and every folder that holds one.
TRACKED_PATHS = set(TRACKED) | {d.as_posix() for p in TRACKED for d in Path(p).parents if d.as_posix() != "."}


def resolve(token: str, tracked: set[str] = TRACKED_PATHS) -> str | None:
    """Why a named path doesn't hold, or None if it does.

    A path is looked up from the root, the package, its sources and the site, among the files git
    tracks (so a stray copy in an ignored folder never stands in for a file that is gone). A bare file
    name that isn't at one of those places must name exactly one tracked file, or the page must say
    which one it means."""
    path = token.rstrip("/")
    if any(base + path in tracked for base in BASES):
        return None
    if "/" in path or token.endswith("/"):
        return "no such tracked path"
    hits = sorted(p for p in tracked if p.rsplit("/", 1)[-1] == path)
    if not hits:
        return "no such tracked file"
    if len(hits) > 1:
        return f"names {len(hits)} files ({', '.join(hits)}): write its path"
    return None


def slug(heading: str) -> str:
    """The anchor GitHub gives a heading: lower case, punctuation dropped, spaces as hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def heading_anchors(text: str) -> set[str]:
    """The anchors of a page's headings, outside code blocks."""
    text = FENCE.sub("", text)
    return {slug(m) for m in re.findall(r"^#{1,6} (.+?)\s*#*$", text, re.M)}


def generated_pages(src: Path = ROOT / "src/traceconomics") -> set[str]:
    """Every page the generators can write: the fixed ones, the suites', and one per package."""
    per_package = packages(src, ROOT)
    return (
        set(FIXED_PAGES)
        | set(SUITE_PAGES.values())
        | {f"Code-{p}" for p in per_package}
        | {f"Code-map-{p}" for p in per_package}
        | {f"Code-map-{SITE}"}
    )


def generated_anchors() -> dict[str, set[str]]:
    """The anchors a link may point at in a generated page: those the page can be rendered for here.

    Checks and Rules are rendered from their registries (no network: the branch rules aren't
    needed for the headings); each suite's page has an anchor per area and per case. Anchors into
    any other generated page aren't allowed, since nothing here can tell whether they hold."""
    out = {
        "Checks": heading_anchors(checks_page.page(ROOT, "owner/name", checks_page.registry(ROOT), False)),
        "Rules-guides-and-sensors": heading_anchors(rules_page.page(rules_page.registry(ROOT), "owner/name")),
    }
    for case in declared_ids(ROOT):
        suite, area, _ = case.split("-")
        out.setdefault(SUITE_PAGES[suite], set()).update({area.lower(), case.lower()})
    return out


def wiki_links(text: str) -> list[tuple[str, str]]:
    """Links to other wiki pages, as (page, anchor): not addresses, absolute paths or files."""
    out = []
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        page, _, anchor = target.partition("#")
        if re.match(r"^[a-z]+:|^/|\.", page) or "/" in page:
            continue
        out.append((page, anchor))
    return out


def anchor_problems(links, hand: dict[str, str], generated: set[str], anchors: dict[str, set[str]], own: str):
    """Every link whose page or anchor isn't there, one line each."""
    wrong = []
    for page, anchor in links:
        target = page or own
        if target in hand:
            if anchor and anchor not in heading_anchors(hand[target]):
                wrong.append(f"{page}#{anchor}: no such heading")
        elif target in generated:
            if anchor and anchor not in anchors.get(target, set()):
                wrong.append(f"{page}#{anchor}: no such anchor that can be checked here")
        else:
            wrong.append(f"{page}: no such page, hand-written or generated")
    return wrong


# A test case ID on a page, and a range of them written out in full: "PY-ENG-008 to PY-ENG-010".
CASE_ID = re.compile(r"\b((?:PY|PW|VT|SEL)-[A-Z0-9]+-)(\d{3})\b")
CASE_RANGE = re.compile(r"\b((?:PY|PW|VT|SEL)-[A-Z0-9]+-)(\d{3}) to \1(\d{3})\b")
# The short form, which no test can check: "PY-ENG-008 to 010", "PY-CALIB-003 and 004".
SHORT_RANGE = re.compile(r"\b(?:PY|PW|VT|SEL)-[A-Z0-9]+-\d{3}\s+(?:to|and)\s+\d{3}\b")
DECLARED = declared_ids(ROOT)
RENAMED = renamed()


def whole_areas_typed(text: str) -> list[str]:
    """Ranges from an area's first case typed by hand: a claim to the whole area, which goes stale."""
    outside = GEN_BLOCK.sub("", text)
    return [f"{p}{a} to {p}{b}" for p, a, b in CASE_RANGE.findall(outside) if a == "001"]


def figure_problems(pages: dict[str, str], listed: dict[str, dict[str, str]]) -> list[str]:
    """Where the typed numbers and the list disagree: unlisted, listed but gone, without a reason."""
    wrong = []
    for name in sorted(set(listed) - set(pages)):
        wrong.append(f"{name}: listed, but no such page")
    for name in sorted(set(listed) & wiki_blocks.FIGURES_EXEMPT):
        wrong.append(f"{name}: listed, but the ratchet leaves this page out")
    for name, text in sorted(pages.items()):
        if name in wiki_blocks.FIGURES_EXEMPT:
            continue
        found, entries = set(wiki_blocks.figures(text)), listed.get(name, {})
        wrong += [
            f"{name}: {f} is typed in: make it a block, or list it with its reason"
            for f in sorted(found - set(entries))
        ]
        wrong += [f"{name}: {f} is listed but no longer on the page: remove it" for f in sorted(set(entries) - found)]
        wrong += [f"{name}: {f} has no reason" for f, why in sorted(entries.items()) if not str(why).strip()]
    return wrong


def test_there_are_pages():
    """PY-WIKI-001: the wiki has its home page and sidebar

    Given the hand-written wiki pages in wiki/
    When their names are listed
    Then they include Home and _Sidebar
    """
    assert {p.stem for p in PAGES} >= {"Home", SIDEBAR}


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_named_paths_exist(page):
    """PY-WIKI-002: every path a wiki page names is a file or folder git tracks, and only one

    Given a hand-written wiki page
    When the backticked file and folder names in it are collected (with a slash or a known extension, no placeholders)
    Then each one is tracked, under the root, the package, its sources or the site
    And a bare file name found nowhere there names exactly one tracked file
    """
    missing = [f"{t}: {why}" for t in names(page) if (why := resolve(t))]
    assert missing == [], f"{page.name} names paths that don't hold:\n" + "\n".join(missing)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_wiki_links_have_a_page(page):
    """PY-WIKI-003: every link to another wiki page has a page behind it

    Given a hand-written wiki page
    When its links to other wiki pages are collected (not URLs, absolute paths or relative files)
    Then each one has a page in wiki/, or names a page the generators write: a fixed one, a suite's, or one per package of the code
    """
    hand = {p.stem for p in PAGES}
    generated = generated_pages()
    missing = [x for x, _ in wiki_links(page.read_text(encoding="utf-8")) if x and x not in hand | generated]
    assert missing == [], f"{page.name} links to wiki pages that don't exist: {missing}"


@pytest.mark.parametrize("page", METHOD_PAGES)
def test_every_block_on_a_method_page_names_its_source(page):
    """PY-WIKI-005: every code block on a method page is generated from the module it shows

    Given the price index and household group method pages
    When their fenced code blocks are listed
    Then the page has at least one
    And each one sits inside a `<!-- gen: docstring <module> code <n> -->` block, so it is written from the code
    """
    text = (WIKI / page).read_text(encoding="utf-8")
    blocks = FENCE.findall(text)
    generated = "".join(body for spec, body in GEN_BLOCK.findall(text) if spec.split()[0] == "docstring")
    assert blocks, f"{page} has no code block: is this list out of date?"
    loose = [b for b in blocks if b not in generated]
    assert loose == [], f"{page}: code blocks not written from a docstring:\n" + "\n---\n".join(loose)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_test_id_a_page_names_exists(page):
    """PY-WIKI-006: every test case ID a hand-written page names exists, a range of them included

    Given a hand-written wiki page
    When the test case IDs it names are read, each range "A to B" as every ID from A to B
    Then each one is declared by a test in the repository, and none is an ID renamed away
    And no range is written in the short form ("PY-ENG-008 to 010"), which can't be checked
    """
    text = page.read_text(encoding="utf-8")
    named = {prefix + n for prefix, n in CASE_ID.findall(text)}
    for prefix, a, b in CASE_RANGE.findall(text):
        named |= {f"{prefix}{n:03d}" for n in range(int(a), int(b) + 1)}
    wrong = [f"{i}: renamed to {RENAMED[i]}" for i in sorted(named) if i in RENAMED]
    wrong += [f"{i}: no test declares it" for i in sorted(named) if i not in RENAMED and i not in DECLARED]
    wrong += [f"{m}: write the second ID in full" for m in SHORT_RANGE.findall(text)]
    assert wrong == [], f"{page.name}:\n" + "\n".join(wrong)


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_generated_blocks_match_the_code(page):
    """PY-WIKI-007: every block a page takes from the code says what the code says today

    Given a hand-written wiki page with `<!-- gen: … -->` blocks
    When each block is written again from the repository (tests/catalog/wiki_blocks.py)
    Then every block can be written: a known block, its arguments right, its source in the shape it reads
    And the page is unchanged, so a change to the code fails until the page follows (`--write`)
    """
    text = page.read_text(encoding="utf-8")
    new, problems = wiki_blocks.fill(text)
    assert problems == [], f"{page.name}:\n" + "\n".join(problems)
    assert new == text, f"{page.name}: generated blocks out of date: run `{wiki_blocks.FIX}`"


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_a_whole_area_comes_from_a_block(page):
    """PY-WIKI-008: a range from an area's first case is a generated block, never typed

    Given a hand-written wiki page
    When the case ranges it types outside generated blocks are read
    Then none starts at an area's first case (-001): that claims the whole area, and is written by `<!-- gen: cases <AREA> -->`
    """
    typed = whole_areas_typed(page.read_text(encoding="utf-8"))
    assert typed == [], f"{page.name}: use `<!-- gen: cases <AREA> --><!-- /gen -->` for {typed}"


GENERATED_ANCHORS = generated_anchors()


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_anchors_match_a_heading(page):
    """PY-WIKI-009: every link to a part of a page points at a heading that is there

    Given a hand-written wiki page
    When its links with an anchor (`Page#part`, `#part`) are read
    Then a hand-written page has a heading with that anchor
    And a generated page has it when rendered here (Checks, Rules: guides and sensors, a suite's areas and cases); an anchor into any other generated page is refused
    """
    hand = {p.stem: p.read_text(encoding="utf-8") for p in PAGES}
    links = [(p, a) for p, a in wiki_links(hand[page.stem]) if a]
    wrong = anchor_problems(links, hand, generated_pages(), GENERATED_ANCHORS, page.stem)
    assert wrong == [], f"{page.name}:\n" + "\n".join(wrong)


@pytest.mark.parametrize("page", [p for p in PAGES if p.stem != SIDEBAR], ids=lambda p: p.name)
def test_every_page_says_where_it_is_kept(page):
    """PY-WIKI-010: every hand-written page ends by saying it is kept in the repository

    Given a hand-written wiki page other than the sidebar
    When its last line is read
    Then it is the note naming the page's own file in wiki/, so a reader knows an edit on the wiki is replaced
    """
    last = page.read_text(encoding="utf-8").rstrip().splitlines()[-1]
    m = FOOTER.match(last)
    assert m and m.group("name") == page.name, f"{page.name}: the last line isn't the note naming wiki/{page.name}"


def test_typed_numbers_are_listed():
    """PY-WIKI-011: every number typed into a hand-written page is listed with its reason, and only those

    Given the hand-written wiki pages, the method pages and the sidebar left out
    When the numbers typed outside generated blocks, code, links, dates and test IDs are read
    Then each one is listed for its page in tests/wiki_figures.toml, with a reason
    And every listed number is still on its page, so the list can only shrink unless a person adds to it
    """
    listed = tomllib.loads(FIGURES.read_text(encoding="utf-8"))
    wrong = figure_problems({p.stem: p.read_text(encoding="utf-8") for p in PAGES}, listed)
    assert wrong == [], "tests/wiki_figures.toml:\n" + "\n".join(wrong)


def test_a_stale_block_is_found_and_written():
    """PY-WIKI-012: a block that no longer says what the code says is found, and one run writes it

    Given a page whose inline block and whole-line block hold old text
    When the blocks are written again
    Then both differ from the old page, the inline one inside its sentence, the whole-line one as its own paragraph
    And writing the result again changes nothing
    """
    old = (
        "Floor <!-- gen: value tests/coverage/overview.py FLOOR % -->1%<!-- /gen --> here.\n\n"
        "<!-- gen: docstring traceconomics.engine.chain code 1 -->\nold\n<!-- /gen -->\n"
    )
    new, problems = wiki_blocks.fill(old)
    assert problems == []
    assert new != old
    floor = wiki_blocks.value("tests/coverage/overview.py", "FLOOR", "%")
    assert f"-->{floor}<!-- /gen --> here." in new
    assert "\n\n```text\nlink(y, m)" in new and "```\n\n<!-- /gen -->" in new
    assert wiki_blocks.fill(new) == (new, [])


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("A <!-- gen: nothing-like-it --><!-- /gen --> b", "unknown block"),
        ("A <!-- gen: cases PY-ZZZNONE --><!-- /gen --> b", "no test declares"),
        ("A <!-- gen: value tests/coverage/overview.py --><!-- /gen --> b", "wrong arguments"),
        ("A <!-- gen: value tests/coverage/overview.py NO_SUCH --><!-- /gen --> b", "no constant"),
        ("A <!-- gen: tokens space --> b", "has no"),
        ("<!-- gen: token --control-h --><!-- /gen --> starts the line", "can't start its line"),
        ("A <!-- gen: data-states --><!-- /gen --> b", "several lines"),
    ],
)
def test_a_block_that_cant_be_written_is_refused(text, problem):
    """PY-WIKI-013: a block that can't be written is refused with a message, never left as it was

    Given a page with a block that can't be written: unknown, wrong arguments, a source without the value, unclosed, starting its line, or several lines inline
    When the blocks are written
    Then a problem names the line and what is wrong
    """
    _, problems = wiki_blocks.fill(text)
    assert any(problem in p for p in problems), problems


def test_a_typed_whole_area_is_refused():
    """PY-WIKI-014: a range from an area's first case typed by hand is found, one inside a block is not

    Given a page typing "PY-ENG-001 to PY-ENG-010", a partial range, and a whole area inside a block
    When the typed ranges are read
    Then only the typed whole area is found
    """
    text = (
        "Tests PY-ENG-001 to PY-ENG-010; also PY-ENG-008 to PY-ENG-010; "
        "<!-- gen: cases PY-JAN -->[PY-JAN-001 to PY-JAN-004](Tests-pytest#jan)<!-- /gen -->."
    )
    assert whole_areas_typed(text) == ["PY-ENG-001 to PY-ENG-010"]


def test_cases_are_written_as_full_ranges_with_gaps():
    """PY-WIKI-015: an area's cases are written as full ranges, a removed case leaving a gap, linked to the area

    Given an area whose declared cases are 001 to 003, 005 and 007 to 008
    When its block is written
    Then it reads as three full ranges and one ID, linked to the area's part of its suite's page
    """
    ids = {f"PW-ZZ-{n:03d}" for n in (1, 2, 3, 5, 7, 8)}
    assert wiki_blocks.cases("PW-ZZ", ids) == (
        "[PW-ZZ-001 to PW-ZZ-003, PW-ZZ-005, PW-ZZ-007 to PW-ZZ-008](Tests-Playwright#zz)"
    )


def test_anchors_and_pages_that_arent_there_are_refused():
    """PY-WIKI-016: a link to a missing heading, a missing page, or an anchor no one can check is refused

    Given a page "A" with the heading "Run it, first", and a generated page "G" with the anchor "known"
    When links to A's heading, a misspelt heading, an unknown page, G's known and unknown anchors and an unchecked generated page are checked
    Then only the good heading and G's known anchor pass
    """
    hand = {"A": "# Title\n\n## Run it, first\n\n```\n## not a heading\n```\n"}
    links = [("A", "run-it-first"), ("A", "run-it"), ("", "not-a-heading"), ("Nope", ""), ("G", "known")]
    links += [("G", "unknown"), ("H", "part")]
    wrong = anchor_problems(links, hand, {"G", "H"}, {"G": {"known"}}, "A")
    assert wrong == [
        "A#run-it: no such heading",
        "#not-a-heading: no such heading",
        "Nope: no such page, hand-written or generated",
        "G#unknown: no such anchor that can be checked here",
        "H#part: no such anchor that can be checked here",
    ]


def test_the_generated_page_names_are_the_generators():
    """PY-WIKI-017: every fixed page name the links are checked against is still written by its generator

    Given the fixed generated pages and the generator named for each
    When each generator's source is read
    Then it writes a page of that name
    """
    missing = [
        f"{name}: not in {path}"
        for name, path in FIXED_PAGES.items()
        if not re.search(rf"[\"'`]{re.escape(name)}(\.md)?[\"'`]", (ROOT / path).read_text(encoding="utf-8"))
    ]
    assert missing == []


def test_the_wiki_workflow_writes_the_blocks():
    """PY-WIKI-018: the wiki's workflow writes the generated blocks on its copy of the pages

    Given the workflow that publishes the wiki
    When its steps are read
    Then it runs wiki_blocks.py with --write on the copied pages, after copying them and before pushing
    """
    text = (ROOT / ".github/workflows/wiki.yml").read_text(encoding="utf-8")
    copy = text.find("wiki/*.md .")
    blocks, push = text.find("wiki_blocks.py", copy), text.find("push -q", copy)
    assert -1 < copy < blocks < push, "wiki.yml must run tests/catalog/wiki_blocks.py --write after copying wiki/"
    assert "--write" in text[blocks : text.find("\n", blocks)]


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("Runs every 5 minutes, 90% of 1,200 runs at 13:00 in 2026.", ["5", "90%", "1,200", "13:00", "2026"]),
        ("Not `42`, not [x](Page-7), not 2026-11-28, not PY-ENG-012, not https://a.b/9.", []),
        ("1. a numbered item\n<!-- gen: x -->12<!-- /gen --> and V1, x86, ISO 3166-1, 44px.", ["3166", "44px"]),
        ("```text\n9 in code\n```\n", []),
    ],
)
def test_typed_numbers_are_found(text, found):
    """PY-WIKI-019: the typed-numbers ratchet sees numbers in prose, and nothing that can't drift

    Given a page's text
    When the typed numbers are read
    Then numbers in prose are found with their unit, a time whole
    And code, links, dates, test IDs, addresses, list markers, blocks and numbers inside words are not
    """
    assert wiki_blocks.figures(text) == found


def test_the_figure_list_fails_both_ways():
    """PY-WIKI-020: the list of typed numbers fails on a new number, on one gone, and on a missing reason

    Given a page typing "12 runs" and "5%", and a list with 5% (no reason), 7 (gone) and a page that doesn't exist
    When they are compared
    Then the new number, the gone one, the missing reason and the unknown page are each reported
    """
    wrong = figure_problems({"Page": "12 runs, 5% of them."}, {"Page": {"5%": "", "7": "old"}, "Gone": {"1": "x"}})
    assert wrong == [
        "Gone: listed, but no such page",
        "Page: 12 is typed in: make it a block, or list it with its reason",
        "Page: 7 is listed but no longer on the page: remove it",
        "Page: 5% has no reason",
    ]


def test_a_path_must_be_tracked_and_unique():
    """PY-WIKI-021: a named path is refused when git doesn't track it or a bare name is ambiguous

    Given tracked files `src/traceconomics/job.py`, `tests/catalog/history.py` and `src/traceconomics/sources/elstat/history.py`
    When `job.py`, `sources/`, `history.py`, `tests/catalog/history.py`, `gone.py` and `mutants/x.py` are resolved
    Then the first two and the full path hold, the ambiguous bare name and the untracked ones are refused with a reason
    """
    files = ["src/traceconomics/job.py", "tests/catalog/history.py", "src/traceconomics/sources/elstat/history.py"]
    tracked = set(files) | {parent.as_posix() for f in files for parent in Path(f).parents if parent.as_posix() != "."}
    assert resolve("job.py", tracked) is None
    assert resolve("sources/", tracked) is None
    assert resolve("tests/catalog/history.py", tracked) is None
    assert "names 2 files" in resolve("history.py", tracked)
    assert resolve("gone.py", tracked) == "no such tracked file"
    assert resolve("mutants/x.py", tracked) == "no such tracked path"
