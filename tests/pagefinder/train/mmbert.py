"""mmBERT-small as a page finder: one encoder, several output heads, trained on the generated questions.

    run.sh python /repo/tests/pagefinder/train/mmbert.py --train /work/train.jsonl --out /work/runs/NAME \
        [--lr 5e-5] [--epochs 6] [--batch 32] [--seed 0]

Inside the training container only (it needs torch). The heads are ``encode.Labels``'s: the route
(status, page, reason), the Explore groups (yes/no each), each Explore setting, the calculator's
start. The encoder reads the question; its token vectors are averaged into one vector, and each
head is one linear layer on it. The loss is the sum of the heads' losses, each counted only where
it applies (groups and settings for Explore routes, the start for the calculator).

Every epoch the model answers the **dev** split (never test); the best epoch by dev accuracy is
kept (early stopping: training stops after ``--patience`` epochs without a better one). The run is
logged in MLflow (parameters, losses, dev accuracy per epoch, the data's hash) and leaves in
``--out``: the encoder, the heads, the labels, and the dev result file in ``run.py``'s format.
bf16 autocast (fp16 is not used: see part 0). Seeded: the same seed and data give the same model.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import time
from pathlib import Path

import torch
from torch import nn

REPO_TESTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_TESTS))
from pagefinder import cases as cases_mod, encode, run, schema  # noqa: E402  (after the path line above)

NAME = "mmbert"


def seed_all(seed: int) -> None:
    random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


class PageFinderModel(nn.Module):
    """The encoder and one linear head per part of the answer."""

    def __init__(self, encoder: nn.Module, hidden: int, sizes: dict[str, int]) -> None:
        super().__init__()
        self.encoder = encoder
        self.heads = nn.ModuleDict({k.replace(":", "__"): nn.Linear(hidden, n) for k, n in sizes.items()})

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor) -> dict[str, torch.Tensor]:
        tokens = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        mask = attention_mask.unsqueeze(-1).to(tokens.dtype)
        pooled = (tokens * mask).sum(1) / mask.sum(1).clamp(min=1)
        return {k.replace("__", ":"): head(pooled) for k, head in self.heads.items()}


def targets(labels: encode.Labels, answers: list[schema.Answer]) -> dict[str, torch.Tensor]:
    """The batch's targets and where each head applies."""
    enc = [labels.encode(a) for a in answers]
    routes = [labels.routes[e["route"]] for e in enc]
    on_explore = torch.tensor([r[1] == encode.EXPLORE for r in routes])
    on_calc = torch.tensor([r[1] == encode.CALCULATOR for r in routes])
    out = {
        "route": torch.tensor([e["route"] for e in enc]),
        "groups": torch.tensor([e["groups"] for e in enc], dtype=torch.float32),
        "from": torch.tensor([e["from"] for e in enc]),
        "explore": on_explore,
        "calc": on_calc,
    }
    for k in labels.settings:
        out[f"setting:{k}"] = torch.tensor([e["settings"][k] for e in enc])
    return out


def loss_of(out: dict[str, torch.Tensor], t: dict[str, torch.Tensor], labels: encode.Labels) -> torch.Tensor:
    ce = nn.functional.cross_entropy
    loss = ce(out["route"].float(), t["route"])
    ex, calc = t["explore"], t["calc"]
    if ex.any():
        loss = loss + nn.functional.binary_cross_entropy_with_logits(out["groups"][ex].float(), t["groups"][ex])
        for k in labels.settings:
            loss = loss + ce(out[f"setting:{k}"][ex].float(), t[f"setting:{k}"][ex])
    if calc.any():
        loss = loss + ce(out["from"][calc].float(), t["from"][calc])
    return loss


class Finder:
    """A trained model as a finder for ``run.py``: ``find(question)`` gives one answer."""

    name = NAME

    def __init__(self, model_dir: Path, device: str = "cuda" if torch.cuda.is_available() else "cpu") -> None:
        from transformers import AutoModel, AutoTokenizer

        meta = json.loads((model_dir / "finder.json").read_text(encoding="utf-8"))
        self.version = meta["version"]
        self.labels = encode.Labels.from_catalog(json.loads((model_dir / "catalog.json").read_text(encoding="utf-8")))
        self.tok = AutoTokenizer.from_pretrained(model_dir / "encoder")
        encoder = AutoModel.from_pretrained(model_dir / "encoder")
        self.model = PageFinderModel(encoder, encoder.config.hidden_size, self.labels.sizes())
        self.model.heads.load_state_dict(torch.load(model_dir / "heads.pt", weights_only=True))
        self.model.to(device).eval()
        self.device, self.max_len = device, meta["max_len"]

    @torch.no_grad()
    def find_many(self, questions: list[str], batch: int = 64) -> list[schema.Answer]:
        answers: list[schema.Answer] = []
        for i in range(0, len(questions), batch):
            enc = self.tok(
                questions[i : i + batch], truncation=True, max_length=self.max_len, padding=True, return_tensors="pt"
            ).to(self.device)
            with torch.autocast(device_type="cuda", dtype=torch.bfloat16, enabled=self.device == "cuda"):
                out = self.model(enc["input_ids"], enc["attention_mask"])
            route = out["route"].float().argmax(-1).tolist()
            groups = torch.sigmoid(out["groups"].float()).tolist()
            start = out["from"].float().argmax(-1).tolist()
            sets = {k: out[f"setting:{k}"].float().argmax(-1).tolist() for k in self.labels.settings}
            answers.extend(
                self.labels.decode(route[j], groups[j], {k: v[j] for k, v in sets.items()}, start[j])
                for j in range(len(route))
            )
        return answers

    def find(self, question: str) -> schema.Answer:
        return self.find_many([question])[0]


