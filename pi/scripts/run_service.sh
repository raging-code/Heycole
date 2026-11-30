#!/usr/bin/env bash
# Start the Pi hardware service. Run from anywhere: ./pi/scripts/run_service.sh
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d .venv ] && source .venv/bin/activate
ENV_ARGS=()
[ -f .env ] && ENV_ARGS=(--env-file .env)
exec uvicorn app.main:app --host "${HARDWARE_SERVICE_HOST:-0.0.0.0}" --port "${HARDWARE_SERVICE_PORT:-8420}" "${ENV_ARGS[@]}"
