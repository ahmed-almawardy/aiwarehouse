#!/usr/bin/env bash
set -euo pipefail

if [[ $# -eq 0 ]]; then
  echo "Usage: ./scripts/new-migration.sh \"describe the model change\"" >&2
  exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")/.."
alembic revision --autogenerate -m "$*"
