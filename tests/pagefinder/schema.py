"""The page finder's answer format, shared by every finder (the rules now, trained models later).

A finder reads a reader's question and answers with one of three statuses:

- ``found``: the page that answers it, with the settings the question asks for;
- ``closest``: the site lacks it, but a page is near (a Greek region: the Greece page), with the reason;
- ``not_available``: nothing on the site answers it, with the reason.

``page`` is a site path without its language (``gr/inflation-by-group/explore/``), exactly an
address in the site's ``sitemap.xml`` minus ``en/`` or ``el/``; the language home is ``/``. A finder
never writes a URL: code builds the link in the language of the page the reader is on, so a wrong
or made-up address can't reach a reader. Standard library only.
"""

from __future__ import annotations

from typing import Literal, NotRequired, TypedDict

Status = Literal["found", "closest", "not_available"]
STATUSES: tuple[Status, ...] = ("found", "closest", "not_available")

# Why the site can't answer, as a closed list: a finder picks one, it never writes its own.
REASONS: dict[str, str] = {
    "topic": "a subject the site doesn't cover (unemployment, house prices, the weather)",
    "region": "a part of a country; the site shows whole countries",
    "country": "a country the site doesn't cover yet",
    "period": "a time the data doesn't reach (before the series start, or the future)",
    "group": "a household group the site doesn't have",
    "not_a_question": "no question the site could answer (greetings, instructions, noise)",
}

# Settings whose values are lists (Explore's groups); every other setting holds one value.
LIST_PARAMS = frozenset({"groups"})


class Answer(TypedDict):
    """One finder answer. ``page`` is absent for ``not_available``; ``reason`` for ``found``."""

    status: Status
    page: NotRequired[str]
    params: NotRequired[dict[str, str | list[str]]]
    reason: NotRequired[str]


def check(answer: object, pages: set[str] | None = None) -> list[str]:
    """What is wrong with an answer's shape (empty when nothing is). With ``pages``, the page must be one of them."""
    if not isinstance(answer, dict):
        return ["not an object"]
    problems: list[str] = []
    extra = set(answer) - {"status", "page", "params", "reason"}
    if extra:
        problems.append(f"unknown fields: {', '.join(sorted(extra))}")
    status = answer.get("status")
    if status not in STATUSES:
        return [*problems, f"status {status!r} is not one of {', '.join(STATUSES)}"]
    page = answer.get("page")
    if status == "not_available":
        if page is not None:
            problems.append("not_available names no page")
        if answer.get("params"):
            problems.append("not_available has no settings")
    elif not isinstance(page, str) or not page:
        problems.append(f"{status} needs a page")
    elif pages is not None and page not in pages:
        problems.append(f"page {page!r} is not in the catalog")
    reason = answer.get("reason")
    if status == "found":
        if reason is not None:
            problems.append("found gives no reason")
    elif reason not in REASONS:
        problems.append(f"{status} needs a reason from the list, not {reason!r}")
    params = answer.get("params", {})
    if not isinstance(params, dict):
        problems.append("params is not an object")
    else:
        for key, value in params.items():
            if key in LIST_PARAMS:
                if not (isinstance(value, list) and value and all(isinstance(v, str) for v in value)):
                    problems.append(f"{key} must be a non-empty list of strings")
            elif not isinstance(value, str):
                problems.append(f"{key} must be a string")
    return problems


def same(a: Answer, b: Answer) -> bool:
    """Whether two answers mean the same: list settings compare as sets (their order is free)."""
    if (a["status"], a.get("page"), a.get("reason")) != (b["status"], b.get("page"), b.get("reason")):
        return False
    pa, pb = a.get("params", {}), b.get("params", {})
    if set(pa) != set(pb):
        return False
    for key, value in pa.items():
        other = pb[key]
        if key in LIST_PARAMS:
            if sorted(value) != sorted(other):
                return False
        elif value != other:
            return False
    return True
