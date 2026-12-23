"""The bullets under a product's Arabic and English descriptions: two ordered lists of texts."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261226_0035"
down_revision = "20261225_0034"
branch_labels = depends_on = None

COLUMNS = ("bullets_ar", "bullets_en")
# The product audit function's test of a changed description: an edited bullet is one too.
DESCRIPTION = "NEW.description_ar IS DISTINCT FROM OLD.description_ar OR NEW.description_en IS DISTINCT FROM OLD.description_en"
WITH_BULLETS = DESCRIPTION + "".join(f" OR NEW.{column} IS DISTINCT FROM OLD.{column}" for column in COLUMNS)


def _audit(old: str, new: str) -> None:
    """Re-create the audit function with ``old`` replaced by ``new`` (the rest of it stays as it is)."""
    bind = op.get_bind()
    definition = bind.scalar(sa.text("SELECT pg_get_functiondef('aiwarehouse_audit_product_change()'::regprocedure)"))
    if old not in definition:
        raise RuntimeError("Unexpected product audit function definition")
    bind.exec_driver_sql(definition.replace(old, new))


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column("products", sa.Column(column, postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")))
    _audit(DESCRIPTION, WITH_BULLETS)


def downgrade() -> None:
    _audit(WITH_BULLETS, DESCRIPTION)
    for column in COLUMNS:
        op.drop_column("products", column)
