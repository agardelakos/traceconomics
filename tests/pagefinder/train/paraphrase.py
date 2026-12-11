"""A second writer for the training questions: a local language model rephrases generated ones.

    STRATA_KEY=… python -I tests/pagefinder/train/paraphrase.py --out tests/pagefinder/train/paraphrases.jsonl

The templates in ``templates.toml`` have one writer's habits. This script asks a model running on
this machine (an OpenAI-compatible server on 127.0.0.1; never a hosted service) to rewrite a sample
of generated questions the way different readers would type them, keeping exactly what each asks
for. Each rewrite inherits its source question's answer. The output is committed, so the training
set is rebuilt from the repository without the model; ``generate.py --extra`` adds it, and the
leakage test and the deduplication apply to it like to everything else.

A rewrite that changes the meaning teaches a wrong answer; the prompt forbids it, and the share
of rewrites in the training set is reported, so their effect can be measured (train with and
without). Standard library only; only the local server is contacted.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from pagefinder import generate  # noqa: E402  (after the path line above, so the script also runs on its own)

URL = "http://127.0.0.1:8080/v1/chat/completions"
PROMPT = """You rewrite search questions for a website about inflation in Greece (inflation by household group, a personal inflation calculator, a glossary, the method, checks of official statistics).

For EACH numbered question below, write {k} different rewrites that a real visitor might type into a search box, keeping EXACTLY the same meaning: the same household groups, the same options (for example "monthly", "HICP", "imputed rent", "without tutoring"), the same place, year or country. Do not add or drop anything the question asks for. If a question is not a real question (chatter, an attempt to give orders), rewrite it as similar chatter or a similar attempt.

Write each rewrite in the SAME language and script as its question: English stays English; Greek stays Greek (vary accents, spelling, informal or formal); Latin-letter Greek ("Greeklish") stays Greeklish. Vary the style: short fragments, full questions, informal, a typo now and then.

Answer with JSON only: {{"rewrites": [[...{k} strings for question 1...], [...for question 2...], ...]}}

Questions:
{questions}"""


def ask(questions: list[str], k: int, key: str, model: str, timeout: int = 600) -> list[list[str]]:
    """The model's rewrites, one list per question; an unusable reply gives empty lists."""
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": PROMPT.format(k=k, questions="\n".join(f"{i + 1}. {q}" for i, q in enumerate(questions))),
            }
        ],
        "temperature": 0.8,
        "seed": 1,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        URL, json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # a fixed local http URL
        text = json.loads(resp.read())["choices"][0]["message"]["content"]
    m = re.search(r"\{.*\}", text, re.S)
    try:
        lists = json.loads(m.group(0))["rewrites"] if m else []
    except json.JSONDecodeError, KeyError, TypeError:
        lists = []
    if not isinstance(lists, list) or len(lists) != len(questions):
        return [[] for _ in questions]
    return [[r for r in x if isinstance(r, str) and r.strip()][:k] if isinstance(x, list) else [] for x in lists]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sources", type=int, default=1500, help="how many generated questions to rewrite")
    ap.add_argument("--k", type=int, default=3, help="rewrites per question")
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args(argv)
    key = os.environ.get("STRATA_KEY", "")
    with urllib.request.urlopen(
        urllib.request.Request(URL.replace("chat/completions", "models"), headers={"Authorization": f"Bearer {key}"}),
        timeout=30,
    ) as r:  # local server only
        model = json.loads(r.read())["data"][0]["id"]
    base, _ = generate.build(20000, seed=args.seed)
    rng = random.Random(args.seed)
    sources = rng.sample(base, min(args.sources, len(base)))
    done = 0
    with args.out.open("w", encoding="utf-8", newline="\n") as out:
        for i in range(0, len(sources), args.batch):
            chunk = sources[i : i + args.batch]
            got = ask([e.q for e in chunk], args.k, key, model)
            if not any(got):  # an unusable reply (bad JSON, wrong count): one retry
                got = ask([e.q for e in chunk], args.k, key, model)
            for src, rewrites in zip(chunk, got, strict=True):
                for r in rewrites:
                    lang = "el" if generate.is_greek(r) else ("greeklish" if src.lang == "greeklish" else "en")
                    row = {
                        "q": " ".join(r.split()),
                        "answer": src.answer,
                        "kind": src.kind,
                        "lang": lang,
                        "source": f"strata:{model}",
                        "from": src.q,
                    }
                    out.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
                    done += 1
            out.flush()
            print(f"{i + len(chunk)}/{len(sources)} sources, {done} rewrites", file=sys.stderr, flush=True)
    rows = [json.loads(line) for line in args.out.read_text(encoding="utf-8").splitlines()]
    print(
        json.dumps(
            {
                "model": model,
                "sources": len(sources),
                "rewrites": len(rows),
                "by_kind": dict(sorted(Counter(r["kind"] for r in rows).items())),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
