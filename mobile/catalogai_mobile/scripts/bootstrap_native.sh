#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v flutter >/dev/null 2>&1 || { echo "Flutter SDK is required. Install Flutter 3.50.0 (stable) or newer and retry." >&2; exit 1; }

if [[ ! -f "$ROOT/android/app/src/main/AndroidManifest.xml" || ! -f "$ROOT/ios/Runner/Info.plist" ]]; then
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  flutter create --platforms=android,ios --org com.catalogai --project-name catalogai_mobile "$TMP/catalogai_mobile"
  mkdir -p "$ROOT/android" "$ROOT/ios"
  [[ -f "$ROOT/android/app/src/main/AndroidManifest.xml" ]] || cp -R "$TMP/catalogai_mobile/android/." "$ROOT/android/"
  [[ -f "$ROOT/ios/Runner/Info.plist" ]] || cp -R "$TMP/catalogai_mobile/ios/." "$ROOT/ios/"
  [[ -f "$ROOT/.metadata" ]] || cp "$TMP/catalogai_mobile/.metadata" "$ROOT/.metadata"
fi

python3 "$ROOT/scripts/apply_native_config.py" "$ROOT"
echo "Android and iOS platform scaffolding is ready."
echo "Next: cd '$ROOT' && flutter pub get && dart format lib test && flutter analyze && flutter test"
