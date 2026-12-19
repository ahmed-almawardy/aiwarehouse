from pathlib import Path

from tests.repo_files import read_or_skip


def test_realtime_0009_executes_trigger_ddl_as_individual_statements():
    migration = (
        Path(__file__).parents[1]
        / "alembic"
        / "versions"
        / "20261122_0009_websocket_realtime_rpc_events.py"
    )
    source = read_or_skip(migration)

    # asyncpg rejects multiple top-level SQL commands in one prepared statement.
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_notification_insert ON admin_notifications;\n        CREATE TRIGGER" not in source
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_chat_message ON chat_messages;\n        CREATE TRIGGER" not in source
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_conversation ON conversations;\n        CREATE TRIGGER" not in source
    assert source.count("CREATE TRIGGER trg_aiwarehouse_realtime_") == 3
    assert source.count("DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_") == 6


def test_fastapi_lifespan_does_not_run_alembic():
    main = Path(__file__).parents[1] / "app" / "main.py"
    source = read_or_skip(main)
    assert "alembic upgrade head" not in source
    assert "subprocess.run" not in source


def test_dev_launcher_migrates_before_starting_api():
    script = Path(__file__).parents[2] / "scripts" / "dev.sh"
    source = read_or_skip(script)
    api_build_step = source.index('build "${API_BUILD_ARGS[@]}" api')
    stop_step = source.index('stop api >/dev/null')
    migration_step = source.index("run --rm api alembic upgrade head")
    api_start_step = source.index("up -d api")
    assert stop_step < api_build_step < migration_step < api_start_step



def test_dev_launchers_start_the_worker_once_the_api_is_up():
    """Without the worker, background jobs (store imports, photo indexing) wait in Redis forever."""
    root = Path(__file__).parents[2]
    source = read_or_skip(root / "scripts" / "dev.sh")
    assert source.index("stop worker >/dev/null") < source.index('stop api >/dev/null')  # never an old worker on a new schema
    assert source.index("up -d qdrant redis") < source.index("up -d api")
    health = source.index("FastAPI did not become healthy")
    worker_start = source.index("up -d worker --no-deps --force-recreate")  # a fresh worker: the current code, every job
    assert health < worker_start < source.index("inspect ping") < source.index("exec bun run dev")
    assert "BACKEND=(postgres qdrant redis api worker)" in source and "stop worker api redis qdrant postgres" in source
    # dev-nofront.sh is the same backend, without Nuxt (one script to keep right).
    nofront = read_or_skip(root / "scripts" / "dev-nofront.sh")
    assert 'DEV_NO_FRONTEND=1 exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/dev.sh" "$@"' in nofront
    assert source.index('if [[ "$NO_FRONTEND" == "1" ]]; then\n  cat <<\'INFO\'') < source.index("exec bun run dev")


def test_production_deploy_stops_old_api_before_migration():
    script = Path(__file__).parents[2] / "deploy.sh"
    source = read_or_skip(script)
    stop_step = source.index('stop api >/dev/null')
    migration_step = source.index("run --rm api alembic upgrade head")
    start_step = source.index('up -d --remove-orphans')
    assert stop_step < migration_step < start_step


def test_ci_system_smoke_initializes_dev_env_and_migrates_before_api():
    workflow = Path(__file__).parents[2] / ".github" / "workflows" / "ci.yml"
    source = read_or_skip(workflow)
    assert "scripts/configure_env.py --mode development" in source
    migration = source.index("docker compose run --rm api alembic upgrade head")
    start_api = source.index("docker compose up -d api frontend")
    assert migration < start_api


def test_staging_and_production_deploy_workflows_call_migration_aware_scripts():
    root = Path(__file__).parents[2]
    staging = read_or_skip(root / ".github" / "workflows" / "deploy-staging.yml")
    production = read_or_skip(root / ".github" / "workflows" / "deploy-production.yml")
    assert "./scripts/deploy-staging.sh" in staging
    assert "./deploy.sh" in production
    assert "docker compose -f docker-compose.yml -f docker-compose.staging.yml up -d --build --remove-orphans" not in staging
    assert "docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build --remove-orphans" not in production


def test_staging_deployment_runs_migrations_before_api_start():
    script = Path(__file__).parents[2] / "scripts" / "deploy-staging.sh"
    source = read_or_skip(script)
    stop_step = source.index('stop api >/dev/null')
    migration_step = source.index("run --rm api alembic upgrade head")
    start_step = source.index('up -d --remove-orphans')
    assert stop_step < migration_step < start_step


def test_sql_agent_documented_database_grants_match_default_safe_allowlist():
    docs = read_or_skip(Path(__file__).parents[1] / "DATABASE_AGENT_RBAC.md")
    expected = (
        "GRANT SELECT ON TABLE products, product_props, product_barcodes, "
        "product_images, merchants, product_merchant_stocks, stock_movements TO catalog_reader;"
    )
    assert expected in docs


def test_disposable_ci_smoke_seeds_a_real_dev_account_and_logs_in():
    root = Path(__file__).parents[2]
    workflow = read_or_skip(root / ".github" / "workflows" / "ci.yml")
    smoke_job = workflow.split("  system-smoke:", 1)[1]
    assert "scripts/configure_env.py --mode development" in smoke_job
    assert "scripts.seed_smoke_user" in smoke_job
    assert "AIWAREHOUSE_SMOKE_PASSWORD" in smoke_job
    smoke_script = read_or_skip(root / "scripts" / "system_smoke.py")
    assert '"/api/v1/auth/login"' in smoke_script
    assert '"/api/v1/auth/me"' in smoke_script
    assert "CookieJar()" in smoke_script
    seed_script = read_or_skip(root / "backend" / "scripts" / "seed_smoke_user.py")
    assert 'role="dev"' in seed_script
    assert 'is_active=True' in seed_script
    assert "DEV_AUTH_BYPASS" not in smoke_job


def test_production_example_does_not_enable_dev_auth_bypass():
    example = read_or_skip(Path(__file__).parents[2] / "backend" / ".env.example")
    assert "DEV_AUTH_BYPASS=false" in example


def test_offline_alembic_sql_generation_fails_with_actionable_explanation():
    env = Path(__file__).parents[1] / "alembic" / "env.py"
    source = read_or_skip(env)
    assert "Offline Alembic SQL generation (--sql) is not supported" in source
    assert "Run `alembic upgrade head` against PostgreSQL" in source
