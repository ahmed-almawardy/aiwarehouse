from pathlib import Path

from alembic.autogenerate import compare_metadata, produce_migrations
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Column, MetaData, String, create_engine
from sqlalchemy.sql.schema import CheckConstraint

from app.db.base import Base
import app.models  # noqa: F401 - populate Base.metadata


BACKEND = Path(__file__).parents[1]


def test_alembic_environment_loads_all_orm_models_for_autogenerate():
    env_source = (BACKEND / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "target_metadata = Base.metadata" in env_source
    assert "import app.models" in env_source
    assert "compare_type=True" in env_source
    assert "compare_server_default=True" in env_source
    assert len(Base.metadata.tables) >= 15


def test_revision_graph_has_one_head_and_contains_schema_revisions():
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == ["20261228_0037"]
    revisions = {revision.revision for revision in scripts.walk_revisions()}
    assert {
        "20261122_0001", "20261122_0002", "20261122_0003", "20261122_0004",
        "20261122_0005", "20261122_0006", "20261122_0007", "20261122_0008", "20261122_0009",
        "839356f996d9", "20261201_0010"
    }.issubset(revisions)


def _portable_copy(source_metadata: MetaData) -> MetaData:
    """Copy ORM metadata for SQLite autogenerate smoke tests.

    PostgreSQL-only regex CHECK constraints are removed from the temporary
    copies; PostgreSQL integration runs retain and validate those constraints.
    """
    copied = MetaData()
    for table in source_metadata.sorted_tables:
        table.to_metadata(copied)
    for table in copied.tables.values():
        for constraint in list(table.constraints):
            if isinstance(constraint, CheckConstraint) and "~" in str(constraint.sqltext):
                table.constraints.remove(constraint)
    return copied


def test_autogenerate_detects_a_new_column_in_aiwarehouse_orm_metadata():
    """Exercise Alembic's comparison engine against the project's ORM tables."""
    engine = create_engine("sqlite:///:memory:")
    database_metadata = _portable_copy(Base.metadata)
    database_metadata.create_all(engine)

    changed_model_metadata = _portable_copy(Base.metadata)
    changed_model_metadata.tables["products"].append_column(
        Column("autogenerate_probe", String(80), nullable=True)
    )
    with engine.connect() as connection:
        migration_context = MigrationContext.configure(
            connection,
            # SQLite represents PostgreSQL UUID differently; PostgreSQL env.py
            # uses both comparisons as True in actual deployments.
            opts={"compare_type": False, "compare_server_default": False},
        )
        differences = compare_metadata(migration_context, changed_model_metadata)
        generated = produce_migrations(migration_context, changed_model_metadata)
    engine.dispose()

    added_columns = [item for item in differences if item[0] == "add_column"]
    assert len(added_columns) == 1
    assert added_columns[0][2] == "products"
    assert added_columns[0][3].name == "autogenerate_probe"
    assert generated.upgrade_ops.is_empty() is False


def test_legacy_startup_sql_migration_module_and_schema_create_all_are_removed():
    assert not (BACKEND / "app" / "db" / "migrations.py").exists()
    for folder in (BACKEND / "app", BACKEND / "scripts"):
        for path in folder.rglob("*.py"):
            assert "Base.metadata.create_all" not in path.read_text(encoding="utf-8"), path


def test_legacy_data_migration_uses_alembic_operations_and_sqlalchemy_core():
    revision = (BACKEND / "alembic" / "versions" / "20261122_0003_legacy_schema_reconciliation.py").read_text(encoding="utf-8")
    assert "op.add_column" in revision
    assert "op.alter_column" in revision
    assert "op.create_check_constraint" in revision
    assert "op.create_foreign_key" in revision
    assert "insert(props).from_select" in revision
    assert "update(users)" in revision
    assert "pg_insert(merchants)" in revision
    assert "CREATE TABLE" not in revision
    assert "ALTER TABLE" not in revision


def test_latest_revision_reinstalls_product_notification_trigger_for_existing_0002_databases():
    revision = (BACKEND / "alembic" / "versions" / "20261122_0004_product_audit_triggers.py").read_text(encoding="utf-8")
    assert "CREATE OR REPLACE FUNCTION aiwarehouse_notify_product_change()" in revision
    assert "CREATE TRIGGER trg_aiwarehouse_product_notifications" in revision
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_product_notifications ON products" in revision


def test_frozen_baseline_contains_all_preapproval_orm_tables_and_columns():
    import ast

    baseline = ast.parse((BACKEND / "alembic" / "versions" / "20261122_0001_aiwarehouse_baseline.py").read_text(encoding="utf-8"))
    created = {}
    for node in ast.walk(baseline):
        if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
            continue
        if not isinstance(node.test.left, ast.Constant) or not isinstance(node.test.left.value, str):
            continue
        table_name = node.test.left.value
        for call in ast.walk(node):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "create_table"
                and call.args
                and isinstance(call.args[0], ast.Constant)
                and call.args[0].value == table_name
            ):
                continue
            created[table_name] = {
                arg.args[0].value
                for arg in call.args[1:]
                if isinstance(arg, ast.Call)
                and isinstance(arg.func, ast.Attribute)
                and arg.func.attr == "Column"
                and arg.args
                and isinstance(arg.args[0], ast.Constant)
            }

    # The approval request and chat tables are later revisions, not part of the frozen baseline.
    expected_tables = set(Base.metadata.tables) - {
        "product_creation_requests", "internal_chat_rooms", "internal_chat_messages",
        # Added by later revisions (0011-0013, 0015 and 69423ddd5a4f).
        "merchant_stock_movements", "call_rooms", "call_participants", "call_signals", "prop_merchant_sku", "stock_receipts", "background_jobs",
        "accounting_templates", "accounting_template_columns", "accounting_uploads", "accounting_rows",
        "manufacturers", "subcategories",  # revision 20261223_0032
        "measurement_units",  # revision 20261224_0033
        "accounting_purchase_prices",  # revision 20261225_0034
        "attributes", "product_attributes",  # revision 20261227_0036
        "categories",  # revision 20261228_0037
        "product_media",  # revision 20261211_0022
        "store_imports", "store_import_items", "import_marks", "product_seen",  # revision 20261220_0029
    }
    assert set(created) == expected_tables
    for table_name in expected_tables:
        expected_columns = set(Base.metadata.tables[table_name].columns.keys())
        if table_name == "users":
            # is_superadmin is added by 0002, phone by 0005 and activation by 0006.
            expected_columns.remove("is_superadmin")
            expected_columns.remove("phone")
            expected_columns.remove("is_active")
        if table_name == "product_merchant_stocks":
            # Merchant-specific sale_price is introduced by the latest revision.
            expected_columns.remove("sale_price")
        if table_name == "product_props":
            # Optional batch descriptions and photo paths are introduced by revision 0010.
            expected_columns -= {"description_ar", "description_en"}  # the two descriptions: revision 20261212_0023 (0010 added "description")
            expected_columns.remove("photo_path")
            expected_columns.discard("created_by_user_id")  # who added the variant: revision 20261211_0022
            expected_columns.discard("set_of")  # "Set of": revision 20261215_0025
            expected_columns -= {"style", "size", "fn_sku"}  # revision 20261219_0028
            expected_columns.discard("source_url")  # the store page it was imported from: revision 20261221_0030
            expected_columns.discard("label")  # the variant label: revision 20261222_0031
            expected_columns -= {"shape", "material"}  # revision 20261224_0033
        if table_name == "product_barcodes":
            expected_columns.discard("product_prop_id")  # a variant's own barcode: revision 20261211_0022
        if table_name == "products":
            expected_columns -= {"manufacturer_id", "subcategory_id", "finish_type", "country_of_origin"}
            # The baseline still had product-level price/quantity/sku/colour; 0f1a5cedf60d moved them to variants.
            expected_columns |= {"price", "quantity", "sku", "color_name", "color_hex", "description"}
            expected_columns -= {"description_ar", "description_en"}  # replaced "description": revision 20261212_0023
            expected_columns.discard("merchant_id")  # the source merchant is added by revision 38e967db297e
            expected_columns.discard("name_ar")  # the Arabic title is added by revision 20261211_0021
            expected_columns.discard("category_id")  # "category" is added by revision 20261215_0024, and becomes an id in 20261228_0037
            expected_columns.discard("fn_sku")  # revision 20261219_0028
            expected_columns -= {"bullets_ar", "bullets_en"}  # the bullets under the descriptions: revision 20261226_0035
            # Features & Attributes: revision 20261227_0036.
            expected_columns -= {"recommended_use", "special_features", "included_components", "care_instructions", "assembly_required"}
            # Measurements, packaging and fragile: revision 20261224_0033.
            measured = ("product_length", "product_width", "product_height", "product_weight",
                        "packaging_length", "packaging_width", "packaging_height", "packaging_weight")
            expected_columns -= {*measured, *(f"{name}_unit" for name in measured), "units_per_carton", "packaging_type", "fragile"}
        assert created[table_name] == expected_columns, table_name