def dev_result(finder: Finder, cases: list[cases_mod.Case], data_set: str, version: str) -> dict:
    dev = [c for c in cases if c.split == "dev"]
    answers = dict(zip([c.q for c in dev], finder.find_many([c.q for c in dev]), strict=True))
    return run.run(
        answers.__getitem__, {"name": NAME, "version": version}, cases, "dev", time.strftime("%Y-%m-%d"), data_set
    )


def main(argv: list[str] | None = None) -> int:
    from transformers import AutoModel, AutoTokenizer, get_linear_schedule_with_warmup

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--train", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--base", type=Path, default=Path("/work/models/mmbert-small"))
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--patience", type=int, default=2)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--max-len", type=int, default=64)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--experiment", default="pagefinder-mmbert")
    args = ap.parse_args(argv)

    import mlflow

    seed_all(args.seed)
    catalog = json.loads((REPO_TESTS / "pagefinder/catalog.json").read_text(encoding="utf-8"))
    labels = encode.Labels.from_catalog(catalog)
    rows = [json.loads(line) for line in args.train.read_text(encoding="utf-8").splitlines() if line.strip()]
    data_hash = hashlib.sha256(args.train.read_bytes()).hexdigest()
    cases, problems = cases_mod.load()
    assert not problems, problems
    tok = AutoTokenizer.from_pretrained(args.base)
    encoder = AutoModel.from_pretrained(args.base)
    model = PageFinderModel(encoder, encoder.config.hidden_size, labels.sizes()).cuda()
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    steps_per_epoch = math.ceil(len(rows) / args.batch)
    sched = get_linear_schedule_with_warmup(
        opt, int(0.06 * steps_per_epoch * args.epochs), steps_per_epoch * args.epochs
    )
    gen = torch.Generator().manual_seed(args.seed)
    version = f"{args.out.name}"
    args.out.mkdir(parents=True, exist_ok=True)

    mlflow.set_experiment(args.experiment)
    with mlflow.start_run(run_name=args.out.name):
        mlflow.log_params(
            {
                **{k: str(v) for k, v in vars(args).items()},
                "data_sha256": data_hash,
                "examples": len(rows),
                "commit": os.environ.get("GIT_COMMIT", ""),
            }
        )
        best, best_epoch, waited = -1.0, -1, 0
        for epoch in range(args.epochs):
            model.train()
            order = torch.randperm(len(rows), generator=gen).tolist()
            total, t0 = 0.0, time.time()
            for i in range(0, len(order), args.batch):
                batch = [rows[k] for k in order[i : i + args.batch]]
                enc = tok(
                    [r["q"] for r in batch], truncation=True, max_length=args.max_len, padding=True, return_tensors="pt"
                ).to("cuda")
                t = {k: v.cuda() for k, v in targets(labels, [r["answer"] for r in batch]).items()}
                with torch.autocast(device_type="cuda", dtype=torch.bfloat16):
                    out = model(enc["input_ids"], enc["attention_mask"])
                loss = loss_of(out, t, labels)
                opt.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                opt.step()
                sched.step()
                total += loss.item()
            model.eval()
            finder = _in_memory_finder(model, tok, labels, args.max_len)
            result = dev_result(finder, cases, catalog["data_set"], version)
            acc = sum(r["right"]["all"] for r in result["cases"]) / len(result["cases"])
            mlflow.log_metrics(
                {"train_loss": total / steps_per_epoch, "dev_accuracy": acc, "epoch_seconds": time.time() - t0},
                step=epoch,
            )
            print(f"epoch {epoch + 1}: loss {total / steps_per_epoch:.4f}, dev {acc:.3f}", flush=True)
            if acc > best:
                best, best_epoch, waited = acc, epoch, 0
                model.encoder.save_pretrained(args.out / "encoder")
                tok.save_pretrained(args.out / "encoder")
                torch.save(model.heads.state_dict(), args.out / "heads.pt")
                (args.out / "dev.json").write_text(run.dumps(result), encoding="utf-8", newline="\n")
            else:
                waited += 1
                if waited >= args.patience:
                    break
        (args.out / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        meta = {
            "version": version,
            "max_len": args.max_len,
            "best_epoch": best_epoch + 1,
            "dev_accuracy": best,
            "data_sha256": data_hash,
            "args": {k: str(v) for k, v in vars(args).items()},
        }
        (args.out / "finder.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        mlflow.log_metrics({"best_dev_accuracy": best, "best_epoch": best_epoch + 1})
        mlflow.log_artifact(str(args.out / "dev.json"))
    print(json.dumps({"best_dev_accuracy": best, "best_epoch": best_epoch + 1, "out": str(args.out)}))
    return 0


def _in_memory_finder(model: PageFinderModel, tok, labels: encode.Labels, max_len: int) -> Finder:
    """The model being trained, answering like a saved Finder (no round trip through the disk)."""
    f = Finder.__new__(Finder)
    f.labels, f.tok, f.model, f.device, f.max_len, f.version = labels, tok, model, "cuda", max_len, "training"
    return f


if __name__ == "__main__":
    raise SystemExit(main())
