---
license: apache-2.0
language: [en, el]
library_name: transformers
base_model: Qwen/Qwen3-0.6B
pipeline_tag: text-generation
tags: [page-finder, lora, json, greek, greeklish, showcase]
---

# Page finder: Qwen3-0.6B with LoRA (`qwen-v2-lr2e-4`)

Reads a reader's question about TracEconomics (English, Greek or Greeklish) and writes the answer
as JSON in the format of `tests/pagefinder/schema.py`: the page that answers it, with its
settings, or why the site doesn't have it. A testing-showcase experiment; not used on the site.

## Model

- Base: `Qwen/Qwen3-0.6B`, revision `c1899de289a04d12100db370d81485cdf75e47ca` (Apache-2.0); LoRA
  rank 16, alpha 32, dropout 0.05, on every linear layer; merged into the base after training.
- Output held to the catalog's JSON schema (`tests/pagefinder/encode.py`, `json_schema`) by
  XGrammar 0.2.9 during decoding: no malformed answer, no page or value the catalog lacks
  (none malformed on dev or test).
- Weights (not published; on the maintainer's machine): `model/model.safetensors` SHA-256
  `bc5baaf1d34a00cfff0cdc50aa6935233e40483c1fe8c0a19d1aae99304e116b`; 1.2 GB in bf16.

## Training

- Data: the same 18,628 questions as the mmBERT finder (SHA-256
  `416147f2a99e897fc9a7a8a1322ff8bedecb5d75030919dd59da99e8b0ccbf40`); prompt = the question as a
  chat turn with thinking off, completion = the compact answer; loss on the completion only.
- TRL `SFTTrainer`, learning rate 2e-4 (chosen on dev from 1e-4, 2e-4, 4e-4), 3 epochs, batch 16,
  linear schedule with 6% warm-up, bf16 (fp16 diverges for this model under the Hugging Face
  trainer stack), seed 0; the best epoch by dev score kept (epoch 3). 34 minutes of training on an
  AMD RX 7700 XT.

## Evaluation (`tests/pagefinder/cases/`: 300 hand-written questions; Wilson 95% intervals)

| Split | Right | Interval | Notes |
|---|---:|---|---|
| dev (97, used to choose) | 90 (93%) | 86–96% | seeds 0, 1, 2: 90, 88, 90 |
| test (203, sealed, one logged run, 2026-12-02) | 182 (90%) | 85–93% | out of scope 19/19, not a question 16/19, Greeklish 19/19 |

Against the rule-based finder on test (190/203): 9 questions only this model gets right, 17 only
the rules (McNemar's exact test, p = 0.17). Against the mmBERT finder: 16 against 9 (p = 0.23).
About 0.46 s a question on the GPU with the grammar.

## Limits

- One writer wrote both the evaluation questions and the training templates; real readers'
  questions may score lower.
- Below the safety floor: on test it gave a page to 2 inputs that weren't questions, and refused
  a third with the wrong reason.
- Not for any use beyond this experiment.
