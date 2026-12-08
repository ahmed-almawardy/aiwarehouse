"""Seed (or remove) a realistic catalogue and a load-test account for Locust (see loadtests/README.md).

    cd backend
    LOADTEST_PASSWORD='…' python -m scripts.seed_loadtest --products 2000 --variants 3 --accounts 20
    python -m scripts.seed_loadtest --cleanup

Every seeded product has the brand "LOADTEST" and every SKU starts with "LT-", so cleanup touches nothing else.
Product notifications are suppressed while seeding. Never run it against production.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import delete, select, text

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.entities import Merchant, Product, ProductBarcode, ProductProp, ProductPropsMerchantsSku, User
from app.services.barcodes import new_internal_barcode

BRAND = "LOADTEST"
COLORS = [("أسود", "#000000"), ("أبيض", "#FFFFFF"), ("أحمر", "#D32F2F"), ("أزرق", "#1976D2"), ("كحلي", "#1A237E"), ("فضي", "#C0C0C0")]
NAMES = ["Phone", "Headphones", "Laptop", "Tablet", "Watch", "Speaker", "Camera", "Charger", "Router", "Monitor"]


async def ensure_account(db, email: str, password: str) -> None:
    user = await db.scalar(select(User).where(User.email == email))
    if user is None:
        db.add(User(id=uuid4(), email=email, password_hash=hash_password(password), role="admin", is_active=True))
    elif user.role not in {"admin", "dev"} or not user.is_active:
        raise SystemExit(f"{email} exists but is not an active Admin/Dev account; use another LOADTEST_EMAIL.")


async def seed(products: int, variants: int, batch: int, accounts: int) -> None:
    if settings.app_env == "production":
        raise SystemExit("Refusing to seed load-test data in production.")
    email = os.environ.get("LOADTEST_EMAIL", "loadtest@aiwarehouse-load.com").strip().lower()
    password = os.environ.get("LOADTEST_PASSWORD", "")
    if len(password) < 10:
        raise SystemExit("Set LOADTEST_PASSWORD (at least 10 characters) for the load-test account.")

    rng = random.Random(20261208)
    async with AsyncSessionLocal() as db:
        await ensure_account(db, email, password)
        for number in range(1, accounts + 1):  # account pool: LOAD_EMAIL="loadtest-{n:02d}@aiwarehouse-load.com"
            await ensure_account(db, f"loadtest-{number:02d}@aiwarehouse-load.com", password)
        merchants = (await db.scalars(select(Merchant).where(Merchant.is_active.is_(True)))).all()
        if not merchants:
            raise SystemExit("Create at least one active merchant first.")
        await db.commit()

        existing = await db.scalar(select(Product.id).where(Product.brand == BRAND).limit(1))
        if existing is not None:
            raise SystemExit("Load-test data already exists; run with --cleanup first.")

        for start in range(0, products, batch):
            await db.execute(text("SET LOCAL app.suppress_product_notifications = 'on'"))
            for number in range(start, min(start + batch, products)):
                product = Product(
                    id=uuid4(), name=f"{rng.choice(NAMES)} LT-{number:06d}", brand=BRAND, status="active",
                    description=f"Load-test product {number}.",
                )
                db.add(product)
                db.add(ProductBarcode(product_id=product.id, value=new_internal_barcode(), is_primary=True))
                for index in range(variants):
                    color_name, color_hex = COLORS[(number + index) % len(COLORS)]
                    prop = ProductProp(
                        id=uuid4(), product_id=product.id, price=Decimal(rng.randrange(100, 50_000)),
                        quantity=rng.randrange(0, 60), color_name=color_name, color_hex=color_hex, currency="EGP",
                        description=f"Variant {index + 1}",
                    )
                    db.add(prop)
                    db.add(ProductPropsMerchantsSku(
                        prop_id=prop.id, product_id=product.id, merchant_id=rng.choice(merchants).id,
                        sku=f"LT-{number:06d}-{index + 1}",
                    ))
            await db.commit()
            print(f"seeded {min(start + batch, products)}/{products} products", flush=True)
    print(f"Done. Account: {email} (Admin). Run Locust with LOAD_EMAIL={email}.")


async def cleanup() -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(text("SET LOCAL app.suppress_product_notifications = 'on'"))
        ids = select(Product.id).where(Product.brand == BRAND)
        await db.execute(delete(ProductPropsMerchantsSku).where(ProductPropsMerchantsSku.product_id.in_(ids)))
        result = await db.execute(delete(Product).where(Product.brand == BRAND))
        await db.commit()
        print(f"Removed {result.rowcount} load-test products (variants, SKUs and barcodes cascade).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--products", type=int, default=2000)
    parser.add_argument("--variants", type=int, default=3)
    parser.add_argument("--batch", type=int, default=250)
    parser.add_argument("--accounts", type=int, default=0, help="also create loadtest-01..NN Admin accounts")
    parser.add_argument("--cleanup", action="store_true", help="remove every LOADTEST product")
    args = parser.parse_args()
    asyncio.run(cleanup() if args.cleanup else seed(args.products, args.variants, args.batch, args.accounts))


if __name__ == "__main__":
    main()