def test_websocket_realtime_migration_uses_one_ddl_command_per_execute():
    """asyncpg prepared statements reject multiple top-level DDL commands."""
    revision = (BACKEND / "alembic" / "versions" / "20261122_0009_websocket_realtime_rpc_events.py").read_text(encoding="utf-8")
    upgrade_source = revision.split("\ndef downgrade()", 1)[0]
    assert upgrade_source.count("DROP TRIGGER IF EXISTS") == 3
    assert upgrade_source.count("CREATE TRIGGER") == 3
    # Every DROP and CREATE is a distinct Alembic execution call.
    assert upgrade_source.count("op.execute(sa.text(") >= 8
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_notification_insert ON admin_notifications;\n        CREATE TRIGGER" not in revision
    assert "DROP TRIGGER IF EXISTS trg_aiwarehouse_realtime_chat_message ON chat_messages;\n        CREATE TRIGGER" not in revision


def test_latest_stock_sale_price_migration_backfills_existing_rows():
    revision = (BACKEND / "alembic" / "versions" / "839356f996d9_.py").read_text(encoding="utf-8")
    assert 'sa.Column("sale_price", sa.Numeric(12, 2), nullable=True)' in revision
    assert "UPDATE product_merchant_stocks AS stock" in revision
    assert "SET sale_price = prop.price" in revision
    assert "WHERE prop.id = stock.product_prop_id" in revision
    assert "WHERE sale_price IS NULL" in revision
    assert 'nullable=False' in revision
    assert "Cannot migrate sale_price" in revision
