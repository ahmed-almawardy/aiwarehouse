"""SQL safety policy used by the natural-language database assistant.

Only a single SELECT against an explicit product-catalog allowlist is accepted.
All writes use structured SQLAlchemy product tools; there is deliberately no
arbitrary SQL write path.
"""

from sqlglot import exp, parse

SAFE_SQL_TABLES = frozenset({"products", "product_props", "product_barcodes", "product_images", "merchants", "product_merchant_stocks", "stock_movements"})
PROTECTED_TABLES = frozenset({
    "users",
    "conversations",
    "chat_messages",
    "user_memory_settings",
    "alembic_version",
    "checkpoints",
    "checkpoint_blobs",
    "checkpoint_writes",
    "checkpoint_migrations",
    "store",
})

DANGEROUS_READ_FUNCTIONS = frozenset({
    "pg_sleep",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_ls_waldir",
    "pg_stat_file",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "pg_stat_reset",
    "pg_stat_reset_shared",
    "pg_advisory_lock",
    "pg_try_advisory_lock",
    "pg_advisory_xact_lock",
    "nextval",
    "setval",
    "set_config",
    "dblink",
    "lo_import",
    "lo_export",
    "lo_unlink",
    "lo_get",
    "lo_open",
    "current_database",
    "current_user",
    "session_user",
    "current_role",
    "pg_get_userbyid",
    "pg_has_role",
    "pg_has_userid",
    "pg_listening_channels",
    "pg_notify",
    "pg_create_restore_point",
    "pg_switch_wal",
    "pg_create_physical_replication_slot",
    "pg_create_logical_replication_slot",
    "pg_drop_replication_slot",
})

# SQLGlot adds dialect-specific AST classes over time. Resolve optional
# administrative statement classes defensively across supported versions.
FORBIDDEN_QUERY_NODES = tuple(
    node for node in (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Create,
        exp.Alter,
        exp.Drop,
        exp.TruncateTable,
        exp.Command,
        getattr(exp, "Grant", None),
        getattr(exp, "Revoke", None),
        getattr(exp, "Set", None),
        getattr(exp, "Use", None),
    )
    if node is not None
)


def parse_single_statement(statement: str) -> exp.Expression:
    parsed = [item for item in parse(statement, read="postgres") if item is not None]
    if len(parsed) != 1:
        raise ValueError("Only one SQL statement is allowed per database query.")
    return parsed[0]


def _cte_names(tree: exp.Expression) -> set[str]:
    names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        alias = cte.args.get("alias")
        if alias is not None:
            identifier = getattr(alias, "this", None)
            name = getattr(identifier, "name", None)
            if name:
                names.add(str(name).lower())
    return names


def validate_table_references(tree: exp.Expression, allowed_tables: set[str]) -> None:
    cte_names = _cte_names(tree)
    for table in tree.find_all(exp.Table):
        table_name = table.name.lower()
        # A CTE reference is not a physical database table. Its underlying
        # SELECT is still walked and each real table is validated below.
        if table_name in cte_names and not table.db and not table.catalog:
            continue
        schema_name = (table.db or "").lower()
        catalog_name = (table.catalog or "").lower()

        if catalog_name:
            raise ValueError("Cross-database references are not allowed.")
        if schema_name and schema_name != "public":
            raise ValueError("Only catalog tables in the public schema are available.")
        if table_name in PROTECTED_TABLES:
            raise ValueError(f"Access to protected table '{table_name}' is not available.")
        if table_name not in allowed_tables:
            raise ValueError(f"Table '{table_name}' is not in the SQL assistant allowlist.")


def validate_read_query(query: str, allowed_tables: set[str]) -> exp.Expression:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("A non-empty SELECT query is required.")
    if len(query) > 20_000:
        raise ValueError("The SQL query is too long.")
    tree = parse_single_statement(query)
    if not isinstance(tree, exp.Query):
        raise ValueError("The SQL assistant accepts SELECT queries only.")

    if tree.find(exp.Into) or tree.find(exp.Lock):
        raise ValueError("SELECT INTO and row-locking queries are not allowed.")

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_QUERY_NODES):
            raise ValueError(
                "Data-changing SQL and schema/database operations are prohibited. "
                "Only SELECT queries are permitted."
            )
        if isinstance(node, exp.Func):
            # Anonymous functions retain their actual parsed identifier in
            # `.name`; native SQLGlot nodes (e.g. CURRENT_USER) use sql_name().
            if isinstance(node, exp.Anonymous):
                function_name = node.name.lower()
            else:
                function_name = (node.sql_name() or getattr(node, "name", "")).lower()
            if function_name in DANGEROUS_READ_FUNCTIONS:
                raise ValueError(
                    f"Function '{function_name}' is not allowed in read-only queries."
                )

    validate_table_references(tree, allowed_tables)
    return tree
