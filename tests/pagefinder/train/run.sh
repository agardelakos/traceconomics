#!/usr/bin/env bash
# Run a command in AMD's PyTorch image for the page finder's training (showcase; see README.md).
#
#   PAGEFINDER_WORK=/path/to/work tests/pagefinder/train/run.sh python /repo/tests/pagefinder/train/mmbert.py ...
#
# The repository is mounted read-only at /repo, the work folder (venv, base models, runs) at /work.
# No network unless NET=1 (only for installing the lock file). GPU devices and groups come from
# $PAGEFINDER_WORK/env.sh when it exists (GPU_DEVICES, GPU_GROUPS arrays), else every ROCm device.
set -euo pipefail
: "${PAGEFINDER_WORK:?set PAGEFINDER_WORK to the folder for the venv, base models and runs}"
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
# The image AMD names for PyTorch 2.9.1 on ROCm 7.2.1 (Radeon, Ubuntu 24.04, Python 3.12).
IMAGE="rocm/pytorch:rocm7.2.1_ubuntu24.04_py3.12_pytorch_release_2.9.1"
GPU_DEVICES=(--device=/dev/kfd --device=/dev/dri)
GPU_GROUPS=(--group-add video)
# shellcheck source=/dev/null
[ -f "$PAGEFINDER_WORK/env.sh" ] && . "$PAGEFINDER_WORK/env.sh"
NETOPT=(--network none)
[ "${NET:-0}" = "1" ] && NETOPT=()
exec docker run --rm "${GPU_DEVICES[@]}" "${GPU_GROUPS[@]}" \
  --user "$(id -u):$(id -g)" --ipc=host "${NETOPT[@]}" \
  -e HIP_VISIBLE_DEVICES=0 -e HOME=/work/home -e HF_HOME=/work/hf-cache -e HF_HUB_OFFLINE=1 \
  -e PYTHONUNBUFFERED=1 -e MLFLOW_TRACKING_URI=sqlite:////work/mlflow.db \
  -e VIRTUAL_ENV=/work/venv -e PATH=/work/venv/bin:/opt/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
  -v "$REPO":/repo:ro -v "$PAGEFINDER_WORK":/work -w /work \
  "$IMAGE" "$@"
