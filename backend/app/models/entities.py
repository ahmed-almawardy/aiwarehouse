from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID as PyUUID, uuid4

from sqlalchemy import DDL, Enum, Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, Numeric, String, Text, JSON, UniqueConstraint, event, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utcnow(): return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "role IN ('admin', 'dev', 'moderator', 'normal')",
            name="ck_users_role_allowed",
        ),
        Index("uq_users_phone", "phone", unique=True),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    # Nullable for accounts created before phone registration was introduced;
    # new registrations are required to supply a unique phone number.
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(500), nullable=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="normal", server_default="normal", index=True)
    is_superadmin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"), index=True)
    # Publicly registered accounts remain blocked until an authorized superadmin activates them.
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class AccountSession(Base):
    """One encrypted, account-wide JWT shared by every authenticated device."""
    __tablename__ = "account_sessions"

    user_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    session_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), unique=True, nullable=False, index=True)
    token_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_owner_updated", "owner_user_id", "updated_at"),)

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160), default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    messages: Mapped[list["ChatMessage"]] = relationship(back_populates="conversation", cascade="all, delete-orphan", order_by="ChatMessage.created_at")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (Index("ix_chat_messages_conversation_created", "conversation_id", "created_at"),)

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    conversation_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text, default="")
    mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    barcode: Mapped[str | None] = mapped_column(String(160), nullable=True)
    attachment_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    response_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class UserMemorySetting(Base):
    __tablename__ = "user_memory_settings"

    user_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AdminNotification(Base):
    __tablename__ = "admin_notifications"
    __table_args__ = (
        Index("ix_admin_notifications_recipient_created", "recipient_user_id", "created_at"),
        Index("ix_admin_notifications_recipient_unread", "recipient_user_id", "read_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    recipient_user_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(40), nullable=False, default="product")
    resource_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ProductCreationRequest(Base):
    """Moderator-submitted AI product draft awaiting superadmin review."""
    __tablename__ = "product_creation_requests"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_product_creation_requests_status"),
        CheckConstraint("price >= 0", name="ck_product_creation_requests_price_nonnegative"),
        CheckConstraint("quantity >= 0", name="ck_product_creation_requests_quantity_nonnegative"),
        Index("ix_product_creation_requests_status_created", "status", "created_at"),
        Index("ix_product_creation_requests_moderator_created", "moderator_user_id", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    moderator_user_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    conversation_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_message_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("chat_messages.id", ondelete="SET NULL"), nullable=True, index=True
    )
    product_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending", index=True)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    description_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    color_name: Mapped[str] = mapped_column(String(80), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(7), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EGP", server_default="EGP")
    source_image_path: Mapped[str] = mapped_column(Text, nullable=False)
    generated_images: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    reviewer_user_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    moderator: Mapped[User] = relationship(foreign_keys=[moderator_user_id])
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewer_user_id])
    conversation: Mapped[Conversation] = relationship()
    product: Mapped["Product | None"] = relationship()


class ProductPropsMerchantsSku(Base):
    __tablename__ = 'prop_merchant_sku'
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    prop_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), index=True
    )
    merchant_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey('merchants.id', ondelete='CASCADE'), index=True
    )
    product_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey('products.id', ondelete='CASCADE'), index=True
    )
    sku: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)

    # Relations
    merchant: Mapped['Merchant'] = relationship(back_populates='sku_rel')
    product: Mapped["Product"] = relationship(back_populates='sku_rel')
    prop: Mapped['ProductProp'] = relationship(back_populates='sku_rel')


PRODUCT_STATUSES = ("draft", "in_stock", "out_of_stock")


def initial_product_status(quantity: int) -> str:
    """Status of a newly created product: In stock when it starts with units, otherwise Out of stock."""
    return "in_stock" if quantity > 0 else "out_of_stock"


class Manufacturer(Base):
    __tablename__ = "manufacturers"
    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160))
    __table_args__ = (
        CheckConstraint("trim(name) <> ''", name="ck_manufacturers_name"),
        Index("uq_manufacturers_name", func.lower(name), unique=True),
    )


#: "Other": the category of a product without one, in every database.
OTHER_CATEGORY_ID = PyUUID("00000000-0000-4000-8000-000000000001")


