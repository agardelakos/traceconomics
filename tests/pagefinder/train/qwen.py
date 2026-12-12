"""Qwen3-0.6B as a page finder: it writes the answer as JSON, trained with LoRA on the generated questions.

    run.sh python /repo/tests/pagefinder/train/qwen.py --train /work/train.jsonl --out /work/runs/NAME \
        [--lr 2e-4] [--epochs 3] [--rank 16] [--seed 0]

Inside the training container only. The model sees the question as a chat turn (thinking off) and
learns to write the compact answer (``json.dumps(answer, sort_keys=True)``); only the answer's
tokens count in the loss. LoRA trains small add-on matrices beside every linear layer while the
0.75B base numbers stay frozen (a full fine-tune doesn't fit in 12 GB: part 0). bf16 throughout:
under the Hugging Face trainer stack fp16 diverges for this model (part 0).

**Constrained decoding.** At answer time the output is held to a JSON schema built from the
catalog (``schema_for``), with XGrammar: at every step, tokens that would break the schema are
masked out. The model can still pick a wrong page, but never write malformed JSON, a page the
catalog lacks, or a setting value that doesn't exist.

A checkpoint is saved after every epoch; each is scored on the **dev** split (never test) and the
best is kept: early stopping by selection. Everything is logged in MLflow.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import torch

REPO_TESTS = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_TESTS))
from pagefinder import cases as cases_mod, encode, run, schema  # noqa: E402  (after the path line above)

NAME = "qwen"
END = "<|im_end|>"
# The number formats the trained weights (bf16) may be run in: the short name for the version, the
# torch type. float32 holds every bf16 weight exactly; only the arithmetic is wider.
DTYPES = {"bfloat16": ("bf16", torch.bfloat16), "float32": ("fp32", torch.float32)}


def prompt(tok: Any, question: str) -> str:
    return tok.apply_chat_template(
        [{"role": "user", "content": question}], tokenize=False, add_generation_prompt=True, enable_thinking=False
    )


def completion(answer: schema.Answer) -> str:
    return json.dumps(answer, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + END


def schema_for(catalog: dict[str, Any]) -> dict[str, Any]:
    """The answers a finder may give, as a JSON schema (``encode.json_schema``)."""
    return encode.json_schema(encode.Labels.from_catalog(catalog))


class Finder:
    """A trained (LoRA-merged) model as a finder for ``run.py``."""

    name = NAME

    def __init__(
        self, model_dir: Path, constrained: bool = True, device: str = "cuda", dtype: str = "bfloat16"
    ) -> None:
        from transformers import AutoModelForCausalLM, AutoTokenizer

        meta = json.loads((model_dir / "finder.json").read_text(encoding="utf-8"))
        # The device and the number format are part of the version: bf16 arithmetic differs between
        # a GPU and a CPU (and between CPUs), so their answers are compared, never mixed up.
        self.version = (
            meta["version"]
            + ("" if constrained else "-free")
            + ("" if device == "cuda" else f"-{device}")
            + ("" if dtype == "bfloat16" else f"-{DTYPES[dtype][0]}")
        )
        self.device = device
        catalog = json.loads((model_dir / "catalog.json").read_text(encoding="utf-8"))
        self.tok = AutoTokenizer.from_pretrained(model_dir / "model")
        self.model = AutoModelForCausalLM.from_pretrained(model_dir / "model", dtype=DTYPES[dtype][1]).to(device).eval()
        self._setup(catalog, constrained)

    def _setup(self, catalog: dict[str, Any], constrained: bool) -> None:
        self.compiled = None
        if constrained:
            import xgrammar as xgr

            info = xgr.TokenizerInfo.from_huggingface(self.tok, vocab_size=self.model.config.vocab_size)
            self.compiled = xgr.GrammarCompiler(info).compile_json_schema(json.dumps(schema_for(catalog)))

    @torch.no_grad()
    def find(self, question: str) -> schema.Answer:
        kwargs: dict[str, Any] = {}
        if self.compiled is not None:
            import xgrammar as xgr

            kwargs["logits_processor"] = [xgr.contrib.hf.LogitsProcessor(self.compiled)]
        ids = self.tok(prompt(self.tok, question), return_tensors="pt").input_ids.to(self.device)
        out = self.model.generate(
            ids, max_new_tokens=120, do_sample=False, eos_token_id=self.tok.convert_tokens_to_ids(END), **kwargs
        )
        text = self.tok.decode(out[0, ids.shape[1] :], skip_special_tokens=True).strip()
        try:
            answer = json.loads(text)
        except json.JSONDecodeError:
            return {"status": "malformed", "raw": text}  # type: ignore[typeddict-item]  (counted wrong; schema.check names it)
        return answer if isinstance(answer, dict) else {"status": "malformed", "raw": text}  # type: ignore[typeddict-item]


def dev_result(finder: Finder, cases: list[cases_mod.Case], data_set: str, version: str) -> dict:
    return run.run(finder.find, {"name": NAME, "version": version}, cases, "dev", time.strftime("%Y-%m-%d"), data_set)


def main(argv: list[str] | None = None) -> int:
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--train", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--base", type=Path, default=Path("/work/models/qwen3-0.6b"))
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--batch", type=int, default=16)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--experiment", default="pagefinder-qwen")
    args = ap.parse_args(argv)

    import mlflow

    catalog = json.loads((REPO_TESTS / "pagefinder/catalog.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in args.train.read_text(encoding="utf-8").splitlines() if line.strip()]
    data_hash = hashlib.sha256(args.train.read_bytes()).hexdigest()
    cases, problems = cases_mod.load()
    assert not problems, problems
    tok = AutoTokenizer.from_pretrained(args.base)
    ds = Dataset.from_list([{"prompt": prompt(tok, r["q"]), "completion": completion(r["answer"])} for r in rows])
    base = AutoModelForCausalLM.from_pretrained(args.base, dtype=torch.bfloat16)
    ckpts = args.out / "checkpoints"
    config = SFTConfig(
        output_dir=str(ckpts),
        num_train_epochs=args.epochs,
        per_device_train_batch_size=args.batch,
        learning_rate=args.lr,
        lr_scheduler_type="linear",
        # 6% of the steps warm the learning rate up (transformers 5 takes it as a step count).
        warmup_steps=int(0.06 * args.epochs * -(-len(rows) // args.batch)),
        bf16=True,
        logging_steps=50,
        save_strategy="epoch",
        report_to=[],
        seed=args.seed,
        data_seed=args.seed,
        dataloader_num_workers=0,
    )
    lora = LoraConfig(
        r=args.rank, lora_alpha=2 * args.rank, lora_dropout=0.05, target_modules="all-linear", task_type="CAUSAL_LM"
    )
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
        t0 = time.time()
        trainer = SFTTrainer(model=base, args=config, train_dataset=ds, processing_class=tok, peft_config=lora)
        trainer.train()
        mlflow.log_metric("train_seconds", time.time() - t0)
        for step, entry in enumerate(trainer.state.log_history):
            if "loss" in entry:
                mlflow.log_metric("train_loss", entry["loss"], step=step)
        best, best_dir = -1.0, None
        for i, ckpt in enumerate(sorted(ckpts.glob("checkpoint-*"), key=lambda p: int(p.name.split("-")[1]))):
            merged = _merge(args.base, ckpt)
            finder = _in_memory_finder(merged, tok, catalog)
            result = dev_result(finder, cases, catalog["data_set"], args.out.name)
            acc = sum(r["right"]["all"] for r in result["cases"]) / len(result["cases"])
            mlflow.log_metric("dev_accuracy", acc, step=i)
            print(f"epoch {i + 1}: dev {acc:.3f}", flush=True)
            if acc > best:
                best, best_dir = acc, ckpt
                shutil.rmtree(args.out / "model", ignore_errors=True)
                merged.save_pretrained(args.out / "model")
                tok.save_pretrained(args.out / "model")
                (args.out / "dev.json").write_text(run.dumps(result), encoding="utf-8", newline="\n")
            del merged, finder
            torch.cuda.empty_cache()
        shutil.rmtree(ckpts)
        (args.out / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        meta = {
            "version": args.out.name,
            "best_epoch": best_dir.name if best_dir else None,
            "dev_accuracy": best,
            "data_sha256": data_hash,
            "args": {k: str(v) for k, v in vars(args).items()},
        }
        (args.out / "finder.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
        mlflow.log_metric("best_dev_accuracy", best)
        mlflow.log_artifact(str(args.out / "dev.json"))
    print(json.dumps({"best_dev_accuracy": best, "best": best_dir.name if best_dir else None, "out": str(args.out)}))
    return 0


def _merge(base_dir: Path, ckpt: Path):
    """The base model with one checkpoint's LoRA add-ons folded in (answers then cost no extra time)."""
    from peft import PeftModel
    from transformers import AutoModelForCausalLM

    base = AutoModelForCausalLM.from_pretrained(base_dir, dtype=torch.bfloat16)
    return PeftModel.from_pretrained(base, ckpt).merge_and_unload().cuda().eval()


def _in_memory_finder(model, tok, catalog: dict[str, Any]) -> Finder:
    f = Finder.__new__(Finder)
    f.model, f.tok, f.version, f.device = model, tok, "training", "cuda"
    f._setup(catalog, constrained=True)
    return f


if __name__ == "__main__":
    raise SystemExit(main())
