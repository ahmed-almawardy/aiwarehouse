"""Accounting API payloads. Columns are referenced by ``key``: a key chosen by the dashboard when a template is
created, and the column id afterwards."""
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

ColumnType = Literal["string", "integer", "decimal", "date", "datetime", "boolean"]
MatchAttribute = Literal[
    "merchant_sku", "any_sku", "barcode", "product_name", "brand", "product_description",
    "variant_color", "variant_description", "product_id", "variant_id",
]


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
    """Which columns hold what, for Calc. Revenue and cost are a price per unit or a line total."""
    cost_source: Literal["stock_in", "file"] = "stock_in"
    quantity: str | None = None
    revenue: str | None = None
    revenue_mode: Literal["unit", "total"] = "unit"
    cost: str | None = None
    cost_mode: Literal["unit", "total"] = "unit"
    fees: str | None = None
    date: str | None = None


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
