#!/usr/bin/env bash
set -euo pipefail

: "${CLOUDFLARE_ACCOUNT_ID:?Set CLOUDFLARE_ACCOUNT_ID first}"
: "${CLOUDFLARE_API_TOKEN:?Set CLOUDFLARE_API_TOKEN first}"
VISION_MODEL="${VISION_MODEL:-@cf/meta/llama-3.2-11b-vision-instruct}"
URL="https://api.cloudflare.com/client/v4/accounts/${CLOUDFLARE_ACCOUNT_ID}/ai/run/${VISION_MODEL}"

echo "Submitting the one-time Meta model license acceptance request for ${VISION_MODEL}..."
curl --fail-with-body --silent --show-error \
  -X POST "$URL" \
  -H "Authorization: Bearer ${CLOUDFLARE_API_TOKEN}" \
  -H "Content-Type: application/json" \
  --data '{"prompt":"agree"}'
echo
echo "If Cloudflare returned success:true, the model license acceptance is complete for this account."