class Category(Base):
    """A product category. Products and subcategories keep its id; its name is written once, whatever its capitals."""
    __tablename__ = "categories"
    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(80))
    __table_args__ = (
        CheckConstraint("trim(name) <> ''", name="ck_categories_name"),
        Index("uq_categories_name", func.lower(name), unique=True),
    )


# A schema built from these models has "Other" from the start, as the migration gives it.
event.listen(Category.__table__, "after_create", DDL(f"INSERT INTO categories (id, name) VALUES ('{OTHER_CATEGORY_ID}', 'Other')"))


class Subcategory(Base):
    __tablename__ = "subcategories"
    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    category_id: Mapped[PyUUID] = mapped_column(ForeignKey("categories.id", name="fk_subcategories_category"))
    name: Mapped[str] = mapped_column(String(160))
    __table_args__ = (
        CheckConstraint("trim(name) <> ''", name="ck_subcategories_name"),
        UniqueConstraint("id", "category_id", name="uq_subcategories_id_category"),
        Index("uq_subcategories_name", category_id, func.lower(name), unique=True),
    )


class Attribute(Base):
    """The name of a product attribute (Voltage, Capacity ...), shared by every product that has it."""
    __tablename__ = "attributes"
    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160))
    __table_args__ = (
        CheckConstraint("trim(name) <> ''", name="ck_attributes_name"),
        Index("uq_attributes_name", func.lower(name), unique=True),
    )


class ProductAttribute(Base):
    """One attribute of one product: its value, and its place in the product's list."""
    __tablename__ = "product_attributes"
    __table_args__ = (CheckConstraint("trim(value) <> ''", name="ck_product_attributes_value"),)
    product_id: Mapped[PyUUID] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    attribute_id: Mapped[PyUUID] = mapped_column(ForeignKey("attributes.id"), primary_key=True, index=True)
    value: Mapped[str] = mapped_column(String(255))
    position: Mapped[int] = mapped_column(Integer)
    attribute: Mapped[Attribute] = relationship(viewonly=True)


