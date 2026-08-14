#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

python3 -m pip install --user --upgrade pip
python3 -m pip install --user -r requirements-data.txt
python3 -m pip install --user ruff

echo "Cloud Agent install complete."
