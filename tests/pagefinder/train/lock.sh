#!/usr/bin/env bash
# Make requirements.txt from requirements.in, inside the training image (network on):
#
#   PAGEFINDER_WORK=/path/to/work tests/pagefinder/train/lock.sh
#
# 1. A fresh venv that also sees the image's packages (a .pth line), with the image's torch and
#    numpy pinned, so pip adds only what the image lacks and never replaces AMD's torch.
# 2. Every package pip added, pinned at the version it chose, with the SHA-256 of the exact file
#    downloaded, so `pip install --require-hashes --no-deps -r requirements.txt` repeats it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
: "${PAGEFINDER_WORK:?set PAGEFINDER_WORK}"
NET=1 "$HERE/run.sh" bash -euo pipefail -c '
  rm -rf /work/lock-venv /work/lock-wheels
  python3 -m venv /work/lock-venv
  echo /opt/venv/lib/python3.12/site-packages > /work/lock-venv/lib/python3.12/site-packages/image-packages.pth
  /opt/venv/bin/python -m pip freeze | grep -E "^(torch|numpy)==" > /work/lock-constraints.txt
  /work/lock-venv/bin/python -m pip install -q -c /work/lock-constraints.txt -r /repo/tests/pagefinder/train/requirements.in
  /work/lock-venv/bin/python -m pip freeze --path /work/lock-venv/lib/python3.12/site-packages | sort > /work/lock-added.txt
  /work/lock-venv/bin/python -m pip download -q --no-deps -d /work/lock-wheels -r /work/lock-added.txt
  {
    echo "# The page finder training packages (showcase), for AMD'\''s PyTorch image only. Made by"
    echo "# tests/pagefinder/train/lock.sh from requirements.in: every package the image lacks, with"
    echo "# the hash of the file pip chose. The image'\''s torch and numpy are used as they are:"
    grep -E "^(torch|numpy)==" /work/lock-constraints.txt | sed "s/^/#   /"
    while read -r pin; do
      name="${pin%%==*}"; version="${pin#*==}"
      norm=$(echo "$name" | tr "A-Z-." "a-z__")
      file=$(ls /work/lock-wheels | grep -i "^${norm}-${version}[-.]" | head -1)
      [ -n "$file" ] || { echo "no file for $pin" >&2; exit 1; }
      echo "$pin \\"
      echo "    --hash=sha256:$(sha256sum "/work/lock-wheels/$file" | cut -d" " -f1)"
    done < /work/lock-added.txt
  } > /work/requirements.txt
'
cp "$PAGEFINDER_WORK/requirements.txt" "$HERE/requirements.txt"
rm -rf "$PAGEFINDER_WORK/lock-venv" "$PAGEFINDER_WORK/lock-wheels" "$PAGEFINDER_WORK/lock-added.txt" "$PAGEFINDER_WORK/lock-constraints.txt" "$PAGEFINDER_WORK/requirements.txt"
echo "wrote $HERE/requirements.txt"
