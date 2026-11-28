"""Add the phone number captured during new user registration.

Historical accounts retain NULL until they update their profile; new public
registrations require and normalize a phone number. PostgreSQL permits multiple
NULL values in a unique index, while preventing duplicate populated numbers.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261122_0005"
down_revision = "20261122_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("phone", sa.String(length=32), nullable=True))
    op.create_index("uq_users_phone", "users", ["phone"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_users_phone", table_name="users")
    op.drop_column("users", "phone")
