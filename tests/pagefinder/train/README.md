# Page finder: training (showcase)

Two trained finders, judged by the same evaluation set and scorer as the rule-based one
(`tests/pagefinder/`): **mmBERT-small** (an encoder with one output head per part of the answer,
`mmbert.py`) and **Qwen3-0.6B** with LoRA (writes the answer as JSON, held to the catalog's schema
by XGrammar, `qwen.py`). Nothing here runs in CI or on a pull request.

| File | What it is |
|---|---|
| `run.sh` | Runs a command in AMD's PyTorch image (ROCm), the repository read-only at `/repo`, a work folder at `/work`, no network |
| `requirements.in`, `lock.sh`, `requirements.txt` | The training packages, locked with hashes on top of the image's own torch |
| `paraphrase.py`, `paraphrases.jsonl` | A second writer: a local model rewrote a sample of the generated questions (committed, so the training set rebuilds without it) |
| `mmbert.py`, `qwen.py` | Training, dev-only model selection, MLflow logging; each also a finder for `run.py` |

The training questions come from `tests/pagefinder/generate.py` (sentence templates filled with the
site's own words, plus the paraphrases), never from the evaluation set; its leakage test drops any
that comes near an evaluation question.

```sh
export PAGEFINDER_WORK=/path/to/work            # venv, base models, runs, MLflow's store
tests/pagefinder/train/lock.sh                  # once, network on: requirements.txt
python -I tests/pagefinder/generate.py --out "$PAGEFINDER_WORK/train.jsonl" --extra tests/pagefinder/train/paraphrases.jsonl
tests/pagefinder/train/run.sh python /repo/tests/pagefinder/train/mmbert.py --train /work/train.jsonl --out /work/runs/mmbert-a
tests/pagefinder/train/run.sh python /repo/tests/pagefinder/run.py --finder mmbert --model /work/runs/mmbert-a --split dev --out /work/results
```

The work folder holds `venv/` (from `requirements.txt`, seeing the image's packages through a
`.pth` line), `models/` (the base models at pinned revisions) and, optionally, `env.sh` naming this
machine's GPU devices for `run.sh`.
