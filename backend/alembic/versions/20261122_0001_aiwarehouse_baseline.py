"""Create the pre-approval AI Warehouse schema using Alembic operations.

This is also an adoption baseline: existing tables are left in place so later
revisions can add missing columns and backfill legacy rows without dropping data.
New installations get a frozen schema snapshot; this revision never imports
live ORM metadata at runtime.
"""
from alembic import op
import sqlalchemy as sa

revision = "20261122_0001"
down_revision = "ec8eda4248b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "merchants" not in existing:
        op.create_table('merchants',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=160), nullable=False),
        sa.Column('slug', sa.String(length=180), nullable=False),
        sa.Column('merchant_type', sa.String(length=30), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('is_system', sa.Boolean(), nullable=False),
        sa.Column('contact_name', sa.String(length=160), nullable=True),
        sa.Column('contact_email', sa.String(length=320), nullable=True),
        sa.Column('contact_phone', sa.String(length=60), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("merchant_type IN ('marketplace', 'website', 'dealer', 'legacy', 'other')", name='ck_merchants_type_allowed'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('slug', name='uq_merchants_slug')
        )
        op.create_index(op.f('ix_merchants_is_active'), 'merchants', ['is_active'], unique=False)
        op.create_index(op.f('ix_merchants_slug'), 'merchants', ['slug'], unique=False)
    if "products" not in existing:
        op.create_table('products',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('sku', sa.String(length=100), nullable=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('brand', sa.String(length=160), nullable=True),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('color_name', sa.String(length=80), nullable=True),
        sa.Column('color_hex', sa.String(length=7), nullable=True),
        sa.Column('price', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('price >= 0', name='ck_products_price_nonnegative'),
        sa.CheckConstraint('quantity >= 0', name='ck_products_quantity_nonnegative'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_products_brand'), 'products', ['brand'], unique=False)
        op.create_index(op.f('ix_products_sku'), 'products', ['sku'], unique=True)
        op.create_index(op.f('ix_products_status'), 'products', ['status'], unique=False)
    if "users" not in existing:
        op.create_table('users',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('email', sa.String(length=320), nullable=False),
        sa.Column('password_hash', sa.String(length=500), nullable=True),
        sa.Column('role', sa.String(length=20), server_default='normal', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("role IN ('admin', 'dev', 'moderator', 'normal')", name='ck_users_role_allowed'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_users_email'), 'users', ['email'], unique=True)
        op.create_index(op.f('ix_users_role'), 'users', ['role'], unique=False)
    if "account_sessions" not in existing:
        op.create_table('account_sessions',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('session_id', sa.UUID(), nullable=False),
        sa.Column('token_ciphertext', sa.Text(), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id')
        )
        op.create_index(op.f('ix_account_sessions_expires_at'), 'account_sessions', ['expires_at'], unique=False)
        op.create_index(op.f('ix_account_sessions_session_id'), 'account_sessions', ['session_id'], unique=True)
    if "admin_notifications" not in existing:
        op.create_table('admin_notifications',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('recipient_user_id', sa.UUID(), nullable=False),
        sa.Column('event_type', sa.String(length=60), nullable=False),
        sa.Column('title', sa.String(length=180), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('resource_type', sa.String(length=40), nullable=False),
        sa.Column('resource_id', sa.UUID(), nullable=True),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['recipient_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_admin_notifications_recipient_created', 'admin_notifications', ['recipient_user_id', 'created_at'], unique=False)
        op.create_index('ix_admin_notifications_recipient_unread', 'admin_notifications', ['recipient_user_id', 'read_at'], unique=False)
        op.create_index(op.f('ix_admin_notifications_recipient_user_id'), 'admin_notifications', ['recipient_user_id'], unique=False)
        op.create_index(op.f('ix_admin_notifications_resource_id'), 'admin_notifications', ['resource_id'], unique=False)
    if "conversations" not in existing:
        op.create_table('conversations',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('owner_user_id', sa.UUID(), nullable=False),
        sa.Column('title', sa.String(length=160), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_conversations_owner_updated', 'conversations', ['owner_user_id', 'updated_at'], unique=False)
        op.create_index(op.f('ix_conversations_owner_user_id'), 'conversations', ['owner_user_id'], unique=False)
    if "generated_reports" not in existing:
        op.create_table('generated_reports',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('owner_user_id', sa.UUID(), nullable=True),
        sa.Column('period', sa.String(length=20), nullable=False),
        sa.Column('start_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('end_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_count', sa.Integer(), nullable=False),
        sa.Column('pdf_path', sa.Text(), nullable=False),
        sa.Column('xlsx_path', sa.Text(), nullable=False),
        sa.Column('chart_path', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_generated_reports_owner_created', 'generated_reports', ['owner_user_id', 'created_at'], unique=False)
        op.create_index(op.f('ix_generated_reports_owner_user_id'), 'generated_reports', ['owner_user_id'], unique=False)
    if "product_audit_events" not in existing:
        op.create_table('product_audit_events',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=True),
        sa.Column('product_name', sa.String(length=255), nullable=False),
        sa.Column('sku', sa.String(length=100), nullable=True),
        sa.Column('event_type', sa.String(length=60), nullable=False),
        sa.Column('quantity_before', sa.Integer(), nullable=True),
        sa.Column('quantity_after', sa.Integer(), nullable=True),
        sa.Column('price_before', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('price_after', sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column('status_before', sa.String(length=30), nullable=True),
        sa.Column('status_after', sa.String(length=30), nullable=True),
        sa.Column('actor_user_id', sa.UUID(), nullable=True),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_product_audit_events_actor_user_id'), 'product_audit_events', ['actor_user_id'], unique=False)
        op.create_index('ix_product_audit_events_created', 'product_audit_events', ['created_at'], unique=False)
        op.create_index(op.f('ix_product_audit_events_event_type'), 'product_audit_events', ['event_type'], unique=False)
        op.create_index('ix_product_audit_events_product_created', 'product_audit_events', ['product_id', 'created_at'], unique=False)
        op.create_index(op.f('ix_product_audit_events_product_id'), 'product_audit_events', ['product_id'], unique=False)
        op.create_index('ix_product_audit_events_type_created', 'product_audit_events', ['event_type', 'created_at'], unique=False)
    if "product_barcodes" not in existing:
        op.create_table('product_barcodes',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('value', sa.String(length=128), nullable=False),
        sa.Column('symbology', sa.String(length=30), nullable=False),
        sa.Column('source', sa.String(length=30), nullable=False),
        sa.Column('is_primary', sa.Boolean(), nullable=False),
        sa.Column('file_path', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_product_barcodes_product_id'), 'product_barcodes', ['product_id'], unique=False)
        op.create_index(op.f('ix_product_barcodes_value'), 'product_barcodes', ['value'], unique=True)
    if "product_images" not in existing:
        op.create_table('product_images',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('image_path', sa.Text(), nullable=False),
        sa.Column('image_type', sa.String(length=30), nullable=False),
        sa.Column('variant', sa.String(length=50), nullable=True),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_product_images_product_id'), 'product_images', ['product_id'], unique=False)
    if "product_props" not in existing:
        op.create_table('product_props',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('price', sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('color_name', sa.String(length=80), nullable=False),
        sa.Column('color_hex', sa.String(length=7), nullable=False),
        sa.Column('currency', sa.String(length=3), server_default='EGP', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("color_hex ~ '^#[0-9A-Fa-f]{6}$'", name='ck_product_props_color_hex_format'),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name='ck_product_props_currency_format'),
        sa.CheckConstraint('price >= 0', name='ck_product_props_price_nonnegative'),
        sa.CheckConstraint('quantity >= 0', name='ck_product_props_quantity_nonnegative'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_product_props_product_created', 'product_props', ['product_id', 'created_at', 'id'], unique=False)
        op.create_index(op.f('ix_product_props_product_id'), 'product_props', ['product_id'], unique=False)
    if "user_memory_settings" not in existing:
        op.create_table('user_memory_settings',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('enabled', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id')
        )
    if "chat_messages" not in existing:
        op.create_table('chat_messages',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('conversation_id', sa.UUID(), nullable=False),
        sa.Column('role', sa.String(length=16), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('mode', sa.String(length=16), nullable=True),
        sa.Column('barcode', sa.String(length=160), nullable=True),
        sa.Column('attachment_path', sa.Text(), nullable=True),
        sa.Column('attachment_filename', sa.String(length=255), nullable=True),
        sa.Column('response_json', sa.JSON(), nullable=True),
        sa.Column('error', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index('ix_chat_messages_conversation_created', 'chat_messages', ['conversation_id', 'created_at'], unique=False)
        op.create_index(op.f('ix_chat_messages_conversation_id'), 'chat_messages', ['conversation_id'], unique=False)
    if "product_merchant_stocks" not in existing:
        op.create_table('product_merchant_stocks',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('product_prop_id', sa.UUID(), nullable=False),
        sa.Column('merchant_id', sa.UUID(), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('quantity >= 0', name='ck_product_merchant_stock_nonnegative'),
        sa.ForeignKeyConstraint(['merchant_id'], ['merchants.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_prop_id'], ['product_props.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('product_prop_id', 'merchant_id', name='uq_product_prop_merchant_stock')
        )
        op.create_index(op.f('ix_product_merchant_stocks_merchant_id'), 'product_merchant_stocks', ['merchant_id'], unique=False)
        op.create_index('ix_product_merchant_stocks_merchant_quantity', 'product_merchant_stocks', ['merchant_id', 'quantity'], unique=False)
        op.create_index(op.f('ix_product_merchant_stocks_product_id'), 'product_merchant_stocks', ['product_id'], unique=False)
        op.create_index(op.f('ix_product_merchant_stocks_product_prop_id'), 'product_merchant_stocks', ['product_prop_id'], unique=False)
    if "stock_movements" not in existing:
        op.create_table('stock_movements',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('product_id', sa.UUID(), nullable=False),
        sa.Column('product_prop_id', sa.UUID(), nullable=False),
        sa.Column('merchant_id', sa.UUID(), nullable=False),
        sa.Column('quantity_delta', sa.Integer(), nullable=False),
        sa.Column('quantity_before', sa.Integer(), nullable=False),
        sa.Column('quantity_after', sa.Integer(), nullable=False),
        sa.Column('movement_type', sa.String(length=40), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('actor_user_id', sa.UUID(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('quantity_delta <> 0', name='ck_stock_movements_nonzero_delta'),
        sa.ForeignKeyConstraint(['actor_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['merchant_id'], ['merchants.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['product_id'], ['products.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['product_prop_id'], ['product_props.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id')
        )
        op.create_index(op.f('ix_stock_movements_actor_user_id'), 'stock_movements', ['actor_user_id'], unique=False)
        op.create_index('ix_stock_movements_merchant_created', 'stock_movements', ['merchant_id', 'created_at'], unique=False)
        op.create_index(op.f('ix_stock_movements_merchant_id'), 'stock_movements', ['merchant_id'], unique=False)
        op.create_index('ix_stock_movements_product_created', 'stock_movements', ['product_id', 'created_at'], unique=False)
        op.create_index(op.f('ix_stock_movements_product_id'), 'stock_movements', ['product_id'], unique=False)
        op.create_index(op.f('ix_stock_movements_product_prop_id'), 'stock_movements', ['product_prop_id'], unique=False)


def downgrade() -> None:
    # Non-destructive adoption baseline: never drop existing catalog/user data.
    pass
