"""Accounting subsystem: templates describing a merchant's transaction file, the rows imported from such files,
and the uploads they came from. Profit or loss per product is calculated from the rows (services/accounting_calc.py).

* A template has ordered columns. Each column has a type and two rules:
  required (the column must be present in an uploaded file) / optional, and nullable (a cell may be empty) / not nullable.
* A row keeps its cells as text in ``cells`` keyed by column id. A key that is absent means the column was missing
  from the file the row came from (so a required column is reported on that row); an empty string is an empty cell.
* ``match_rules`` pair a file column with a product attribute (barcode, product name, merchant SKU …): a row belongs
  to the product that matches every rule. ``calc_settings`` say which columns hold the quantity, revenue, cost and
  fees, where the cost comes from (our purchase prices or the file), and the commission and tax rates.
* ``accounting_purchase_prices`` hold what a variant costs us when it is typed in Accounting; without one, Calc uses the
  variant's Stock In prices.
"""
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID as PyUUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.entities import utcnow


class AccountingTemplate(Base):
    __tablename__ = "accounting_templates"
    __table_args__ = (UniqueConstraint("name", name="uq_accounting_templates_name"),)

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    merchant_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False, index=True)
    match_rules: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    calc_settings: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    columns: Mapped[list["AccountingColumn"]] = relationship(
        back_populates="template", cascade="all, delete-orphan", order_by="AccountingColumn.position",
    )


class AccountingColumn(Base):
    __tablename__ = "accounting_template_columns"
    __table_args__ = (
        UniqueConstraint("template_id", "name", name="uq_accounting_columns_template_name"),
        CheckConstraint(
            "data_type IN ('string', 'integer', 'decimal', 'date', 'datetime', 'boolean')",
            name="ck_accounting_columns_type_allowed",
        ),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    template_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("accounting_templates.id", ondelete="CASCADE"), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    data_type: Mapped[str] = mapped_column(String(20), nullable=False, default="string")
    required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    nullable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Filled into empty cells on upload: "today" / "now" (date and datetime columns) or a fixed text.
    default_value: Mapped[str | None] = mapped_column(String(120), nullable=True)

    template: Mapped[AccountingTemplate] = relationship(back_populates="columns")


class AccountingUpload(Base):
    __tablename__ = "accounting_uploads"

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    template_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("accounting_templates.id", ondelete="CASCADE"), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_columns: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    extra_columns: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    uploaded_by: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AccountingRow(Base):
    __tablename__ = "accounting_rows"
    __table_args__ = (Index("ix_accounting_rows_template_position", "template_id", "position"),)

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    template_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("accounting_templates.id", ondelete="CASCADE"), nullable=False)
    upload_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("accounting_uploads.id", ondelete="SET NULL"), nullable=True, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    cells: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class AccountingPurchasePrice(Base):
    """The purchase price of one unit of a variant, typed in Accounting, from ``starts_on`` until its next one: a price
    typed for a month never changes the profit of the months before it. ``price`` NULL: the Stock In prices again."""
    __tablename__ = "accounting_purchase_prices"
    __table_args__ = (CheckConstraint("price >= 0", name="ck_accounting_purchase_prices_nonnegative"),)

    prop_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), primary_key=True)
    starts_on: Mapped[date] = mapped_column(Date, primary_key=True)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    updated_by: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
