from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_users_page_is_present_and_admin_shell_gates_it_to_admin_and_dev():
    page = ROOT / "app/pages/admin/users.vue"
    shell = (ROOT / "app/components/AdminShell.vue").read_text(encoding="utf-8")
    access = (ROOT / "app/utils/access.ts").read_text(encoding="utf-8")
    assert page.is_file()
    # One rule per page (utils/access.ts PAGE_ACCESS) gates both the menu entry and the page itself.
    assert "export const canManageMerchants = (role?: string | null) => ADMIN_ROLES.includes(role || '')" in access
    assert "const ADMIN_ROLES = ['admin', 'dev']" in access
    assert "{ key: 'users', path: '/admin/users', allowed: canManageMerchants }" in access
    assert "link('users', '/admin/users', t('users'), Users)" in shell
    assert "if (!canOpenPage(props.active, user.value?.role))" in shell


def test_users_endpoint_is_server_restricted_to_admin_and_dev():
    source = (ROOT / "backend/app/api/admin.py").read_text(encoding="utf-8")
    start = source.index('@router.get("/users", response_model=list[UserView])')
    end = source.index('@router.get("/users/{user_id}/review"', start)
    endpoint = source[start:end]
    assert 'Depends(require_roles("admin", "dev"))' in endpoint


def test_dashboard_websocket_returns_authorized_snapshots_and_uses_postgres_push_events():
    backend = (ROOT / "backend/app/api/admin.py").read_text(encoding="utf-8")
    listener = (ROOT / "backend/app/services/dashboard_realtime.py").read_text(encoding="utf-8")
    socket = backend[backend.index('@router.websocket("/notifications/ws")'):]
    assert 'subscribe_dashboard_events(dashboard_events)' in socket
    assert '"type": "dashboard_changed"' in socket
    assert '"type": "dashboard.snapshot", "metrics": jsonable_encoder(snapshot)' in socket
    assert '"type": "users.snapshot", "users": jsonable_encoder(users)' in socket
    assert 'await event_subscription.close()' in socket
    assert 'event_subscription = await subscribe_dashboard_events(dashboard_events)' in socket
    assert 'DashboardEventHub' in listener
    assert '_subscribers' in listener
    assert 'total_seconds() >= 5' not in socket
    assert 'connection.add_listener(DASHBOARD_EVENTS_CHANNEL' in listener
    assert 'current_user.is_active' in socket
    assert 'await websocket.close(code=4401)' in socket


def test_postgres_migration_publishes_committed_changes_for_dashboard_entities():
    migration = (ROOT / "backend/alembic/versions/20261122_0007_postgres_dashboard_events.py").read_text(encoding="utf-8")
    for table in ("users", "products", "product_props", "product_merchant_stocks", "merchants", "product_creation_requests"):
        assert f'"{table}"' in migration
    assert "pg_notify(" in migration
    assert "AFTER INSERT OR UPDATE OR DELETE" in migration
    assert "transaction_timestamp()" in migration


def test_client_uses_websocket_rpc_for_all_live_admin_crud_and_pushed_updates():
    notifications = (ROOT / "app/composables/useAdminNotifications.ts").read_text(encoding="utf-8")
    admin_api = (ROOT / "app/composables/useAdminApi.ts").read_text(encoding="utf-8")
    rpc = (ROOT / "app/utils/websocket-rpc.ts").read_text(encoding="utf-8")
    for event in ("products.changed", "merchants.changed", "users.snapshot", "dashboard.snapshot"):
        assert event in notifications
    assert "createWebSocketRpc" in notifications
    assert "new WebSocket" in rpc
    for command in (
        "products.list", "products.create", "products.update", "products.delete",
        "products.receive_stock", "products.inventory", "merchants.list",
        "merchants.create", "merchants.update", "merchants.inventory",
        "users.get_for_review", "users.update_access", "product_approval.get",
        "product_approval.confirm", "product_approval.decline",
    ):
        assert command in admin_api
    assert "request<AdminProductsResponse>" not in admin_api
    assert "request<AdminUser[]>" not in admin_api
    notifications = (ROOT / "app/composables/useAdminNotifications.ts").read_text(encoding="utf-8")
    assert "async function command<T>(type: string, payload: Record<string, unknown> = {}, timeoutMs = 120_000)" in notifications
    assert "request<T>(type, payload, timeoutMs)" in notifications


def test_live_admin_pages_subscribe_to_committed_database_change_events():
    products = (ROOT / "app/pages/admin/products.vue").read_text(encoding="utf-8")
    catalog = (ROOT / "app/components/ProductCatalogList.vue").read_text(encoding="utf-8")
    merchants_store = (ROOT / "app/stores/merchants.ts").read_text(encoding="utf-8")
    merchants = (ROOT / "app/pages/admin/merchants/index.vue").read_text(encoding="utf-8")
    dashboard = (ROOT / "app/pages/admin/dashboard.vue").read_text(encoding="utf-8")
    users = (ROOT / "app/pages/admin/users.vue").read_text(encoding="utf-8")
    # Product inventory renders the shared list and Products its variants list; both reload on committed product changes.
    # The shared merchants store (every merchant picker) reloads on merchant changes.
    assert "<ProductCatalogList " in (ROOT / "app/pages/admin/productInventory.vue").read_text(encoding="utf-8")
    assert "aiwarehouse:products-changed" in catalog
    assert "window.addEventListener('aiwarehouse:products-changed', handleProductsChanged)" in products
    assert "aiwarehouse:merchants-changed" in merchants_store
    assert "aiwarehouse:products-changed" in merchants
    assert "aiwarehouse:merchants-changed" in merchants
    assert "aiwarehouse:dashboard-snapshot" in dashboard
    assert "aiwarehouse:users-snapshot" in users


def test_users_page_exposes_search_role_status_and_superadmin_review_only():
    page = (ROOT / "app/pages/admin/users.vue").read_text(encoding="utf-8")
    assert 'v-model="search"' in page
    assert 'v-model="roleFilter"' in page
    assert 'v-model="statusFilter"' in page
    assert "const isSuperadmin = computed(() => actor.value?.role === 'admin' && actor.value.is_superadmin)" in page
    assert 'v-if="isSuperadmin"' in page


def test_admin_api_client_uses_websocket_commands_for_data_reads_and_json_mutations():
    client = (ROOT / "app/composables/useAdminApi.ts").read_text(encoding="utf-8")
    assert "function getUsers(): Promise<AdminUser[]>" in client
    assert "realtimeRequest<AdminUser[]>('users.list')" in client
    assert "realtimeRequest<AdminProductsResponse>('products.list'" in client
    assert "realtimeRequest<{ product: AdminProduct }>('products.create'" in client
    assert "realtimeRequest('product_approval.confirm'" in client
    assert "getMe()" in client  # Authentication identity remains HTTP.


def test_main_chat_and_memory_commands_are_websocket_rpc_not_rest_polling():
    client = (ROOT / "app/composables/useChatApi.ts").read_text(encoding="utf-8")
    assert "conversation.list" in client
    assert "conversation.send_text" in client
    assert "memory.list" in client
    assert "memory.settings.update" in client
    # Binary image/audio/file sends remain multipart HTTP; ordinary text turns use WS.
    assert "conversation.send_text" in client
    page = (ROOT / "app/pages/assistant.vue").read_text(encoding="utf-8")  # the assistant moved to /assistant
    assert "setInterval" not in page
    assert "conversationSyncInterval" not in page
