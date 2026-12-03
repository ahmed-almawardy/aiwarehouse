#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR/backend"

python -m pytest -q \
  tests/test_admin_panel_policy.py \
  tests/test_permissions.py \
  tests/test_internal_chat_contract.py \
  tests/test_image_match_threshold.py \
  tests/test_auth_schema_validation.py \
  tests/test_policy_edge_cases.py \
  tests/test_csrf_origin_guard.py \
  --cov=app.core.csrf \
  --cov=app.core.admin_access \
  --cov=app.core.permissions \
  --cov=app.schemas.auth \
  --cov=app.services.internal_chat_policy \
  --cov=app.services.image_match_scoring \
  --cov-branch \
  --cov-report=term \
  --cov-report=xml:coverage-critical.xml \
  --cov-report=json:coverage-critical.json \
  --cov-fail-under=95
