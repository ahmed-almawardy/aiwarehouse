import pytest

from app.services.sql_policy import SAFE_SQL_TABLES, validate_read_query


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, sku, name, price, quantity FROM products LIMIT 10",
        "SELECT p.id, b.value FROM public.products AS p JOIN public.product_barcodes AS b ON b.product_id = p.id",
        "WITH stock AS (SELECT id, quantity FROM products WHERE quantity > 0) SELECT * FROM stock LIMIT 20",
        "SELECT COUNT(*) AS total FROM product_images",
    ],
)
def test_allows_select_from_catalog_allowlist(query):
    assert validate_read_query(query, set(SAFE_SQL_TABLES)) is not None


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM products WHERE id = 'x'",
        "UPDATE products SET quantity = 0",
        "INSERT INTO products (name) VALUES ('x')",
        "CREATE TABLE x (id integer)",
        "CREATE DATABASE x",
        "ALTER TABLE products ADD COLUMN x text",
        "DROP TABLE products",
        "TRUNCATE TABLE products",
        "SELECT * INTO new_products FROM products",
        "SELECT * FROM products FOR UPDATE",
        "SELECT * FROM products; DELETE FROM products",
        "WITH gone AS (DELETE FROM products RETURNING id) SELECT * FROM gone",
    ],
)
def test_rejects_writes_and_schema_operations(query):
    with pytest.raises(ValueError):
        validate_read_query(query, set(SAFE_SQL_TABLES))


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM users",
        "SELECT * FROM public.users",
        "SELECT * FROM conversations",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT * FROM other_schema.products",
        "SELECT pg_sleep(5)",
        "SELECT nextval('products_id_seq')",
        "SELECT set_config('search_path', 'public', false)",
        "CREATE USER warehouse_user WITH PASSWORD 'x'",
        "CREATE ROLE warehouse_role",
        "ALTER ROLE warehouse_role LOGIN",
        "GRANT SELECT ON products TO warehouse_role",
        "REVOKE SELECT ON products FROM warehouse_role",
        "SET ROLE warehouse_role",
        "SELECT current_user",
        "SELECT current_database()",
        "SELECT pg_notify('channel', 'payload')",
        "SELECT pg_read_file('/etc/passwd')",
        "CREATE SCHEMA warehouse",
        "DROP DATABASE warehouse",
        "ALTER SYSTEM SET log_statement = 'all'",
        "COPY products TO PROGRAM 'touch /tmp/sql-agent-should-not-run'",
    ],
)
def test_rejects_protected_tables_schemas_and_dangerous_functions(query):
    with pytest.raises(ValueError):
        validate_read_query(query, set(SAFE_SQL_TABLES))
