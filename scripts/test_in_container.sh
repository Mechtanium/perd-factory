#!/usr/bin/env bash
# Install and test a reworked repository as PERD's build does, in python:3.12-slim.
set -euo pipefail
folder="$(cd "$1" && pwd)"
docker run --rm --cpus 2 --memory 8g --volume "$folder:/source:ro" python:3.12-slim bash -euc '
  cp -r /source /app && cd /app && rm -rf .git
  if [ -f setup.sh ]; then bash setup.sh; fi
  pip install -q --no-cache-dir --root-user-action=ignore -r requirements.txt
  pip install -q --no-cache-dir --root-user-action=ignore "perd-worker[page]==0.9.0" pytest
  python -c "from perdlit._script import check_page; print(check_page(\"page\", \"workflow\"))"
  python -m pytest -q tests
'
