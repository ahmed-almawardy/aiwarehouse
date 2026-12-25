import argparse
import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

# Import your Base after ensuring the project root is on sys.path if needed:
# from app.db.base import Base
# import your model module so all models are registered on Base.metadata


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL environment variable is not set.")
    # Normalize async driver URLs if SQLAlchemy sync engine is used
    return url.replace("postgresql+asyncpg://", "postgresql+psycopg://").replace(
        "postgresql+aiopg://", "postgresql+psycopg2://"
    )


def list_target_tables(conn, schema: str = "public", exclude: set[str] | None = None) -> list[str]:
    exclude = exclude or set()
    inspector = inspect(conn)
    tables = inspector.get_table_names(schema=schema)
    return [t for t in tables if t not in exclude]


def truncate_all_tables(database_url: str, schema: str = "public", exclude: set[str] | None = None, dry_run: bool = False) -> None:
    engine = create_engine(database_url, future=True)
    SessionLocal = sessionmaker(bind=engine, future=True)

    with engine.connect() as conn:
        tables = list_target_tables(conn, schema=schema, exclude=exclude)

    if not tables:
        print(f"No tables found in schema '{schema}'.")
        return

    quoted_tables = ", ".join(f'"{schema}"."{table}"' for table in tables)
    sql = f"TRUNCATE TABLE {quoted_tables} RESTART IDENTITY CASCADE;"

    print(f"Target schema: {schema}")
    print(f"Tables ({len(tables)}): {', '.join(tables)}")

    if dry_run:
        print("\n[DRY RUN] Would execute:")
        print(sql)
        return

    with SessionLocal() as session:
        with session.begin():
            session.execute(text(sql))
            if "categories" in tables:  # the category of every product saved without one (OTHER_CATEGORY_ID)
                session.execute(text("INSERT INTO categories (id, name) VALUES ('00000000-0000-4000-8000-000000000001', 'Other')"))

    print("\nAll target tables truncated and identity sequences reset.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Clear all data from PostgreSQL tables.")
    parser.add_argument("--schema", default="public", help="Database schema (default: public)")
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=["alembic_version"],
        help="Table names to skip (default: alembic_version)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print SQL without executing")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompt (required for non-interactive runs)",
    )
    args = parser.parse_args()

    db_url = get_database_url()
    exclude_set = set(args.exclude or [])

    if not args.dry_run and not args.yes:
        confirm = input(
            f"WARNING: This will permanently delete ALL data in schema '{args.schema}' "
            f"(excluding {sorted(exclude_set)}). Type 'TRUNCATE' to continue: "
        ).strip()
        if confirm != "TRUNCATE":
            print("Aborted.")
            return

    truncate_all_tables(
        database_url=db_url,
        schema=args.schema,
        exclude=exclude_set,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()