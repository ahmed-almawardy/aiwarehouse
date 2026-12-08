# Mobile Release Checklist

## Toolchain

- Flutter 3.50.0 stable / Dart 3.14 or newer.
- Android: Java 17+, Android Gradle Plugin 9.3.1 and Gradle 9.5+ from the Flutter 3.50 template.
- Android min SDK 24; iOS deployment target 13.0.

## Before staging

- [ ] Generate Android/iOS platform directories with `scripts/bootstrap_native.sh`.
- [ ] Confirm `AIWAREHOUSE_BASE_URL` points to the Nginx origin.
- [ ] Run `flutter pub get`, `dart format lib test`, `flutter analyze`, `flutter test` on the selected Flutter SDK.
- [ ] Verify HTTPS certificate trust on both Android and iOS.
- [ ] Confirm Admin, Dev, Moderator and Normal test accounts.

## Device acceptance

- [ ] Login, app restart session restoration, logout and expired session behavior.
- [ ] Arabic defaults to RTL; English stays LTR after app restart.
- [ ] Academy, Atelier and Meridian themes survive app restart and match the web palette.
- [ ] Product list search, stock filters, details, original/generated image download and barcode download.
- [ ] Live barcode scanner and exact barcode lookup.
- [ ] Image search: above 88% returns original photo; below threshold returns no match.
- [ ] Chat image upload reaches existing agent and pending creation asks the user for price and quantity.
- [ ] Text chat can generate product activity reports and share PDF, Excel and chart files.
- [ ] Admin/Dev product create, edit, stock update and delete.
- [ ] Moderator/Normal cannot see or invoke product write controls; verify the API still rejects their direct write requests.
- [ ] Notifications load, WebSocket updates, mark read, read all and sound preference.
- [ ] Dev voice capture -> transcription -> read-only command -> TTS in Arabic and English.
- [ ] Attempt Dev voice mutation commands; API must reject them.
- [ ] Background/resume: microphone and barcode camera release correctly.

## Production

- [ ] Build release APK/AAB and iOS archive using production HTTPS URL.
- [ ] Store signing keys in CI secrets; never commit them.
- [ ] Test report and image downloads on real devices.
- [ ] Review mobile privacy disclosures for camera, microphone, and photo library permissions.
- [ ] Verify the selected ASR/chat provider configuration on the server; provider secrets remain server-side.

## Flutter CI

The repository includes `.github/workflows/flutter-mobile.yml`. CI bootstraps native platform folders using Flutter 3.50.0, resolves dependencies, formats sources, runs analysis and tests, builds an Android debug APK and performs an unsigned iOS release build. Release signing and publishing require Android keystore / iOS signing credentials in GitHub Environments.
