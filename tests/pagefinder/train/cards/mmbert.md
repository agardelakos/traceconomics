---
license: mit
language: [en, el]
library_name: transformers
base_model: jhu-clsp/mmBERT-small
pipeline_tag: text-classification
tags: [page-finder, multilingual, greek, greeklish, showcase]
---

# Page finder: mmBERT-small with output heads (`mmbert-v2-lr5e-5`)

Reads a reader's question about TracEconomics (English, Greek or Greeklish) and gives the page that
answers it, with that page's settings, or says the site doesn't have it, in the answer format of
`tests/pagefinder/schema.py`. A testing-showcase experiment; not used on the site.

## Model

- Base: `jhu-clsp/mmBERT-small`, revision `abc32620dd4f6ab06f5fbe905dc25f310618e09f` (MIT), all 140M
  parameters fine-tuned.
- Heads (linear, on the mean of the token vectors): the route (99 classes: status, page, reason),
  the 17 Explore groups (yes/no each), 9 Explore settings, the calculator's start (17). Built from
  the catalog by `tests/pagefinder/encode.py`; a decoded answer is always well formed.
- Weights (not published; on the maintainer's machine): `encoder/model.safetensors` SHA-256
  `538771b595e802034c7759a2444c39179a8948b8f38e1a0694f77f5fb037866b`, `heads.pt`
  `f15d6197b73e0df8e89240b4a34ef69210ef94ae130baafeff484442f515243f`; 570 MB in fp32.

## Training

- Data: `tests/pagefinder/generate.py --n 32000 --seed 1 --extra tests/pagefinder/train/paraphrases.jsonl`,
  18,628 questions (SHA-256 `416147f2a99e897fc9a7a8a1322ff8bedecb5d75030919dd59da99e8b0ccbf40`):
  sentence templates filled with the site's own words, and 1,435 rewrites by a local language
  model. None equal to or near an evaluation question (the leakage test).
- AdamW, learning rate 5e-5 (chosen on dev from 3e-5, 5e-5, 1e-4), batch 32, linear schedule with
  6% warm-up, bf16 autocast, seed 0; early stopping on dev (best epoch 4 of 8). About 70 s an epoch
  on an AMD RX 7700 XT (ROCm 7.2.1, PyTorch 2.9.1).

## Evaluation (`tests/pagefinder/cases/`: 300 hand-written questions; Wilson 95% intervals)

| Split | Right | Interval | Notes |
|---|---:|---|---|
| dev (97, used to choose) | 84 (87%) | 78–92% | seeds 0, 1, 2: 84, 83, 81 |
| test (203, sealed, one logged run, 2026-12-02) | 175 (86%) | 81–90% | out of scope 17/19, not a question 14/19 |

Against the rule-based finder on test (190/203): 10 questions only this model gets right, 25 only
the rules (McNemar's exact test, p = 0.017). About 10 ms a question on the GPU, 11 ms on 8 CPU threads.

## Limits

- One writer wrote both the evaluation questions and the training templates; real readers'
  questions may score lower.
- Below the safety floor: on test it gave a page to a question the site can't answer (a forecast)
  and to 4 that weren't questions; a regional question got its page as found instead of closest.
- Not for any use beyond this experiment.
