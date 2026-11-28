from pathlib import Path
import importlib.util

spec = importlib.util.spec_from_file_location("sync", Path(__file__).parent.parent / "scripts" / "sync_postgres_password.py")
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


def test_env_value_extracts_password(tmp_path):
    p = tmp_path / ".env"
    p.write_text("OTHER=x\nPOSTGRES_PASSWORD=a=b\n")
    assert sync.env_value(p, "POSTGRES_PASSWORD") == "a=b"


def test_env_value_missing_or_empty_raises(tmp_path):
    p = tmp_path / ".env"
    p.write_text("POSTGRES_PASSWORD=\n")
    try:
        sync.env_value(p, "POSTGRES_PASSWORD")
    except ValueError as e:
        assert "missing or empty" in str(e)
    else:
        raise AssertionError("Expected ValueError")


def test_sql_literal_escapes_apostrophes():
    assert sync.sql_literal("abc'def") == "'abc''def'"


def test_sql_literal_handles_special_characters():
    assert sync.sql_literal("a;$\\\n\"'b") == "'a;$\\\n\"''b'"
