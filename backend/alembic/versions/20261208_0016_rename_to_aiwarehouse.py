"""Rename the database objects of the former product name to AI Warehouse.

Databases created before the rename hold trigger functions, triggers and LISTEN/NOTIFY channel names with the old
prefix (the earlier migrations now create them under the new one). This migration rewrites them in place:
functions are recreated from their own definition with the new name and channel names, triggers are recreated on
the new functions, then the old functions are dropped. On a database that never had the old names it does nothing.
"""
from alembic import op

revision = "20261208_0016"
down_revision = "20261208_0015"
branch_labels = None
depends_on = None

OLD, NEW = "catalogai", "aiwarehouse"


def _rename(old: str, new: str) -> None:
    op.execute(f"""
        DO $rename$
        DECLARE item record; definition text;
        BEGIN
            -- 1. Functions named with, or notifying on channels of, the old prefix: recreate under the new text.
            FOR item IN
                SELECT p.oid FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = current_schema() AND (p.proname LIKE '{old}%' OR p.prosrc LIKE '%{old}%')
            LOOP
                EXECUTE replace(pg_get_functiondef(item.oid), '{old}', '{new}');
            END LOOP;
            -- 2. Triggers: recreate with the new name, on the new function.
            FOR item IN
                SELECT t.oid, t.tgname, t.tgrelid::regclass AS relation FROM pg_trigger t
                WHERE NOT t.tgisinternal AND (t.tgname LIKE '%{old}%' OR pg_get_triggerdef(t.oid) LIKE '%{old}%')
            LOOP
                definition := replace(pg_get_triggerdef(item.oid), '{old}', '{new}');
                EXECUTE 'DROP TRIGGER ' || quote_ident(item.tgname) || ' ON ' || item.relation;
                EXECUTE definition;
            END LOOP;
            -- 3. The old functions are no longer used by any trigger.
            FOR item IN
                SELECT p.oid::regprocedure AS signature FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                WHERE n.nspname = current_schema() AND p.proname LIKE '{old}%'
            LOOP
                EXECUTE 'DROP FUNCTION ' || item.signature;
            END LOOP;
        END
        $rename$;
    """)


def upgrade() -> None:
    _rename(OLD, NEW)


def downgrade() -> None:
    _rename(NEW, OLD)
