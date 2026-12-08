#!/usr/bin/env bash
# Copy the Docker volumes of the project's former Compose name into the current one (docker-compose.yml: `name:`).
#
# Compose prefixes volumes with the project name, so after the rename a server that already holds data in
# <old>_postgres_data, <old>_qdrant_data, ... would start the new <new>_* volumes empty. This copies each old volume
# into the new name. The old volumes are kept untouched until you delete them yourself.
#
#   docker compose -f docker-compose.yml -f docker-compose.dev.yml down     # stop first (never with -v)
#   ./scripts/migrate-docker-volumes.sh                                      # copy what is missing
#   ./scripts/migrate-docker-volumes.sh --force                              # also replace new volumes that already
#                                                                            # have data (e.g. an empty database that
#                                                                            # was created by starting after the rename)
set -euo pipefail

FROM="catalogai"   # the project name before the rename
TO="aiwarehouse"
FORCE=0
VOLUMES=(postgres_data qdrant_data model_cache letsencrypt_data certbot_webroot)
IMAGE="${HELPER_IMAGE:-alpine:3.20}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --from) FROM="${2:?}"; shift 2 ;;
    --to) TO="${2:?}"; shift 2 ;;
    --force) FORCE=1; shift ;;
    -h|--help) sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $1 (see --help)" >&2; exit 1 ;;
  esac
done

command -v docker >/dev/null 2>&1 || { echo "Error: docker is not installed." >&2; exit 1; }
for project in "$FROM" "$TO"; do
  if [[ -n "$(docker ps -q --filter "label=com.docker.compose.project=$project")" ]]; then
    echo "Error: containers of the '$project' project are running. Stop them first (docker compose ... down, without -v)." >&2
    exit 1
  fi
done

exists() { docker volume inspect "$1" >/dev/null 2>&1; }
has_data() { [[ -n "$(docker run --rm -v "$1":/v:ro "$IMAGE" sh -c 'ls -A /v | head -n 1')" ]]; }

copied=0
found=()
for suffix in "${VOLUMES[@]}"; do
  old="${FROM}_${suffix}" new="${TO}_${suffix}"
  if ! exists "$old"; then
    echo "- $old: not found, nothing to copy."
    continue
  fi
  found+=("$old")
  if exists "$new" && has_data "$new"; then
    if [[ $FORCE -eq 0 ]]; then
      echo "- $new already has data: skipped (rerun with --force to replace it with $old)."
      continue
    fi
    echo "- $new: emptying it to replace it with $old (--force)."
    docker run --rm -v "$new":/to "$IMAGE" sh -c 'find /to -mindepth 1 -delete'
  fi
  # Labels let Compose adopt the volume as its own (otherwise it warns that the volume was not created by Compose).
  exists "$new" || docker volume create --label "com.docker.compose.project=$TO" \
    --label "com.docker.compose.volume=$suffix" "$new" >/dev/null
  echo "- copying $old -> $new"
  docker run --rm -v "$old":/from:ro -v "$new":/to "$IMAGE" sh -c 'cp -a /from/. /to/'
  copied=$((copied + 1))
done

echo
echo "$copied volume(s) copied. Start the stack again, check your data, then remove the old volumes yourself:"
[[ ${#found[@]} -eq 0 ]] || echo "  docker volume rm ${found[*]}"
