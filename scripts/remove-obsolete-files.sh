#!/usr/bin/env bash
# Remove files that newer versions renamed or deleted. Needed when an update is unzipped OVER an existing folder:
# the old copies stay behind (e.g. a second baseline migration -> "Multiple head revisions are present").
#
#   ./scripts/remove-obsolete-files.sh          # list what would be removed
#   ./scripts/remove-obsolete-files.sh --yes    # remove it
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

OBSOLETE=(
  backend/alembic/versions/20261122_0001_catalogai_baseline.py   # renamed: 20261122_0001_aiwarehouse_baseline.py
  deploy/nginx/snippets/catalogai-proxy-routes.conf               # renamed: aiwarehouse-proxy-routes.conf
  mobile/catalogai_mobile                                         # renamed: mobile/aiwarehouse_mobile
  app/components/RestockBatchesModal.vue                          # Restock removed from Products
  app/components/MerchantStockModal.vue                           # Inventory by merchant removed from Products
  backend/app/ai/providers/gemini.py                              # unused provider (its settings were removed)
  backend/app/api/civitai_media.py                                # removed Civitai provider
  backend/app/services/civitai_source_media.py                    # removed Civitai provider
  backend/tests/test_modelscope_image_generation.py               # tests of the removed ModelScope provider
  backend/tests/test_civitai_image_generation.py                  # tests of the removed Civitai provider
  app/pages/admin/addInventory.vue                                # renamed: productInventory.vue (the old address redirects)
  # Unused code (nothing imports it):
  backend/app/db/migrations.py                                    # old start-up schema upgrades, replaced by Alembic
  backend/app/agents/product_graphOld.py                          # old copies of current modules
  backend/app/services/dev_assistantOld.py
  backend/app/services/product_commandOld.py
  backend/app/services/speech_transcriptionOld.py
  backend/app/services/sell_commands.py                           # chat "sell" command parser, never wired up
  backend/app/ai/models.py                                        # provider protocols nothing implemented against
  backend/app/ai/providers/image_prompts.py                       # prompts of a removed image provider
  app/components/MediaAttachmentPlayer.vue                        # chat player replaced (Video.js loads from a plugin)
  app/components/common/EntityAutocomplete2.vue                   # old copy of EntityAutocomplete.vue
)

found=()
for path in "${OBSOLETE[@]}"; do [[ -e "$path" ]] && found+=("$path"); done
if [[ ${#found[@]} -eq 0 ]]; then echo "Nothing obsolete found."; exit 0; fi

printf 'Obsolete: %s\n' "${found[@]}"
if [[ "${1:-}" != "--yes" ]]; then echo "Run again with --yes to remove them."; exit 0; fi
rm -rf "${found[@]}"
# Stale bytecode of removed modules would otherwise linger next to the sources.
find backend -name __pycache__ -type d -prune -exec rm -rf {} +
echo "Removed ${#found[@]} obsolete path(s)."
