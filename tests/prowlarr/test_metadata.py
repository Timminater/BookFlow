"""Generated, local Torznab responses. Never contact an indexer in these tests."""

import json
from unittest.mock import Mock

import pytest
import requests

from bookflow.core.release_candidates import ReleaseProfile, evaluate_candidate
from bookflow.core.request_runtime import RequestRuntime
from bookflow.core.search_plan import build_release_search_plan
from bookflow.core.search_service import SearchService, safe_detection_metadata
from bookflow.metadata_providers import BookMetadata
from bookflow.release_sources import SourceUnavailableError
from bookflow.release_sources.prowlarr.api import ProwlarrClient
from bookflow.release_sources.prowlarr.source import ProwlarrSource, _prowlarr_result_to_release
from bookflow.release_sources.prowlarr.torznab import parse_torznab_xml


def _feed(title, fields=""):
    return f"""<rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed"
      xmlns:dc="http://purl.org/dc/elements/1.1/">
      <channel><language>en</language>
        <item>
          <title>{title}</title><guid>test-id-1</guid><size>400000</size>
          <prowlarrindexer id="23">Test</prowlarrindexer>
          <category>7020</category>
          <enclosure type="application/x-bittorrent" url="https://example.test/a.torrent" />
          <torznab:attr name="seeders" value="8" />
          <torznab:attr name="not-for-storage" value="private-value"/>
          {fields}
        </item>
      </channel></rss>"""


def _search(monkeypatch, *responses):
    client = ProwlarrClient("http://mock.test", "mock")
    monkeypatch.setattr(client, "get_enriched_indexer_ids", lambda **kwargs: [])
    monkeypatch.setattr(client, "get_indexer_seed_settings", lambda **kwargs: {})
    fake_get = Mock(
        side_effect=[Mock(text=value) if isinstance(value, str) else value for value in responses]
    )
    monkeypatch.setattr(client._session, "get", fake_get)
    source = ProwlarrSource()
    monkeypatch.setattr(source, "_get_client", lambda: client)
    monkeypatch.setattr(
        source, "_get_selected_indexer_ids", lambda: list(range(1, len(responses) + 1))
    )
    monkeypatch.setattr(
        "bookflow.release_sources.prowlarr.source.config.get", lambda key, default=None: default
    )
    book = BookMetadata(provider="manual", provider_id="test", title="Demo", authors=["Test"])
    plan = build_release_search_plan(book, languages=["nl"], manual_query="Demo")
    return source.search(book, plan)


def test_torznab_to_normalized_candidate_preserves_trusted_fields_only(monkeypatch):
    xml = _feed(
        "Demo", '<dc:language>nl-NL</dc:language><torznab:attr name="Format" value="EPUB"/>'
    )
    (release,) = _search(monkeypatch, xml)
    candidate = RequestRuntime._candidate_from_release(release)
    profile = ReleaseProfile(title="Demo", allowed_languages=("nl",))
    assert evaluate_candidate(candidate, profile).accepted
    persisted = SearchService._normalized_candidate(candidate)
    assert "private-value" not in persisted and "example.test" not in persisted
    normalized = json.loads(persisted)
    assert normalized["language"] == "nl"
    assert normalized["format"] == "epub"
    for field in ("format", "language"):
        assert normalized[field + "_source"] == "field"
        assert normalized[field + "_confidence"] == "high"


@pytest.mark.parametrize(
    ("title", "language", "fmt"),
    [
        ("Demo [NL] [EPUB]", "nl", "epub"),
        ("Ebook Dutch NL EPUB Demo", "nl", "epub"),
        ("Demo &amp; X (NL ebook)", "nl", None),
        ("Demo.RETAiL.ePub.eBOOK-X", None, "epub"),
        ("Demo.DUTCH-X", "nl", None),
        ("Demo (epub, mobi)", None, None),
        ("Demo.EPUB.MOBI.eBook-X", None, None),
        ("Demo eBook", None, None),
        ("Demo (Dutch) {PDF}", "nl", "pdf"),
        ("Demo [NLD / EPUB]", "nl", "epub"),
        ("Demo.NL.ePub", "nl", "epub"),
        ("Demo.epub [NL]", "nl", "epub"),
        ("Demo [NL] EPUB/PDF", "nl", None),
        ("Demo Dutch.epub", None, "epub"),
        ("Demo en de Nederlandse taal.epub", None, "epub"),
        ("Demo - Get Lit", None, None),
        ("Demo [DUT] [MOBI]", "nl", "mobi"),
        ("Demo [en] [epub]", "en", "epub"),
        ("Demo EPUB", None, "epub"),
        ("Demo - De zomer en het leven", None, None),
        ("Demo - The EPUB Format Explained", None, None),
        ("Demo - Dutch courage", None, None),
        ("Demo [EPUB reader]", None, None),
        ("Demo.epub.exe", None, None),
        ("Demo [NL] [EN] [PDF/EPUB]", None, None),
        ("Demo [EN/NL] [EPUB]", None, "epub"),
    ],
)
def test_generic_title_evidence_keeps_strict_profile(monkeypatch, title, language, fmt):
    (release,) = _search(monkeypatch, _feed(title))
    assert (release.language, release.format) == (language, fmt)
    assert release.extra["language_confidence"] == ("medium" if language else "none")
    assert release.extra["format_confidence"] == ("medium" if fmt else "none")
    candidate = RequestRuntime._candidate_from_release(release)
    result = evaluate_candidate(candidate, ReleaseProfile(title="Demo", allowed_languages=("nl",)))
    assert result.accepted is (language == "nl" and fmt == "epub")


