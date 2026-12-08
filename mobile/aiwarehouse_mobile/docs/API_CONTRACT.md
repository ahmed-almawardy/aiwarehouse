# AI Warehouse Mobile API Contract

This client targets the existing FastAPI API in the parent project. It does not add or weaken backend permissions.

| Mobile feature | Backend endpoint | Client access |
|---|---|---|
| Login / restore session / logout | `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `POST /api/v1/auth/logout` | All roles |
| Chat conversations | `/api/v1/chat/conversations` | Authenticated users; backend enforces tool RBAC |
| Text chat / image chat / barcode chat | `POST /api/v1/chat/conversations/{id}/messages` | Authenticated users; Admin/Dev/Moderator may create/edit metadata through ordinary tools, but stock mutation is Admin/Dev-only |
| Product catalogue | `GET /api/v1/admin/products` | All roles; Normal response does not expose aggregate total |
| Barcode lookup | `GET /api/v1/products/by-barcode/{barcode}` | All roles |
| Barcode scan from photo | `POST /api/v1/products/scan-barcode` | All roles |
| Visual search | `POST /api/v1/products/search-by-image` | All roles; backend filters every result at configured 88% score threshold |
| Dashboard metrics | `GET /api/v1/admin/dashboard` | Read-only view for Admin/Dev/Moderator; Normal is denied in the mobile UI (backend route currently allows Moderator, not Normal) |
| Product create / update / image upload | `POST /api/v1/products`, `PATCH /api/v1/products/{id}`, `POST /api/v1/products/{id}/images` | Admin/Dev/Moderator for metadata; positive initial stock and merchant stock allocation are Admin/Dev-only, enforced by API |
| Product delete | `DELETE /api/v1/products/{id}` | Admin/Dev only, enforced by API |
| Product notifications | `/api/v1/admin/notifications` and `/api/v1/admin/notifications/ws` | Authenticated recipient only |
| Activity report downloads | `/api/v1/admin/reports/{id}/download/{pdf\|xlsx\|png}` | Admin/Dev, owner-scoped and enforced by API |
| Dev voice transcription | `POST /api/v1/dev-assistant/transcribe` | Dev only; provider/environment policy enforced by API |
| Dev voice intent execution | `POST /api/v1/dev-assistant/command` | Dev only; read-only allowlist enforced by API |

## Session handling

The FastAPI backend currently authenticates with the `aiw_session` cookie. The Flutter native client captures that cookie after login and stores it in `flutter_secure_storage`, then attaches it to HTTP and WebSocket requests. The JWT itself is not copied into application preferences or logs.

## Important deployment detail

Use the Nginx origin (not the internal Docker service name) as `AIWAREHOUSE_BASE_URL`. Production builds must use HTTPS. Android emulator local development defaults to `http://10.0.2.2:8080`; iOS Simulator can use `http://127.0.0.1:8080` when the local stack permits it. Physical devices require a reachable LAN host or an HTTPS staging hostname.

## Mobile-only behavior notes

- The Flutter navigation exposes the dashboard to Admin, Dev and Moderator; Normal cannot see metrics or open the dashboard. Admin/Dev/Moderator can create/edit product metadata. Only Admin/Dev can receive/adjust stock, manage merchants, or delete products. Normal users can browse products only. The backend dashboard route currently allows Admin/Dev/Moderator and rejects Normal.
- Mobile notifications are foreground WebSocket/inbox notifications. Background/terminated push notifications require a separate FCM/APNs integration; this client does not pretend that a WebSocket is an OS push service.
- Dev voice is sent to the existing Dev-only transcription and read-only command routes. The mobile app contains no provider API key and no product mutation path for the voice assistant.
