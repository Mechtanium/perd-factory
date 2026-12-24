#!/usr/bin/env bash
# Install a reworked repository as PERD's build does, in python:3.12-slim, and test it as PERD runs it.
set -euo pipefail
folder="$(cd "$1" && pwd)"
name="rework-$$"
trap 'docker rm -f "$name" >/dev/null 2>&1 || true; docker rmi -f "$name" >/dev/null 2>&1 || true' EXIT

docker run --name "$name" --cpus 2 --memory 8g --volume "$folder:/source:ro" python:3.12-slim bash -euc '
  cp -r /source /app && cd /app && rm -rf .git
  if [ -f setup.sh ]; then bash setup.sh; fi
  pip install -q --no-cache-dir --root-user-action=ignore -r requirements.txt
  pip install -q --no-cache-dir --root-user-action=ignore "perd-worker[page]==0.10.0" pytest
'
docker commit "$name" "$name" >/dev/null

# A workflow has no internet access. Its files are read-only and /tmp is in memory. Only the operations of a workflow
# that declares a disk in perd.toml may write to theirs, and its page may not.
read_only=(--read-only --tmpfs "/tmp:exec,size=4g")
writable=("${read_only[@]}")
if grep -qE '^[[:space:]]*disk[[:space:]]*=' "$folder/perd.toml"; then writable=(); fi
offline() {
  docker run --rm --cpus 2 --memory 8g --network none --workdir /app --env HOME=/tmp --env PYTHONDONTWRITEBYTECODE=1 "$@"
}
offline "${read_only[@]}" "$name" python -c 'from perdlit._script import check_page; print(check_page("page", "workflow"))'
offline "${writable[@]}" "$name" python -m pytest -q -p no:cacheprovider tests
