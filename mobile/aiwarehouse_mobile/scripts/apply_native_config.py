#!/usr/bin/env python3
"""Apply AI Warehouse permissions and minimum platform targets to Flutter shells."""
from __future__ import annotations

import plistlib
import re
import sys
from pathlib import Path
import xml.etree.ElementTree as ET

ANDROID = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID)


def android(root: Path) -> None:
    manifest = root / "android/app/src/main/AndroidManifest.xml"
    gradle_candidates = [
        root / "android/app/build.gradle.kts",
        root / "android/app/build.gradle",
    ]
    gradle_file = next((path for path in gradle_candidates if path.is_file()), None)
    if not manifest.is_file() or gradle_file is None:
        raise SystemExit("Android shell is incomplete. Run scripts/bootstrap_native.sh with Flutter installed.")

    tree = ET.parse(manifest)
    node = tree.getroot()
    existing = {item.get(f"{{{ANDROID}}}name") for item in node.findall("uses-permission")}
    for name in (
        "android.permission.INTERNET",
        "android.permission.CAMERA",
        "android.permission.RECORD_AUDIO",
    ):
        if name not in existing:
            ET.SubElement(node, "uses-permission", {f"{{{ANDROID}}}name": name})
    application = node.find("application")
    if application is not None:
        application.set(f"{{{ANDROID}}}label", "AI Warehouse")
        # Release builds must use TLS. Only debug builds allow local HTTP for emulator development.
        application.set(f"{{{ANDROID}}}usesCleartextTraffic", "false")
    tree.write(manifest, encoding="utf-8", xml_declaration=True)

    # cross_file/image_picker support starts at Android API 24. Flutter 3.50
    # uses API 24 by default, but pin it in this app instead of relying on a tool default.
    gradle_text = gradle_file.read_text(encoding="utf-8")
    gradle_text, changed = re.subn(
        r"minSdk\s*=\s*flutter\.minSdkVersion",
        "minSdk = 24",
        gradle_text,
    )
    if changed == 0:
        gradle_text, changed = re.subn(
            r"minSdkVersion\s+flutter\.minSdkVersion",
            "minSdkVersion 24",
            gradle_text,
        )
    if changed == 0 and not re.search(r"minSdk(?:Version)?\s*(?:=\s*)?24", gradle_text):
        raise SystemExit(f"Could not safely set Android minSdk 24 in {gradle_file}")
    gradle_file.write_text(gradle_text, encoding="utf-8")

    debug = root / "android/app/src/debug/AndroidManifest.xml"
    debug.parent.mkdir(parents=True, exist_ok=True)
    debug.write_text(
        '<manifest xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '  <application android:usesCleartextTraffic="true" />\n'
        '</manifest>\n',
        encoding="utf-8",
    )


def ios(root: Path) -> None:
    plist = root / "ios/Runner/Info.plist"
    if not plist.is_file():
        raise SystemExit("iOS shell is incomplete. Run scripts/bootstrap_native.sh with Flutter installed.")

    with plist.open("rb") as handle:
        data = plistlib.load(handle)
    data.update({
        "NSCameraUsageDescription": "AI Warehouse uses the camera to scan product barcodes and search products by photo.",
        "NSMicrophoneUsageDescription": "AI Warehouse uses the microphone for Dev-only voice commands.",
        "NSPhotoLibraryUsageDescription": "AI Warehouse lets you select product photos for visual search and catalog uploads.",
        "NSPhotoLibraryAddUsageDescription": "AI Warehouse can save and share product and report files when requested.",
        "CFBundleAllowMixedLocalizations": True,
        "CFBundleDisplayName": "AI Warehouse",
        # Local network hosts may be used in development. Public/release APIs should use HTTPS.
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    })
    with plist.open("wb") as handle:
        plistlib.dump(data, handle, sort_keys=False)

    # share_plus 13.x / cross_file 0.4.0 require iOS 13+.
    podfile = root / "ios/Podfile"
    if podfile.is_file():
        pod_text = podfile.read_text(encoding="utf-8")
        platform_pattern = r"^\s*platform :ios,\s*['\"][^'\"]+['\"]"
        if re.search(platform_pattern, pod_text, flags=re.MULTILINE):
            pod_text = re.sub(platform_pattern, "platform :ios, '13.0'", pod_text, count=1, flags=re.MULTILINE)
        else:
            pod_text = "platform :ios, '13.0'\n" + pod_text
        podfile.write_text(pod_text, encoding="utf-8")

    project = root / "ios/Runner.xcodeproj/project.pbxproj"
    if project.is_file():
        project_text = project.read_text(encoding="utf-8")
        project_text = re.sub(
            r"IPHONEOS_DEPLOYMENT_TARGET = [0-9.]+;",
            "IPHONEOS_DEPLOYMENT_TARGET = 13.0;",
            project_text,
        )
        project.write_text(project_text, encoding="utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: apply_native_config.py <flutter-project-root>")
    root = Path(sys.argv[1]).resolve()
    if not (root / "pubspec.yaml").is_file():
        raise SystemExit(f"Not a Flutter project: {root}")
    android(root)
    ios(root)
    print("Android API 24+, iOS 13+, permissions and AI Warehouse app metadata configured.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
