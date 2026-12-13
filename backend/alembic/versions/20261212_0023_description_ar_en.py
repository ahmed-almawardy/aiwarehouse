"""Separate Arabic and English descriptions on products and variants (replaces the single ``description``).

``products`` and ``product_props`` get ``description_ar`` and ``description_en``. Every existing description is split
into them (the stored "الوصف بالعربية: … / English description: …" text is cut at its two headers; an older text in one
language goes to the language it is written in), then ``description`` is dropped. The product audit trigger compared
``description``; it is rebuilt to compare the two new columns.

Downgrade restores ``description`` from the two columns in the same stored format.
"""
import re

from alembic import op
import sqlalchemy as sa

revision = "20261212_0023"
down_revision = "20261211_0022"
branch_labels = None
depends_on = None

ARABIC_HEADER = "الوصف بالعربية:"
ENGLISH_HEADER = "English description:"
_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
TABLES = ("products", "product_props")
TRIGGER_FUNCTION = "aiwarehouse_audit_product_change()"
OLD_TEST = "NEW.description IS DISTINCT FROM OLD.description"
NEW_TEST = "(NEW.description_ar IS DISTINCT FROM OLD.description_ar OR NEW.description_en IS DISTINCT FROM OLD.description_en)"


def _split(value):
    """(Arabic, English) of a stored description (a copy of app.services.product_descriptions.description_parts)."""
    text = str(value or "").strip()
    if not text:
        return None, None
    ar_marker, en_marker = f"{ARABIC_HEADER}\n", f"\n\n{ENGLISH_HEADER}\n"
    if text.startswith(ar_marker) and en_marker in text:
        arabic, english = text[len(ar_marker):].split(en_marker, 1)
        if arabic.strip() and english.strip():
            return arabic.strip(), english.strip()
    return (text, None) if _ARABIC_RE.search(text) else (None, text)


def _join(arabic, english):
    arabic, english = str(arabic or "").strip(), str(english or "").strip()
    if arabic and english:
        return f"{ARABIC_HEADER}\n{arabic}\n\n{ENGLISH_HEADER}\n{english}"
    return arabic or english or None


def _rebuild_trigger(bind, old, new):
    """Re-create the product audit function with ``old`` replaced by ``new`` (its other statements stay as they are)."""
    definition = bind.execute(sa.text(f"SELECT pg_get_functiondef('{TRIGGER_FUNCTION}'::regprocedure)")).scalar_one()
    assert old in definition, "the product audit trigger no longer compares description"
    bind.execute(sa.text(definition.replace(old, new)))


def upgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        op.add_column(table, sa.Column("description_ar", sa.Text(), nullable=True))
        op.add_column(table, sa.Column("description_en", sa.Text(), nullable=True))
        rows = bind.execute(sa.text(f"SELECT id, description FROM {table} WHERE description IS NOT NULL")).all()
        update = sa.text(f"UPDATE {table} SET description_ar = :ar, description_en = :en WHERE id = :id")
        for start in range(0, len(rows), 500):
            bind.execute(update, [
                {"id": row.id, "ar": ar, "en": en} for row in rows[start:start + 500] for ar, en in [_split(row.description)]
            ])
    _rebuild_trigger(bind, OLD_TEST, NEW_TEST)
    for table in TABLES:
        op.drop_column(table, "description")


def downgrade() -> None:
    bind = op.get_bind()
    for table in TABLES:
        op.add_column(table, sa.Column("description", sa.Text(), nullable=True))
        rows = bind.execute(sa.text(f"SELECT id, description_ar, description_en FROM {table}")).all()
        update = sa.text(f"UPDATE {table} SET description = :text WHERE id = :id")
        for start in range(0, len(rows), 500):
            bind.execute(update, [
                {"id": row.id, "text": _join(row.description_ar, row.description_en)} for row in rows[start:start + 500]
            ])
    _rebuild_trigger(bind, NEW_TEST, OLD_TEST)
    for table in TABLES:
        op.drop_column(table, "description_en")
        op.drop_column(table, "description_ar")
