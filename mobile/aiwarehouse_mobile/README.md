# AI Warehouse Mobile (Flutter)

A native Flutter client for the existing AI Warehouse FastAPI service. The same Flutter codebase targets Android and iOS.

## Included capabilities

- Cookie-session login, secure session persistence, session restore, and logout.
- Role-aware workspace: Admin/Dev/Moderator can create and edit product metadata; only Admin/Dev can allocate stock, manage merchants or delete products; Moderator can view dashboard metrics read-only; Normal can browse products only without metrics; Dev-only voice assistant.
- Product catalog search by name, brand and SKU; stock filters; product detail; original/generated images; barcode download.
- Barcode camera scanning and exact barcode lookup.
- Product photo search through the existing backend's configured 88% match threshold. A match is displayed only when the backend returns the catalog product and its original image.
- Product create/edit forms with required price and color. Initial stock and every merchant-specific stock receipt require Admin/Dev and a selected receiving merchant; Moderators can create products with zero initial stock and edit product metadata.
- Chat conversations, text/image/barcode chat, Admin/Dev edit-and-resend actions, report downloads (PDF/Excel/chart).
- Live account-specific notifications through the existing authenticated WebSocket endpoint, unread counts, read actions and optional alert sound.
- Arabic RTL and English LTR, with the user's language preference persisted locally.
- Three coordinated professional themes (Academy, Atelier, Meridian), with the preference persisted locally and the same design palettes as the web dashboard.
- Dev-only voice recording, server-side transcription, read-only voice commands, and native text-to-speech. The server selects the permitted ASR/model provider; no provider API key is shipped in the app.

## Requirements

- Flutter 3.50.0 (stable) or later and its matching Dart SDK.
- Android Studio / Android SDK for Android builds.
- Xcode (macOS) for iOS builds and signing.
- A running AI Warehouse backend reachable through its Nginx origin.
- HTTPS for staging and production. Do not ship a release build pointed at a self-signed or untrusted certificate.

The `android/` and `ios/` native shells are generated on the developer workstation by the bootstrap script below. The script checks for the actual Android manifest and iOS Info.plist (not just folder existence), so it also repairs empty placeholder directories. Flutter 3.50.0 is used by CI. The script configures Android API 24+ and iOS 13+ to satisfy the current image-picker/file-sharing plugins.

## First-time setup

From this directory (`mobile/aiwarehouse_mobile`):

```bash
./scripts/bootstrap_native.sh
flutter pub get
dart format lib test
flutter analyze
flutter test
```

The bootstrap script creates Android/iOS platform folders and Flutter project metadata when absent, then applies the required camera, microphone, internet, photo-library and app-name settings. It is safe to rerun; complete existing platform folders are preserved and their AI Warehouse permissions are re-applied.

## Configure the API URL

Pass the Nginx origin at build/run time. Do not use Docker service names such as `backend` because the mobile device cannot resolve Compose-internal DNS names.

### Android emulator

```bash
flutter run --dart-define=AIWAREHOUSE_BASE_URL=http://10.0.2.2:8080
```

The Android debug manifest permits cleartext only in debug builds for this local loopback development workflow. The main/release manifest keeps cleartext disabled.

### iOS Simulator

Prefer a locally trusted HTTPS development hostname/certificate. iOS App Transport Security can block plain HTTP, depending on the host and OS policy. Do not disable ATS globally to work around this.

```bash
flutter run --dart-define=AIWAREHOUSE_BASE_URL=https://aiwarehouse.local
```

Make sure the simulator trusts the certificate and the hostname resolves to the development machine.

### Physical Android/iOS device

Use a LAN-reachable HTTPS hostname or your staging URL:

```bash
flutter run --dart-define=AIWAREHOUSE_BASE_URL=https://staging.example.com
```

The device must be able to reach the Nginx host. A certificate must chain to a trusted CA and match the hostname.

## Build

Android APK for QA:

```bash
flutter build apk --release --dart-define=AIWAREHOUSE_BASE_URL=https://staging.example.com
```

Android Play Store bundle:

```bash
flutter build appbundle --release --dart-define=AIWAREHOUSE_BASE_URL=https://api.example.com
```

For iOS (macOS + Xcode signing required; iOS 13+):

```bash
flutter build ipa --release --dart-define=AIWAREHOUSE_BASE_URL=https://api.example.com
```

Signing identities, keystores, provisioning profiles and store credentials must be configured outside this repository and injected by the release operator/CI. Never commit signing secrets.

## Roles and security

The app uses the backend's `aiw_session` cookie and stores only that session cookie in the platform secure-storage facility. It does not store the password or a JWT in SharedPreferences. The server remains authoritative for permissions; hiding a button in Flutter is not treated as authorization.

| Role | Catalog | Create/edit | Delete | Metrics dashboard | Dev voice |
|---|---|---:|---:|---:|---:|
| Admin | Read | Yes | Yes | Yes | No |
| Dev | Read | Yes | Yes | Yes | Yes |
| Moderator | Read | No | No | Read-only | No |
| Normal | Read | No | No | No | No |

Dev voice calls the existing `/api/v1/dev-assistant/*` routes. These routes are Dev-only and limited to product lookup and activity reports. They must not be broadened to mutation tools. Provider credentials stay in backend environment variables.

## Notifications

The app loads the authenticated user's notification inbox and connects to the existing WebSocket while the app is active. The current backend exposes a WebSocket, not a Firebase/APNs push-token workflow; therefore this app does **not** promise OS push notifications while terminated or suspended. Add Firebase Cloud Messaging/APNs only as a separate backend/mobile feature with credentials and token lifecycle management.

## API contract

See [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md) for exact routes and role assumptions. All API traffic uses the backend's existing `/api/v1` endpoints.

## Troubleshooting

- **Login returns 401:** confirm credentials and that the Nginx route forwards `/api/v1/auth/*` to FastAPI.
- **401 after app restart:** check cookie lifetime, secure-cookie settings and device date/time. The session cookie is stored securely; expired server sessions must log in again.
- **Connection refused on Android emulator:** use `10.0.2.2` rather than `localhost` for the host machine.
- **Connection refused on a physical device:** use a reachable LAN IP or staging hostname, not `10.0.2.2`.
- **TLS/certificate error:** install a valid trusted certificate and use the matching hostname; do not disable certificate validation in production.
- **Barcode scanner has a black screen:** grant camera permission in OS settings and verify the app was installed with generated native permission declarations.
- **Dev voice unavailable:** verify the account role is `dev`, grant microphone permission, and configure the allowed ASR/chat provider in the backend environment. The app intentionally cannot override the backend provider policy.
- **Report or image share fails:** confirm the API returns the expected download URL and that the session can access that resource.

## Test and release checklist

See [`docs/RELEASE_CHECKLIST.md`](docs/RELEASE_CHECKLIST.md). Run `flutter analyze` and `flutter test` on the actual Flutter SDK before accepting a release build.


## Account-wide authentication (7 days)

The mobile app signs in through `POST /api/v1/auth/login`. The API returns the same active account JWT cookie already issued to any other device for that account; it does not mint a second token while the seven-day session is active. The app persists the `aiw_session` cookie using `flutter_secure_storage` (Android Keystore / iOS Keychain). Logging out from any platform revokes the account session globally, so all devices must sign in again. The session is not silently refreshed: after seven days a new login creates the next account-wide token.