class MeasurementUnit(Base):
    __tablename__ = "measurement_units"
    __table_args__ = (CheckConstraint("kind IN ('length', 'weight')", name="ck_unit_kind"),)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(40), primary_key=True)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        ForeignKeyConstraint(["subcategory_id", "category_id"], ["subcategories.id", "subcategories.category_id"],
                             name="fk_products_subcategory"),
        # trim(): the same as PostgreSQL's btrim() here, and known to every database the tests build the schema in.
        *(CheckConstraint(f"({k} IS NULL AND {k}_unit IS NULL) OR ({k} > 0 AND {k} IS NOT NULL AND {k}_unit IS NOT NULL AND trim({k}_unit) <> '')", name=f"ck_{k}_pair")
          for k in ('product_length', 'product_width', 'product_height', 'product_weight', 'packaging_length', 'packaging_width', 'packaging_height', 'packaging_weight')),
        CheckConstraint("units_per_carton > 0", name="ck_units_per_carton"),
        # Product lists are ordered newest first (created_at DESC, id DESC).
        Index("ix_products_created_id", "created_at", "id"),
        CheckConstraint("status IN ('draft', 'in_stock', 'out_of_stock')", name="ck_products_status_allowed"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(255))  # the English title
    name_ar: Mapped[str | None] = mapped_column(String(255), nullable=True)  # the Arabic title
    brand: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    description_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The numbered list under each description: its bullets, in order.
    bullets_ar: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    bullets_en: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list, server_default=text("'[]'"))
    # Set by hand in Edit product: draft | in_stock | out_of_stock (PRODUCT_STATUSES). New products start
    # as in_stock / out_of_stock from their quantity (initial_product_status).
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    # Required; a product saved without one is under "Other". Its subcategory is always one of this category's.
    category_id: Mapped[PyUUID] = mapped_column(
        ForeignKey("categories.id", name="fk_products_category"),
        nullable=False, default=OTHER_CATEGORY_ID, server_default=text(f"'{OTHER_CATEGORY_ID}'"), index=True,
    )
    manufacturer_id: Mapped[PyUUID | None] = mapped_column(ForeignKey("manufacturers.id", name="fk_products_manufacturer"), index=True)
    subcategory_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), index=True)
    product_length: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    product_length_unit: Mapped[str | None] = mapped_column(String(40))
    product_width: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    product_width_unit: Mapped[str | None] = mapped_column(String(40))
    product_height: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    product_height_unit: Mapped[str | None] = mapped_column(String(40))
    product_weight: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    product_weight_unit: Mapped[str | None] = mapped_column(String(40))
    packaging_length: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    packaging_length_unit: Mapped[str | None] = mapped_column(String(40))
    packaging_width: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    packaging_width_unit: Mapped[str | None] = mapped_column(String(40))
    packaging_height: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    packaging_height_unit: Mapped[str | None] = mapped_column(String(40))
    packaging_weight: Mapped[Decimal | None] = mapped_column(Numeric(18, 6))
    packaging_weight_unit: Mapped[str | None] = mapped_column(String(40))
    packaging_type: Mapped[str | None] = mapped_column(Enum(*('Carton Box', 'Plastic Bag', 'Gift Box', 'Shrink Wrap', 'Other'), name="packaging_type"))
    units_per_carton: Mapped[int | None] = mapped_column(Integer)
    fragile: Mapped[bool | None] = mapped_column(Boolean)
    finish_type: Mapped[str | None] = mapped_column(String(160))
    country_of_origin: Mapped[str | None] = mapped_column(String(2))
    # Features & Attributes: four short texts, whether it needs assembly (None: not said), and its own list of attributes.
    recommended_use: Mapped[str | None] = mapped_column(String(100))
    special_features: Mapped[str | None] = mapped_column(String(100))
    included_components: Mapped[str | None] = mapped_column(String(100))
    care_instructions: Mapped[str | None] = mapped_column(String(100))
    assembly_required: Mapped[bool | None] = mapped_column(Boolean)
    attributes: Mapped[list[ProductAttribute]] = relationship(cascade="all, delete-orphan", order_by=ProductAttribute.position)
    manufacturer: Mapped[Manufacturer | None] = relationship(viewonly=True)
    subcategory: Mapped[Subcategory | None] = relationship(viewonly=True)
    category_row: Mapped[Category] = relationship(foreign_keys=[category_id], lazy="selectin")
    # Optional: Amazon's fulfilment code (FN SKU) of the product; each variant can have its own too.
    fn_sku: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    barcodes: Mapped[list["ProductBarcode"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    images: Mapped[list["ProductImage"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    media: Mapped[list["ProductMedia"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="ProductMedia.position, ProductMedia.created_at"
    )
    merchant_stocks: Mapped[list["ProductMerchantStock"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    stock_movements: Mapped[list["StockMovement"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    product_props: Mapped[list["ProductProp"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="ProductProp.created_at"
    )

    sku_rel: Mapped[list["ProductPropsMerchantsSku"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="ProductPropsMerchantsSku.created_at"
    )
    merchant_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("merchants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    merchant_from: Mapped["Merchant | None"] = relationship(
        back_populates="source_products"
    )

    @property
    def category(self) -> str:
        """The category's name (to read; ``category_row`` changes it)."""
        return self.category_row.name


class ProductProp(Base):
    """A dated commercial/inventory batch for one barcode-level product.

    Every new price/color/currency receipt or catalog batch creates a ProductProp.
    Its quantity contributes to product totals and remains unassigned until a
    separate stock operation allocates some or all units to a receiving merchant.
    """
    __tablename__ = "product_props"
    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_product_props_price_nonnegative"),
        CheckConstraint("quantity >= 0", name="ck_product_props_quantity_nonnegative"),
        CheckConstraint("color_hex ~ '^#[0-9A-Fa-f]{6}$'", name="ck_product_props_color_hex_format"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_product_props_currency_format"),
        Index("ix_product_props_product_created", "product_id", "created_at", "id"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    color_name: Mapped[str] = mapped_column(String(80), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(7), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EGP", server_default="EGP")
    description_ar: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional: how many pieces one unit holds ("Set of 6"); a positive whole number, or empty.
    set_of: Mapped[int | None] = mapped_column(
        Integer, CheckConstraint("set_of IS NULL OR set_of > 0", name="ck_product_props_set_of_positive"), nullable=True,
    )
    # Optional, shown beside the colour: the variant's style (الشكل) and size (المقاس), and its FN SKU.
    shape: Mapped[str | None] = mapped_column(String(120))
    material: Mapped[str | None] = mapped_column(String(120))
    style: Mapped[str | None] = mapped_column(String(80), nullable=True)
    size: Mapped[str | None] = mapped_column(String(40), nullable=True)
    fn_sku: Mapped[str | None] = mapped_column(String(40), nullable=True)
    #: Optional: what tells the variant apart besides its colour, style and size ("2" of "Number of Items", "Pack of 3").
    label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: The variant's page in the store it was imported from (Add store), to open the original.
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # The cover photo (the variant's first photo); every photo and video is a ProductMedia row.
    photo_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Who added the variant (the Products page lists variants with this user).
    created_by_user_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now(), nullable=False)
    product: Mapped[Product] = relationship(back_populates="product_props")
    barcodes: Mapped[list["ProductBarcode"]] = relationship(back_populates="product_prop", cascade="all, delete-orphan")
    media: Mapped[list["ProductMedia"]] = relationship(
        back_populates="product_prop", cascade="all, delete-orphan", order_by="ProductMedia.position, ProductMedia.created_at"
    )
    merchant_stocks: Mapped[list["ProductMerchantStock"]] = relationship(
        back_populates="product_prop", cascade="all, delete-orphan"
    )
    stock_movements: Mapped[list["StockMovement"]] = relationship(back_populates="product_prop")
    sku_rel: Mapped[list["ProductPropsMerchantsSku"]] = relationship(
        back_populates="prop", cascade="all, delete-orphan", order_by="ProductPropsMerchantsSku.created_at"
    )


class Merchant(Base):
    """A marketplace, first-party website, or external dealer receiving stock."""
    __tablename__ = "merchants"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_merchants_slug"),
        CheckConstraint("merchant_type IN ('marketplace', 'website', 'dealer', 'legacy', 'other')", name="ck_merchants_type_allowed"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    merchant_type: Mapped[str] = mapped_column(String(30), nullable=False, default="dealer")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    contact_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    contact_phone: Mapped[str | None] = mapped_column(String(60), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    stocks: Mapped[list["ProductMerchantStock"]] = relationship(back_populates="merchant")
    movements: Mapped[list["StockMovement"]] = relationship(back_populates="merchant")
    source_products: Mapped[list["Product"]] = relationship( # the products that we GOT from him
        back_populates="merchant_from"
    )
    sku_rel: Mapped[list["ProductPropsMerchantsSku"]] = relationship(
        back_populates="merchant", cascade="all, delete-orphan", order_by="ProductPropsMerchantsSku.created_at"
    )


class ProductMerchantStock(Base):
    """Current stock balance for one commercial batch at one merchant."""
    __tablename__ = "product_merchant_stocks"
    __table_args__ = (
        UniqueConstraint("product_prop_id", "merchant_id", name="uq_product_prop_merchant_stock"),
        CheckConstraint("quantity >= 0", name="ck_product_merchant_stock_nonnegative"),
        Index("ix_product_merchant_stocks_merchant_quantity", "merchant_id", "quantity"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    product_prop_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), nullable=False, index=True)
    merchant_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sale_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    product: Mapped[Product] = relationship(back_populates="merchant_stocks")
    product_prop: Mapped[ProductProp] = relationship(back_populates="merchant_stocks")
    merchant: Mapped[Merchant] = relationship(back_populates="stocks")


class StockMovement(Base):
    """Append-only stock ledger for receiving and adjusting merchant inventory."""
    __tablename__ = "stock_movements"
    __table_args__ = (
        CheckConstraint("quantity_delta <> 0", name="ck_stock_movements_nonzero_delta"),
        Index("ix_stock_movements_product_created", "product_id", "created_at"),
        Index("ix_stock_movements_merchant_created", "merchant_id", "created_at"),
        # Dashboard analytics filter the whole ledger by date range.
        Index("ix_stock_movements_created_at", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    product_prop_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), nullable=False, index=True)
    merchant_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False, index=True)
    quantity_delta: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_before: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    movement_type: Mapped[str] = mapped_column(String(40), nullable=False, default="restock")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    product: Mapped[Product] = relationship(back_populates="stock_movements")
    product_prop: Mapped[ProductProp] = relationship(back_populates="stock_movements")
    merchant: Mapped[Merchant] = relationship(back_populates="movements")


class MerchantStockMovement(Base):
    """One withdrawal: units of one batch sent out of inventory to a merchant.

    The row keeps a snapshot (product, batch, price, quantities) so the
    withdrawal history stays readable after the batch or product changes.
    """
    __tablename__ = "merchant_stock_movements"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_merchant_stock_movements_quantity_positive"),
        Index("ix_merchant_stock_movements_merchant_created", "merchant_id", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    stock_movement_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("stock_movements.id", ondelete="SET NULL"), nullable=True, index=True)
    # The stock row (StockReceipt) the units were taken from, when the withdrawal was made from one row.
    stock_receipt_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("stock_receipts.id", ondelete="SET NULL"), nullable=True, index=True)
    product_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    product_prop_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="SET NULL"), nullable=True, index=True)
    merchant_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("merchants.id", ondelete="RESTRICT"), nullable=False, index=True)
    movement_type: Mapped[str] = mapped_column(String(40), nullable=False, default="withdrawal")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    product_sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    color_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    color_hex: Mapped[str | None] = mapped_column(String(7), nullable=True)
    batch_quantity_before: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    product_quantity_before: Mapped[int] = mapped_column(Integer, nullable=False)
    product_quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False, index=True)
    merchant: Mapped[Merchant] = relationship()


class StockReceipt(Base):
    """One stock-in: units of one variant received from a merchant (Received from merchants ledger).

    ``initial`` is the quantity a variant was created with, ``stock_in`` is stock added later from the
    Stock In page (its unit price may differ from the variant price), ``adjustment`` is a quantity
    correction made while editing the variant (signed). Snapshots keep the row readable after the
    variant, product or merchant is deleted.

    ``remaining_quantity`` is what is still in stock from this row: a withdrawal made from the row takes from it,
    any other decrease (sales, negative corrections) takes from the oldest rows first. Rows with nothing left are
    hidden on the Stock In and Stock Out pages (the ledger keeps them).
    """
    __tablename__ = "stock_receipts"
    __table_args__ = (
        CheckConstraint("quantity <> 0", name="ck_stock_receipts_nonzero_quantity"),
        CheckConstraint("remaining_quantity >= 0 AND (remaining_quantity = 0 OR remaining_quantity <= quantity)", name="ck_stock_receipts_remaining_range"),
        Index("ix_stock_receipts_open", "product_prop_id", "created_at", postgresql_where=text("remaining_quantity > 0")),
        # The unit price may be negative (a stock-in credit): revision 20261215_0027.
        CheckConstraint("receipt_type IN ('initial', 'stock_in', 'adjustment')", name="ck_stock_receipts_type_allowed"),
        Index("ix_stock_receipts_created_id", "created_at", "id"),
        Index("ix_stock_receipts_prop_created", "product_prop_id", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True)
    product_prop_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="SET NULL"), nullable=True)
    merchant_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("merchants.id", ondelete="SET NULL"), nullable=True, index=True)
    receipt_type: Mapped[str] = mapped_column(String(20), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    merchant_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    color_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    color_hex: Mapped[str | None] = mapped_column(String(7), nullable=True)
    variant_quantity_before: Mapped[int] = mapped_column(Integer, nullable=False)
    variant_quantity_after: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)


class BackgroundJob(Base):
    """History of one background job (Celery task): what ran, for which record, how it ended and how long it took.

    The row id is the Celery task id. Rows are written by app/services/background_jobs.py (queued) and by the
    worker's task signals (running / retrying / succeeded / failed); not shown in the dashboard.
    """
    __tablename__ = "background_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'retrying', 'succeeded', 'failed')", name="ck_background_jobs_status_allowed",
        ),
        Index("ix_background_jobs_status_queued", "status", "queued_at"),
        Index("ix_background_jobs_resource", "resource_type", "resource_id"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    runner: Mapped[str] = mapped_column(String(20), nullable=False, default="celery")  # celery | inline
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resource_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StoreImport(Base):
    """One "Add store" import: every product (and its variants) of one or more store pages, read in the background
    (``state`` holds what is left to read), checked on the preview page, then saved for one dealer on Confirm."""
    __tablename__ = "store_imports"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'needs_browser', 'ready', 'saving', 'saved', 'cancelled', 'failed')",
            name="ck_store_imports_status_allowed",
        ),
        Index("ix_store_imports_merchant_created", "merchant_id", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    merchant_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("merchants.id", ondelete="CASCADE"), nullable=False)
    created_by_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    urls: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    #: Save what is complete without waiting for Confirm (quantity and price changes included).
    auto_confirm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: What is left to read: {"listings": [store page urls], "products": [product urls], "known": [variant SKUs], ...}
    state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merchant: Mapped["Merchant"] = relationship()
    items: Mapped[list["StoreImportItem"]] = relationship(
        back_populates="store_import", cascade="all, delete-orphan", order_by="StoreImportItem.position",
    )


class StoreImportItem(Base):
    """One store product of an import: the editable draft (``data``: product fields and variants), or why it was
    skipped. ``product_id``: the product it updates (found by its dealer SKUs, else name and brand), then the one saved."""
    __tablename__ = "store_import_items"
    __table_args__ = (
        CheckConstraint("status IN ('ready', 'skipped', 'saved', 'removed')", name="ck_store_import_items_status_allowed"),
        Index("ix_store_import_items_import_position", "store_import_id", "position"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    store_import_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("store_imports.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ready")
    #: new | updated | unchanged (worked out when the item is read and after each edit); None while skipped.
    outcome: Mapped[str | None] = mapped_column(String(20), nullable=True)
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    error_reason: Mapped[str | None] = mapped_column(String(60), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    product_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
    store_import: Mapped[StoreImport] = relationship(back_populates="items")


class ImportMark(Base):
    """A product (or one of its variants) that an import created ("new") or changed ("updated"). Each person sees the
    badge until they open the product after the mark (ProductSeen)."""
    __tablename__ = "import_marks"
    __table_args__ = (
        CheckConstraint("kind IN ('new', 'updated')", name="ck_import_marks_kind_allowed"),
        Index("ix_import_marks_product", "product_id", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    product_prop_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    store_import_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("store_imports.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)


class ProductSeen(Base):
    """When a person last opened a product (clears the product's import badges for that person)."""
    __tablename__ = "product_seen"
    __table_args__ = (UniqueConstraint("user_id", "product_id", name="uq_product_seen_user_product"),)

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)


class ProductBarcode(Base):
    """A barcode of a product (``product_prop_id`` empty) or of one variant (every variant gets its own)."""
    __tablename__ = "product_barcodes"
    __table_args__ = (
        # A variant has exactly one barcode; product barcodes (no variant) are not limited by this index.
        Index("uq_product_barcodes_prop", "product_prop_id", unique=True, postgresql_where=text("product_prop_id IS NOT NULL")),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), index=True)
    product_prop_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), nullable=True
    )
    value: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    symbology: Mapped[str] = mapped_column(String(30), default="CODE_128")
    source: Mapped[str] = mapped_column(String(30), default="internal")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True)
    file_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    product: Mapped[Product] = relationship(back_populates="barcodes")
    product_prop: Mapped["ProductProp | None"] = relationship(back_populates="barcodes")


class ProductImage(Base):
    __tablename__ = "product_images"

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), index=True)
    image_path: Mapped[str] = mapped_column(Text)
    image_type: Mapped[str] = mapped_column(String(30), default="original")
    variant: Mapped[str | None] = mapped_column(String(50), nullable=True)
    product: Mapped[Product] = relationship(back_populates="images")


class ProductMedia(Base):
    """A photo or a video of a variant (``product_prop_id`` set) or a video of a product (``product_prop_id`` empty).

    ``is_generated``: made by the AI assistant; AI-generated photos and videos belong to variants.

    A product's photos stay in ``product_images``; a variant's photos live here, and its first one is also kept in
    ``ProductProp.photo_path`` (the cover shown by the withdrawals and receipts ledgers).
    """
    __tablename__ = "product_media"
    __table_args__ = (
        CheckConstraint("kind IN ('photo', 'video')", name="ck_product_media_kind"),
        Index("ix_product_media_prop_position", "product_prop_id", "position"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    product_prop_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("product_props.id", ondelete="CASCADE"), nullable=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    file_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # Made by the AI assistant (shown apart from the variant's own photos and videos; never its cover).
    is_generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    actor_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    product: Mapped[Product] = relationship(back_populates="media")
    product_prop: Mapped["ProductProp | None"] = relationship(back_populates="media")


class ProductAuditEvent(Base):
    """Immutable catalog change event written by PostgreSQL triggers."""
    __tablename__ = "product_audit_events"
    __table_args__ = (
        Index("ix_product_audit_events_created", "created_at"),
        Index("ix_product_audit_events_type_created", "event_type", "created_at"),
        Index("ix_product_audit_events_product_created", "product_id", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL"), nullable=True, index=True
    )
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    quantity_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quantity_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_before: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    price_after: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    status_before: Mapped[str | None] = mapped_column(String(30), nullable=True)
    status_after: Mapped[str | None] = mapped_column(String(30), nullable=True)
    actor_user_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GeneratedReport(Base):
    """Owner-scoped report artifacts generated through the assistant."""
    __tablename__ = "generated_reports"
    __table_args__ = (Index("ix_generated_reports_owner_created", "owner_user_id", "created_at"),)

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    owner_user_id: Mapped[PyUUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    period: Mapped[str] = mapped_column(String(20), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pdf_path: Mapped[str] = mapped_column(Text, nullable=False)
    xlsx_path: Mapped[str] = mapped_column(Text, nullable=False)
    chart_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class InternalChatRoom(Base):
    """Dashboard-only internal conversation: global room or one-to-one DM."""
    __tablename__ = "internal_chat_rooms"
    __table_args__ = (
        CheckConstraint("kind IN ('all', 'direct')", name="ck_internal_chat_rooms_kind"),
        CheckConstraint(
            "(kind = 'all' AND user_low_id IS NULL AND user_high_id IS NULL) OR "
            "(kind = 'direct' AND user_low_id IS NOT NULL AND user_high_id IS NOT NULL AND user_low_id < user_high_id)",
            name="ck_internal_chat_rooms_participants",
        ),
        UniqueConstraint("user_low_id", "user_high_id", name="uq_internal_chat_rooms_direct_pair"),
        Index("ix_internal_chat_rooms_low_user", "user_low_id", "updated_at"),
        Index("ix_internal_chat_rooms_high_user", "user_high_id", "updated_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str | None] = mapped_column(String(120), nullable=True)
    user_low_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    user_high_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    created_by_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, server_default=func.now(), nullable=False)


class CallRoom(Base):
    """Password-protected voice/video room for dashboard users (WebRTC, peer-to-peer)."""
    __tablename__ = "call_rooms"
    __table_args__ = (
        CheckConstraint("kind IN ('voice', 'video')", name="ck_call_rooms_kind"),
        CheckConstraint("max_participants BETWEEN 2 AND 6", name="ck_call_rooms_max_participants"),
        Index("ix_call_rooms_active_created", "closed_at", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    max_participants: Mapped[int] = mapped_column(Integer, nullable=False, default=6, server_default="6")
    created_by_user_id: Mapped[PyUUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CallParticipant(Base):
    """One live connection (peer) inside a call room. Rows are removed on leave/disconnect."""
    __tablename__ = "call_participants"
    __table_args__ = (
        UniqueConstraint("room_id", "user_id", name="uq_call_participants_room_user"),
        Index("ix_call_participants_room", "room_id"),
        Index("ix_call_participants_last_seen", "last_seen_at"),
    )

    peer_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True)
    room_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("call_rooms.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    audio_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    video_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)


class CallSignal(Base):
    """WebRTC signalling message (offer/answer/ICE) waiting for its recipient peer.

    SDP offers can exceed PostgreSQL's 8 KB NOTIFY limit, so the payload is stored
    here and only its id is announced; the recipient's socket reads and deletes it.
    """
    __tablename__ = "call_signals"
    __table_args__ = (
        CheckConstraint("signal_type IN ('offer', 'answer', 'ice')", name="ck_call_signals_type"),
        Index("ix_call_signals_created", "created_at"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    room_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("call_rooms.id", ondelete="CASCADE"), nullable=False)
    from_peer_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    to_peer_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(8), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)


class InternalChatMessage(Base):
    """Persistent internal message with an optional private attachment."""
    __tablename__ = "internal_chat_messages"
    __table_args__ = (
        Index("ix_internal_chat_messages_room_created", "room_id", "created_at"),
        Index("ix_internal_chat_messages_sender_created", "sender_user_id", "created_at"),
        CheckConstraint("length(content) <= 10000", name="ck_internal_chat_messages_content_length"),
        CheckConstraint("content <> '' OR attachment_path IS NOT NULL", name="ck_internal_chat_messages_content_or_attachment"),
    )

    id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    room_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("internal_chat_rooms.id", ondelete="CASCADE"), nullable=False)
    sender_user_id: Mapped[PyUUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    attachment_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    attachment_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attachment_content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attachment_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)
