import pytest

from app.core.csrf import should_reject_unsafe_request


ALLOWED = ["https://catalog.example.com", "http://localhost:3000"]


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS", "TRACE"])
def test_safe_methods_are_never_blocked_by_origin_guard(method):
    assert not should_reject_unsafe_request(method, "https://evil.example", "cross-site", ALLOWED)


def test_trusted_origin_allows_browser_mutation():
    assert not should_reject_unsafe_request("POST", "https://catalog.example.com", "same-origin", ALLOWED)


def test_trusted_origin_comparison_ignores_trailing_slash_and_case():
    assert not should_reject_unsafe_request("PATCH", "HTTPS://CATALOG.EXAMPLE.COM/", "same-site", ALLOWED)


def test_untrusted_origin_blocks_browser_mutation():
    assert should_reject_unsafe_request("POST", "https://attacker.example", "cross-site", ALLOWED)


def test_null_origin_is_rejected_for_unsafe_method():
    assert should_reject_unsafe_request("DELETE", "null", "none", ALLOWED)


def test_cross_site_fetch_metadata_blocks_even_without_origin():
    assert should_reject_unsafe_request("POST", None, "cross-site", ALLOWED)


def test_native_client_without_browser_origin_remains_supported():
    assert not should_reject_unsafe_request("POST", None, None, ALLOWED)


def test_same_site_but_untrusted_sibling_origin_is_rejected():
    assert should_reject_unsafe_request("PATCH", "https://attacker.example.com", "same-site", ALLOWED)
