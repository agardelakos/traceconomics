"""The untuned baseline: a large general model on this machine, told the task, the rules and the page list.

    STRATA_KEY=… python -I tests/pagefinder/run.py --finder llm --split dev --out DIR

No training: the model gets, in one prompt, the answer format, the answer rules from this folder's
README, every page with its English and Greek title, and every setting with its values; then the
question. It answers in JSON. The schema the trained generative model is held to is sent too, but
the local server tried (Strata, 2026-12-01) ignores both ``response_format`` and ``json_schema``, so
this baseline's output is unconstrained: a malformed answer or a page written differently counts
wrong, as for every finder. It answers "do you need fine-tuning at all, or
would prompting a bigger model do?", and what that costs in time per question.

Only an OpenAI-compatible server on 127.0.0.1 is contacted (never a hosted service). Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from pagefinder import encode, schema  # noqa: E402  (after the path line above, so the script also runs on its own)

URL = "http://127.0.0.1:8080/v1"
NAME = "llm"


def instructions(catalog: dict[str, Any], root: Path = HERE.parents[1]) -> str:
    """The task, the rules, the pages and the settings, as one system prompt."""
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    rules_text = (
        readme[readme.index("## Answer rules") : readme.index("## Known limits")]
        if "## Known limits" in readme
        else readme[readme.index("## Answer rules") :]
    )
    labels = json.loads((root / "site/src/i18n/en.json").read_text(encoding="utf-8"))
    pages = "\n".join(f'- "{p}": {e["title"]["en"]} / {e["title"]["el"]}' for p, e in sorted(catalog["pages"].items()))
    explore = catalog["pages"][encode.EXPLORE]["params"]
    settings = "\n".join(
        f"- {k}: "
        + ", ".join(f"{v}{' (' + labels.get('group.' + v, '') + ')' if k == 'groups' else ''}" for v in spec["values"])
        + f"; default {spec['default']}"
        for k, spec in sorted(explore.items())
    )
    starts = ", ".join(catalog["pages"][encode.CALCULATOR]["params"]["from"]["values"])
    return f"""You are the page finder of TracEconomics, a website about inflation in Greece. A reader types a question (English, Greek or Greeklish); you answer with the ONE page of the site that answers it, as JSON, and nothing else.

Answer format (JSON):
- {{"status": "found", "page": PAGE, "params": {{...}}}}: the page that answers it; params only for settings the question asks for, never a default.
- {{"status": "closest", "page": PAGE, "reason": REASON}}: the site lacks it, but this page is near (params allowed).
- {{"status": "not_available", "reason": REASON}}: nothing on the site answers it.
REASON is one of: {", ".join(f"{k} ({v})" for k, v in schema.REASONS.items())}.

{rules_text}
Pages: PAGE is one of these strings, copied exactly (no leading slash; the home page is "/"):
{pages}

Explore ({encode.EXPLORE}) settings (params keys and values; groups is a list, at most {explore["groups"]["max"]}):
{settings}

Calculator ({encode.CALCULATOR}) setting: from (the starting group): {starts}; default {catalog["pages"][encode.CALCULATOR]["params"]["from"]["default"]}.

Reply with the JSON object only."""


class Finder:
    name = NAME

    def __init__(self, catalog: dict[str, Any], key: str | None = None) -> None:
        self.key = key if key is not None else os.environ.get("STRATA_KEY", "")
        self.system = instructions(catalog)
        self.schema = encode.json_schema(encode.Labels.from_catalog(catalog))
        with urllib.request.urlopen(self._req("/models"), timeout=30) as r:  # local server only
            self.model = json.loads(r.read())["data"][0]["id"]
        self.version = self.model
        self.use_schema = True

    def _req(self, path: str, body: dict | None = None) -> urllib.request.Request:
        data = json.dumps(body).encode() if body is not None else None
        return urllib.request.Request(
            URL + path, data, {"Content-Type": "application/json", "Authorization": f"Bearer {self.key}"}
        )

    def find(self, question: str) -> schema.Answer:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": self.system}, {"role": "user", "content": question}],
            "temperature": 0,
            "seed": 1,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if self.use_schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": self.schema}}
        try:
            with urllib.request.urlopen(self._req("/chat/completions", body), timeout=600) as r:  # local server only
                text = json.loads(r.read())["choices"][0]["message"]["content"]
        except urllib.error.HTTPError:
            if not self.use_schema:
                raise
            self.use_schema = False  # the server refused the schema: answer without it, and say so in the version
            self.version += "-noschema"
            return self.find(question)
        m = re.search(r"\{.*\}", text, re.S)
        try:
            answer = json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            answer = None
        return answer if isinstance(answer, dict) else {"status": "malformed", "raw": text}  # type: ignore[typeddict-item]  (counted wrong)
