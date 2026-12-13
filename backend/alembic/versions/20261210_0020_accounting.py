"""Accounting subsystem: templates, their columns, uploads and imported rows."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261210_0020"
down_revision = "20261208_0019"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "accounting_templates",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("merchant_id", UUID, sa.ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("match_rules", postgresql.JSONB(), nullable=False),
        sa.Column("calc_settings", postgresql.JSONB(), nullable=False),
        sa.Column("created_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("name", name="uq_accounting_templates_name"),
    )
    op.create_index("ix_accounting_templates_merchant_id", "accounting_templates", ["merchant_id"])
    op.create_table(
        "accounting_template_columns",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("template_id", UUID, sa.ForeignKey("accounting_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("data_type", sa.String(20), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("nullable", sa.Boolean(), nullable=False),
        sa.Column("default_value", sa.String(120), nullable=True),
        sa.UniqueConstraint("template_id", "name", name="uq_accounting_columns_template_name"),
        sa.CheckConstraint(
            "data_type IN ('string', 'integer', 'decimal', 'date', 'datetime', 'boolean')",
            name="ck_accounting_columns_type_allowed",
        ),
    )
    op.create_index("ix_accounting_template_columns_template_id", "accounting_template_columns", ["template_id"])
    op.create_table(
        "accounting_uploads",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("template_id", UUID, sa.ForeignKey("accounting_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("missing_columns", postgresql.JSONB(), nullable=False),
        sa.Column("extra_columns", postgresql.JSONB(), nullable=False),
        sa.Column("uploaded_by", UUID, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_accounting_uploads_template_id", "accounting_uploads", ["template_id"])
    op.create_table(
        "accounting_rows",
        sa.Column("id", UUID, primary_key=True),
        sa.Column("template_id", UUID, sa.ForeignKey("accounting_templates.id", ondelete="CASCADE"), nullable=False),
        sa.Column("upload_id", UUID, sa.ForeignKey("accounting_uploads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("cells", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_accounting_rows_template_position", "accounting_rows", ["template_id", "position"])
    op.create_index("ix_accounting_rows_upload_id", "accounting_rows", ["upload_id"])


def downgrade() -> None:
    op.drop_table("accounting_rows")
    op.drop_table("accounting_uploads")
    op.drop_table("accounting_template_columns")
    op.drop_table("accounting_templates")
