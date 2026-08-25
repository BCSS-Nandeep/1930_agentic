#!/usr/bin/env bash
set -euo pipefail
cd /home/ashishratna/apps/1930_agentic
export PATH="/home/ashishratna/apps/bin:$PATH"
export CUDA_VISIBLE_DEVICES=1
export OMP_NUM_THREADS=2
export MKL_NUM_THREADS=2
export OPENBLAS_NUM_THREADS=2
export NUMEXPR_NUM_THREADS=2
export TOKENIZERS_PARALLELISM=false
export LD_LIBRARY_PATH="/home/ashishratna/apps/espeak-ng/root/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export ESPEAK_DATA_PATH="/home/ashishratna/apps/espeak-ng/root/usr/lib/x86_64-linux-gnu/espeak-ng-data"
cd voice-agent
exec /usr/bin/taskset -c 76-79 /usr/bin/nice -n 10 \
  ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --app-dir . --workers 1
