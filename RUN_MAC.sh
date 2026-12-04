#!/bin/bash
set -e
cd "$(dirname "$0")"
echo "=== Smart RTM POC - data generator ==="
command -v python3 >/dev/null || { echo "Python not found. Install Python 3.12 from python.org"; exit 1; }
[ -d .venv ] || { echo "[1/4] Creating Python environment..."; python3 -m venv .venv; }
source .venv/bin/activate
echo "[2/4] Installing libraries..."; pip install -q -r requirements.txt
echo "[3/4] Generating data...";      python generator/run_all.py
echo "[4/4] Checking data...";        python validate_csv.py
echo; echo "Done. Your CSV files are in: $(pwd)/data"
