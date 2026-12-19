#!/usr/bin/env bash
# The development backend without Nuxt: PostgreSQL, Qdrant, Redis, the API and the background-job worker, exactly as
# ./scripts/dev.sh starts them (same options: --rebuild-api, --logs, --stop, --help). Run the frontend yourself.
set -Eeuo pipefail
DEV_NO_FRONTEND=1 exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/dev.sh" "$@"
