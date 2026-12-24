#!/bin/bash
# The setup script of the cloud environment "PERD pipeline". Paste it there.
set -e
uv venv --python 3.12 /opt/perd
uv pip install --python /opt/perd/bin/python --index-strategy unsafe-best-match \
  --extra-index-url https://download.pytorch.org/whl/cpu \
  "perd-worker[page]==0.10.0" pytest "numpy==2.4.1" "torch==2.10.0+cpu"
