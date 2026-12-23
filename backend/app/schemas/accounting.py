"""Accounting API payloads. Columns are referenced by ``key``: a key chosen by the dashboard when a template is
created, and the column id afterwards."""
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

ColumnType = Literal["string", "integer", "decimal", "date", "datetime", "boolean"]
MatchAttribute = Literal[
    "any_sku", "merchant_sku", "asin", "barcode", "product_name", "brand", "product_description",
    "variant_color", "variant_description", "product_id", "variant_id",
]
MONTH = r"^(19|20)\d{2}-(0[1-9]|1[0-2])$"  # 2026-11


def _strip(value: str) -> str:
    return " ".join(str(value).split())


class ColumnIn(BaseModel):
    key: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    data_type: ColumnType = "string"
    required: bool = True
    nullable: bool = True
    default_value: str | None = Field(default=None, max_length=120)

    _clean = field_validator("name")(lambda cls, value: _strip(value))


class ColumnUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    data_type: ColumnType | None = None
    required: bool | None = None
    nullable: bool | None = None
    default_value: str | None = Field(default=None, max_length=120)
    clear_default: bool = False
    position: int | None = Field(default=None, ge=0, le=500)

    _clean = field_validator("name")(lambda cls, value: _strip(value) if value is not None else None)


class MatchRule(BaseModel):
    column: str = Field(min_length=1, max_length=64)
    attribute: MatchAttribute


class CalcSettings(BaseModel):
    """Which columns hold what, for Calc. Revenue and cost are a price per unit or a line total; the fees can be several
    columns, each always deducted ("deduct") or counted with its sign in the file ("signed": -29.64 taken, 6.67 given
    back). type: the column that says what a row is (order, refund, transfer …); total: what the file says reached the
    account, checked against the result. commission: % of the net sales; tax: % of the net sales less the purchase."""
    cost_source: Literal["stock_in", "file"] = "stock_in"
    quantity: str | None = None
    revenue: str | None = None
    revenue_mode: Literal["unit", "total"] = "unit"
    cost: str | None = None
    cost_mode: Literal["unit", "total"] = "unit"
    fees: list[str] = Field(default_factory=list, max_length=50)
    fees_mode: Literal["deduct", "signed"] = "deduct"
    date: str | None = None
    type: str | None = None
    total: str | None = None
    commission: float = Field(default=0, ge=0, le=100, allow_inf_nan=False)
    tax: float = Field(default=0, ge=0, le=100, allow_inf_nan=False)

    @field_validator("fees", mode="before")
    @classmethod
    def _one_or_more(cls, value):
        """Templates saved before there could be several fees columns hold one id, or none."""
        if value is None or value == "":
            return []
        return [value] if isinstance(value, str) else value

    _unique = field_validator("fees")(lambda cls, value: list(dict.fromkeys(value)))
    _round = field_validator("commission", "tax")(lambda cls, value: round(value, 4))


class TemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    merchant_id: UUID
    columns: list[ColumnIn] = Field(min_length=1, max_length=200)
    match_rules: list[MatchRule] = Field(default_factory=list, max_length=20)
    calc_settings: CalcSettings = Field(default_factory=CalcSettings)

    _clean = field_validator("name")(lambda cls, value: _strip(value))


class TemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    merchant_id: UUID | None = None
    match_rules: list[MatchRule] | None = Field(default=None, max_length=20)
    calc_settings: CalcSettings | None = None

    _clean = field_validator("name")(lambda cls, value: _strip(value) if value is not None else None)


class RowUpdate(BaseModel):
    cells: dict[str, str | None] = Field(max_length=200)


class RowsDelete(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=1000)


class SkuLink(BaseModel):
    """A SKU of the file and the variant it is."""
    sku: str = Field(min_length=1, max_length=100)
    prop_id: UUID


class PurchasePriceIn(BaseModel):
    """What one unit of these variants costs us. With a month: from that month on, the months before it keep theirs;
    without one: always. price null: the Stock In prices again."""
    prop_ids: list[UUID] = Field(min_length=1, max_length=500)
    price: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    month: str | None = Field(default=None, pattern=MONTH)
