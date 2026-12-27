"""Reproduce HTTP and layout failures without a real search service."""

from __future__ import annotations

import pytest
import requests

from bookflow.core.models import SearchFilters
from bookflow.release_sources import direct_download as dd


@pytest.fixture
def mirrors(monkeypatch):
    urls = ["https://one.invalid", "https://two.invalid"]
    monkeypatch.setattr(dd, "_search_pauses", {})
    monkeypatch.setattr(dd.network, "get_available_aa_urls", lambda: urls)
    monkeypatch.setattr(dd.network, "_ensure_initialized", lambda: None)
    monkeypatch.setattr(dd.network, "is_aa_auto_mode", lambda: True)
    current = [0]
    monkeypatch.setattr(dd.network, "get_aa_base_url", lambda: urls[current[0]])
    monkeypatch.setattr(dd.network, "set_aa_url_index", lambda index: current.__setitem__(0, index))
    monkeypatch.setattr(dd.downloader, "_apply_cf_bypass", lambda *_args: {})
    monkeypatch.setattr(dd.downloader, "get_proxies", lambda *_args: None)
    monkeypatch.setattr(dd.downloader, "get_ssl_verify", lambda *_args: True)
    monkeypatch.setattr(dd.network, "should_rotate_dns_for_url", lambda _url: True)
    return urls


@pytest.mark.parametrize(
    ("status", "error"), [(404, dd.SearchEndpointMissingError), (410, dd.SearchEndpointGoneError)]
)
def test_missing_search_is_paused_without_affecting_individual_book_404s(
    mirrors, monkeypatch, status, error
):
    now = [100.0]
    monkeypatch.setattr(dd.time, "monotonic", lambda: now[0])
    calls = []

    def get(url, **_kwargs):
        calls.append(url)
        response = requests.Response()
        response.status_code = status if "/search?" in url else 404
        response.url = url
        return response

    monkeypatch.setattr(dd.downloader.requests, "get", get)
    for query in ("first", "second"):
        with pytest.raises(error, match=str(status)):
            dd.search_books(query, SearchFilters(format=["epub"]))
    assert len(calls) == 2
    assert dd.downloader.html_get_page(mirrors[1] + "/md5/123") == ""
    assert len(calls) == 3
    now[0] += 3601
    monkeypatch.setattr(dd.downloader, "html_get_page", lambda *_args, **_kw: "No files found.")
    assert dd.search_books("again", SearchFilters(format=["epub"])) == []


def test_pinned_endpoint_never_changes_on_missing_page(mirrors, monkeypatch):
    monkeypatch.setattr(dd.network, "is_aa_auto_mode", lambda: False)

    def missing(*_args, **_kwargs):
        raise dd.downloader.MissingPageError(404)

    monkeypatch.setattr(dd.downloader, "html_get_page", missing)
    with pytest.raises(dd.SearchEndpointMissingError):
        dd.search_books("title", SearchFilters())
    assert set(dd._search_pauses) == {mirrors[0]}


def test_response_with_unrecognized_markup_is_not_zero_matches(mirrors, monkeypatch):
    def page(*_args, **kwargs):
        if kwargs["selector"].current_base == mirrors[0]:
            raise dd.downloader.MissingPageError(404)
        return "<table><tr><td>offline</td></tr></table>"

    monkeypatch.setattr(dd.downloader, "html_get_page", page)
    with pytest.raises(dd.SearchLayoutError):
        dd.search_books("title", SearchFilters())
    assert set(dd._search_pauses) == {mirrors[0]}
