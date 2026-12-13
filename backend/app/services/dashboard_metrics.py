from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import User
from app.services.stock_pricing import average_conditions, averages_by_currency, on_hand_value


async def get_user_role_counts(db: AsyncSession, actor_role: str) -> dict[str, int] | None:
    """Return account totals only to Admin/Dev users.

    A None result means the caller must omit all user metrics from its response.
    The role check lives in the service as defense in depth, in addition to the
    API route's authentication dependency and frontend conditional rendering.
    """
    if actor_role not in {"admin", "dev"}:
        return None

    rows = (await db.execute(
        select(User.role, func.count(User.id)).group_by(User.role)
    )).all()
    counts = {str(role): int(count) for role, count in rows}
    return {
        "total": sum(counts.values()),
        "admins": counts.get("admin", 0),
        "developers": counts.get("dev", 0),
        "moderators": counts.get("moderator", 0),
        "normal": counts.get("normal", 0),
    }


async def get_dashboard_summary(
    db: AsyncSession, actor_role: str, *, start_date, end_date, merchant_id=None, product_id=None,
) -> dict:
    """Every dashboard card for one filter (Africa/Cairo dates, optional merchant and product).

    * variants: every count is per variant (a product with three colours counts three times):
      ``total`` = created up to the end date, ``new_in_period`` = created inside the range,
      ``in_stock``/``sold_out`` = of those variants, how many hold stock now (quantity above zero / zero);
    * ``inventory_value_by_currency`` = on-hand value of those variants now: sum(stock row unit price × units left)
      over their stock rows that still hold units (e.g. 50×1 + 100×1 + 112×1 = 262);
    * ``received_value_by_currency`` = stock received inside the range (Received from merchants ledger);
    * users (Admin/Dev only) = accounts registered up to the end date, by role, and how many inside the range.
    A merchant matches a variant through its product's source merchant or a SKU of that merchant on the variant.
    """
    from sqlalchemy import exists, or_

    from app.models.entities import Product, ProductProp, ProductPropsMerchantsSku, StockReceipt
    from app.services.dashboard_stock_analytics import _local_bounds
    from app.services.inventory import serialize_inventory_value_totals

    if end_date < start_date:
        raise ValueError("end_date must be on or after start_date")
    if (end_date - start_date).days > 3660:
        raise ValueError("The selected date range cannot exceed 10 years")
    start_at, end_exclusive = _local_bounds(start_date, end_date)

    variant_filter = [ProductProp.created_at < end_exclusive]
    if product_id is not None:
        variant_filter.append(ProductProp.product_id == product_id)
    if merchant_id is not None:
        variant_filter.append(or_(Product.merchant_id == merchant_id, exists().where(
            ProductPropsMerchantsSku.merchant_id == merchant_id, ProductPropsMerchantsSku.prop_id == ProductProp.id,
        )))

    total, in_stock, sold_out, new_in_period = (int(value or 0) for value in (await db.execute(
        select(
            func.count(), func.count().filter(ProductProp.quantity > 0), func.count().filter(ProductProp.quantity <= 0),
            func.count().filter(ProductProp.created_at >= start_at),
        ).select_from(ProductProp).join(Product, Product.id == ProductProp.product_id).where(*variant_filter)
    )).one())

    on_hand = (await db.execute(
        select(StockReceipt.currency, on_hand_value())
        .join(ProductProp, ProductProp.id == StockReceipt.product_prop_id)
        .join(Product, Product.id == ProductProp.product_id)
        .where(*variant_filter, *average_conditions())
        .group_by(StockReceipt.currency).order_by(StockReceipt.currency)
    )).all()

    receipt_filter = [StockReceipt.created_at >= start_at, StockReceipt.created_at < end_exclusive]
    if product_id is not None:
        receipt_filter.append(StockReceipt.product_id == product_id)
    if merchant_id is not None:
        receipt_filter.append(StockReceipt.merchant_id == merchant_id)
    received = (await db.execute(
        select(StockReceipt.currency, func.sum(StockReceipt.unit_price * StockReceipt.quantity))
        .where(*receipt_filter).group_by(StockReceipt.currency).order_by(StockReceipt.currency)
    )).all()

    # Average unit price of the units still in stock from the stock rows of the range, per currency.
    average = (await db.execute(
        select(StockReceipt.currency, on_hand_value(), func.sum(StockReceipt.remaining_quantity))
        .where(*receipt_filter, *average_conditions()).group_by(StockReceipt.currency)
    )).all()

    response = {
        "range": {"start_date": start_date.isoformat(), "end_date": end_date.isoformat()},
        "variants": {"total": total, "new_in_period": new_in_period, "in_stock": in_stock, "sold_out": sold_out},
        "inventory_value_by_currency": serialize_inventory_value_totals(on_hand),
        "received_value_by_currency": serialize_inventory_value_totals(received),
        "avg_price_by_currency": averages_by_currency(average),
    }
    if actor_role in {"admin", "dev"}:
        rows = (await db.execute(
            select(User.role, func.count(User.id), func.count(User.id).filter(User.created_at >= start_at))
            .where(or_(User.created_at.is_(None), User.created_at < end_exclusive)).group_by(User.role)
        )).all()
        counts = {str(role): int(count) for role, count, _ in rows}
        response["users"] = {
            "total": sum(counts.values()), "new_in_period": sum(int(new) for _, _, new in rows),
            "admins": counts.get("admin", 0), "developers": counts.get("dev", 0),
            "moderators": counts.get("moderator", 0), "normal": counts.get("normal", 0),
        }
    return response
