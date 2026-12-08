#!/usr/bin/env bash
# Production image entrypoint; database creation shares the supported backend path.
set -euo pipefail
cd /app
export PYTHONPATH=/app PYTHONUNBUFFERED=1
mkdir -p data/projects data/uploads data/temp data/output logs
python init_database.py
exec "$@"