def test_field_evidence_overrides_title_and_ambiguous_values_stay_unknown():
    (item,) = parse_torznab_xml(
        _feed(
            "Demo [NL] [EPUB]",
            '<torznab:attr name="language" value="English"/>'
            '<torznab:attr name="bookformat" value="application/pdf"/>',
        )
    )
    release = _prowlarr_result_to_release(item)
    assert (release.language, release.format) == ("en", "pdf")
    assert release.extra["language_source"] == "field"
    (item,) = parse_torznab_xml(
        _feed(
            "Demo [NL] [EPUB]",
            '<torznab:attr name="language" value="nl"/>'
            '<torznab:attr name="language" value="en"/>'
            "<format>mobi</format><format>epub</format>",
        )
    )
    release = _prowlarr_result_to_release(item)
    assert (release.language, release.format) == (None, None)
    assert release.extra["language_source"] == release.extra["format_source"] == "conflict"


def test_enriched_mam_label_preserves_format_order_and_clean_title():
    release = _prowlarr_result_to_release(
        {"guid": "test-2", "title": "Demo [ENG / EPUB MOBI PDF]", "bookTitle": "Demo"},
        enable_format_detection=True,
    )
    assert (release.title, release.language, release.format) == ("Demo", "en", None)
    assert release.extra["formats"] == ["epub", "mobi", "pdf"]
    assert release.extra["format_source"] == "conflict"
    assert release.extra["format_confidence"] == "none"

    release = _prowlarr_result_to_release(
        {"guid": "test-3", "title": "Demo [ENG / EPUB]", "bookTitle": "Demo"},
        enable_format_detection=True,
    )
    assert (release.title, release.language, release.format) == ("Demo", "en", "epub")
    assert release.extra["format_source"] == release.extra["language_source"] == "mam"
    assert release.extra["format_confidence"] == "high"


@pytest.mark.parametrize(
    "record",
    [
        {"format": "epub, mobi"},
        {"formats": ["epub", "mobi"]},
        {"title": "Demo (epub, mobi)"},
    ],
)
def test_multiple_formats_never_pick_first(record):
    release = _prowlarr_result_to_release({"guid": "test-4", "title": "Demo [EPUB]", **record})
    assert release.format is None
    assert release.extra["format_source"] == "conflict"


def test_evidence_labels_are_allowlisted():
    assert not safe_detection_metadata(
        "prowlarr", {"language_source": "https://private.test", "format_source": []}
    )
    assert not safe_detection_metadata("other", {"language_source": "field"})
    assert safe_detection_metadata(
        "prowlarr", {"format_source": "title", "format_confidence": "high"}
    ) == {"format_source": "title", "format_confidence": "medium"}


@pytest.mark.parametrize(
    "response",
    [
        "<error code='100' description='Invalid key'/>",
        "<rss><channel><error code='100'/></channel></rss>",
        "<html>service unavailable</html>",
        "invalid XML",
        "",
        requests.ConnectionError("failed"),
        requests.HTTPError("503"),
    ],
)
def test_outage_is_distinct_from_zero_results(monkeypatch, response):
    with pytest.raises(SourceUnavailableError):
        _search(monkeypatch, response)


def test_empty_feed_and_partial_indexer_failure(monkeypatch):
    assert _search(monkeypatch, "<rss><channel/></rss>") == []
    with pytest.raises(TimeoutError):
        _search(monkeypatch, requests.Timeout())
    (release,) = _search(monkeypatch, requests.Timeout(), _feed("Demo [NL] [EPUB]"))
    assert release.format == "epub"
