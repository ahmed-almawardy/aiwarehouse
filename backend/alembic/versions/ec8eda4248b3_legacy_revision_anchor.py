"""Compatibility anchor for databases already stamped at ec8eda4248b3.

Some deployed AI Warehouse databases record this revision in ``alembic_version``.
The corresponding historical revision file is no longer present in the current
source tree. This no-op anchor preserves that revision identity and makes the
current schema baseline its direct successor. Fresh installations pass through
the anchor before creating the current schema in 20261122_0001.
"""

revision = "ec8eda4248b3"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Compatibility marker only; the historical operation is already applied
    # on databases stamped at this revision.
    pass


def downgrade() -> None:
    # No database operation was performed by this compatibility marker.
    pass
