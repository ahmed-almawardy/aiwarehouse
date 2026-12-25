"""Dependency-free checks for Alembic migration chain integrity."""
import ast
from pathlib import Path

MIGRATIONS = Path(__file__).parent.parent / "alembic" / "versions"


def _metadata(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    data = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in ("revision", "down_revision"):
                    data[target.id] = ast.literal_eval(node.value)
    return data


def test_migration_revisions_unique_and_parents_present():
    files = list(MIGRATIONS.glob("*.py"))
    metadata = {path: _metadata(path) for path in files}
    revisions = [m.get("revision") for m in metadata.values()]
    assert all(revisions), "Migration missing revision identifier"
    assert len(revisions) == len(set(revisions)), "Duplicate migration revision"
    known = set(revisions)
    for meta in metadata.values():
        parent = meta.get("down_revision")
        parents = parent if isinstance(parent, tuple) else (parent,)
        for value in parents:
            if value is not None:
                assert value in known, f"Missing migration parent: {value}"


def test_migration_chain_has_one_head():
    metadata = [_metadata(path) for path in MIGRATIONS.glob("*.py")]
    revisions = {m["revision"] for m in metadata}
    parents = set()
    for m in metadata:
        parent = m.get("down_revision")
        if isinstance(parent, tuple):
            parents.update(parent)
        elif parent:
            parents.add(parent)
    assert revisions - parents == {"20261228_0037"}, "Unexpected migration head(s)"


def test_legacy_revision_anchor_is_the_parent_of_the_current_baseline():
    metadata = {
        _metadata(path)["revision"]: _metadata(path)
        for path in MIGRATIONS.glob("*.py")
    }
    assert metadata["ec8eda4248b3"]["down_revision"] is None
    assert metadata["20261122_0001"]["down_revision"] == "ec8eda4248b3"


def test_migrations_are_valid_python():
    for path in MIGRATIONS.glob("*.py"):
        ast.parse(path.read_text(encoding="utf-8"))


def test_batch_details_migration_adds_only_nullable_batch_metadata():
    revision = (MIGRATIONS / "20261201_0010_product_batch_details.py").read_text(encoding="utf-8")
    assert 'revision = "20261201_0010"' in revision
    assert 'down_revision = "839356f996d9"' in revision
    assert 'op.add_column("product_props", sa.Column("description", sa.Text(), nullable=True))' in revision
    assert 'op.add_column("product_props", sa.Column("photo_path", sa.Text(), nullable=True))' in revision
    assert 'op.drop_column("product_props", "photo_path")' in revision


def test_description_migration_splits_the_old_text_and_rebuilds_the_audit_trigger():
    revision = (MIGRATIONS / "20261212_0023_description_ar_en.py").read_text(encoding="utf-8")
    upgrade = revision.split("\ndef downgrade()", 1)[0]
    assert upgrade.count('op.add_column(table, sa.Column("description_ar"') == 1 and "_split(row.description)" in upgrade
    assert upgrade.index("_rebuild_trigger(bind, OLD_TEST, NEW_TEST)") < upgrade.index('op.drop_column(table, "description")')
    assert "_rebuild_trigger(bind, NEW_TEST, OLD_TEST)" in revision.split("\ndef downgrade()", 1)[1]


def test_bullets_migration_keeps_old_products_and_records_edits_in_the_audit():
    revision = (MIGRATIONS / "20261226_0035_product_bullets.py").read_text(encoding="utf-8")
    upgrade, downgrade = revision.split("def upgrade()", 1)[1].split("def downgrade()", 1)
    assert "nullable=False, server_default=sa.text(\"'[]'\")" in upgrade  # products from before have none
    assert "_audit(DESCRIPTION, WITH_BULLETS)" in upgrade
    assert downgrade.index("_audit(WITH_BULLETS, DESCRIPTION)") < downgrade.index("op.drop_column")


def test_features_migration_keeps_old_products_and_records_edits_in_the_audit():
    revision = (MIGRATIONS / "20261227_0036_product_features_attributes.py").read_text(encoding="utf-8")
    upgrade, downgrade = revision.split("def upgrade()", 1)[1].split("def downgrade()", 1)
    assert 'op.add_column("products", sa.Column(field, sa.String(100)))' in upgrade  # nullable: products from before have none
    assert 'sa.ForeignKey("products.id", ondelete="CASCADE")' in upgrade and "_audit(WITH_FEATURES)" in upgrade
    assert downgrade.index("_audit(") < downgrade.index("op.drop_table") < downgrade.index("op.drop_column")


def test_categories_migration_moves_the_database_functions_before_the_old_column_goes():
    """Two functions of the database read the name on the product: both must know the id before the name is dropped."""
    revision = (MIGRATIONS / "20261228_0037_categories.py").read_text(encoding="utf-8")
    upgrade, downgrade = revision.split("def upgrade()", 1)[1].split("def downgrade()", 1)
    dropped = upgrade.index('op.drop_column("products", "category")')
    assert upgrade.index("DROP TRIGGER product_category_options") < upgrade.index("CREATE OR REPLACE FUNCTION ensure_general_subcategory()") < dropped
    assert upgrade.index("_audit((CHANGED, HISTORY))") < dropped
    # Pointing the rows at their category is not an edit: no history, no notification.
    assert upgrade.index("DISABLE TRIGGER USER") < upgrade.index("SET category_id = categories.id") < upgrade.index("ENABLE TRIGGER USER")
    assert downgrade.index("_audit(") < downgrade.index('op.drop_column("products", "category_id")') < downgrade.index('op.drop_table("categories")')
