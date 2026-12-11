"""Answers as a classifier's targets, and back: what an encoder model (mmBERT) learns to output.

An encoder doesn't write text; it gives a score to each of a fixed set of outputs. So an answer is
split into parts, each one "head" of the model:

- **route**: one class per (status, page, reason) a finder may answer: every catalog page as
  ``found``; the pages that can stand in for something the site lacks as ``closest`` (the
  Greece-wide figures for a region or an early year; the groups page for a missing group); and
  ``not_available`` with each reason;
- **groups**: one yes/no output per Explore group (several may be on);
- **one head per Explore setting** and **one for the calculator's start**, each with its default
  as a class.

``Labels.encode`` turns an answer into these targets; ``Labels.decode`` turns the model's outputs
back into an answer, keeping only what the route's page reads and leaving defaults out, so a
decoded answer always passes ``schema.check``. Built from the catalog alone. Standard library only.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import schema  # noqa: E402  (after the path line above, so the script also runs on its own)

EXPLORE = "gr/inflation-by-group/explore/"
CALCULATOR = "gr/inflation-by-group/calculator/"
GROUPS_PAGE = "gr/inflation-by-group/groups/"
SAME_QUESTION = "gr/official-figures-consistency/same-question/"

Route = tuple[str, str, str]  # (status, page, reason); "" where absent


def closest_routes(pages: list[str]) -> list[Route]:
    """The pages that may stand in for something the site lacks, with why (answer rules 8)."""
    figures = [EXPLORE] + [p for p in pages if p.startswith(SAME_QUESTION) and p != SAME_QUESTION]
    out: list[Route] = [("closest", p, r) for p in figures for r in ("region", "period")]
    out.append(("closest", GROUPS_PAGE, "group"))
    return [r for r in out if r[1] in pages]


@dataclass
class Labels:
    """The model's outputs, in a fixed order read from the catalog."""

    routes: list[Route]
    groups: list[str]
    default_groups: list[str]
    max_groups: int
    settings: dict[str, list[str]]  # Explore's single-value settings: their values, default first
    starts: list[str]  # the calculator's ``from`` values, default first
    _route_index: dict[Route, int] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        self._route_index = {r: i for i, r in enumerate(self.routes)}

    @classmethod
    def from_catalog(cls, catalog: dict[str, Any]) -> Labels:
        pages = sorted(catalog["pages"])
        explore = catalog["pages"][EXPLORE]["params"]
        start = catalog["pages"][CALCULATOR]["params"]["from"]
        routes: list[Route] = [("found", p, "") for p in pages]
        routes += closest_routes(pages)
        routes += [("not_available", "", r) for r in schema.REASONS]
        settings = {
            k: [spec["default"]] + [v for v in spec["values"] if v != spec["default"]]
            for k, spec in sorted(explore.items())
            if k not in schema.LIST_PARAMS
        }
        return cls(
            routes=routes,
            groups=list(explore["groups"]["values"]),
            default_groups=list(explore["groups"]["default"]),
            max_groups=int(explore["groups"]["max"]),
            settings=settings,
            starts=[start["default"]] + [v for v in start["values"] if v != start["default"]],
        )

    def encode(self, answer: schema.Answer) -> dict[str, Any]:
        """The targets for one answer. Raises KeyError for an answer no head can express."""
        route: Route = (answer["status"], answer.get("page", ""), answer.get("reason", ""))
        params = answer.get("params") or {}
        groups = params.get("groups", [])
        if isinstance(groups, str):
            raise KeyError("groups must be a list")
        unknown = set(params) - set(self.settings) - {"groups", "from"}
        if unknown:
            raise KeyError(f"no head for {sorted(unknown)}")
        on = set(groups)
        if on == set(self.default_groups):
            on = set()  # Explore's own default groups: the same link as none named
        if on - set(self.groups):
            raise KeyError(f"unknown groups {sorted(on - set(self.groups))}")
        return {
            "route": self._route_index[route],
            "groups": [1 if g in on else 0 for g in self.groups],
            "settings": {k: values.index(str(params.get(k, values[0]))) for k, values in self.settings.items()},
            "from": self.starts.index(str(params.get("from", self.starts[0]))),
        }

    def decode(
        self, route: int, group_scores: list[float], settings: dict[str, int], start: int, threshold: float = 0.5
    ) -> schema.Answer:
        """An answer from the heads' outputs; only what the route's page reads, defaults left out.

        Groups are those scoring at least ``threshold``, at most ``max_groups`` (the highest), in
        the catalog's order; Explore's own default set counts as none named."""
        status, page, reason = self.routes[route]
        answer: schema.Answer = {"status": status}  # type: ignore[typeddict-item]  (status comes from the catalog's route list)
        if page:
            answer["page"] = page
        if reason:
            answer["reason"] = reason
        params: dict[str, str | list[str]] = {}
        if page == EXPLORE:
            chosen = sorted((i for i, s in enumerate(group_scores) if s >= threshold), key=lambda i: -group_scores[i])[
                : self.max_groups
            ]
            names = [self.groups[i] for i in sorted(chosen)]
            if names and set(names) != set(self.default_groups):
                params["groups"] = names
            for key, values in self.settings.items():
                if settings.get(key, 0):
                    params[key] = values[settings[key]]
        elif page == CALCULATOR and start:
            params["from"] = self.starts[start]
        if params:
            answer["params"] = params
        return answer

    def sizes(self) -> dict[str, int]:
        """How many outputs each head has."""
        return {
            "route": len(self.routes),
            "groups": len(self.groups),
            **{f"setting:{k}": len(v) for k, v in self.settings.items()},
            "from": len(self.starts),
        }


def json_schema(labels: Labels) -> dict[str, Any]:
    """Every answer the heads can express, as a JSON schema, properties in sorted order (as answers are
    written with ``sort_keys``): for holding a generative model's output to the catalog."""
    params: dict[str, Any] = {
        "from": {"enum": labels.starts[1:]},
        "groups": {"type": "array", "items": {"enum": labels.groups}, "minItems": 1, "maxItems": labels.max_groups},
    }
    for k, values in labels.settings.items():
        params[k] = {"enum": values[1:]}
    p = {"type": "object", "properties": dict(sorted(params.items())), "additionalProperties": False}
    found = sorted({page for s, page, _ in labels.routes if s == "found"})
    closest = sorted({page for s, page, _ in labels.routes if s == "closest"})
    reasons = sorted(schema.REASONS)

    def variant(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}

    return {
        "anyOf": [
            variant({"page": {"enum": found}, "params": p, "status": {"const": "found"}}, ["status", "page"]),
            variant(
                {"page": {"enum": closest}, "params": p, "reason": {"enum": reasons}, "status": {"const": "closest"}},
                ["status", "page", "reason"],
            ),
            variant({"reason": {"enum": reasons}, "status": {"const": "not_available"}}, ["status", "reason"]),
        ]
    }
