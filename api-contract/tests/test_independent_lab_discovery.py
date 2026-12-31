"""Synthetic directory fixtures; actual publisher snapshots are tested in the cold-replay experiment."""
from hashlib import sha256

import pytest

from dynamic_backend.identification import identify
from dynamic_backend.independent_lab_discovery import CAMERAS, REVIEWS, IndependentLabDiscovery
from dynamic_backend.source_types import SourceFailure


def subject():
    return identify("iPad Pro 13 英寸 M4")


NBC_URL = REVIEWS+"?introa_search_title=iPad+Pro+13"
REVIEW = "https://www.notebookcheck.net/Apple-iPad-Pro-13-2024-review.834123.0.html"
CAM_URL = CAMERAS+"?camera=Alpha-a6700"
ARTICLE = "https://www.cined.com/sony-a6700-lab-test-rolling-shutter-dynamic-range-and-latitude/"


def card(title="Apple iPad Pro 13 (2024) review – tested tablet", cpu="Apple M4 10-Core", url=REVIEW):
    return (f'<a class="introa_large introa_review" href="{url}"><article><h2 class="introa_title">'
            f'<span class="rating">89%</span> {title}</h2><span class="introa_review_specs">{cpu}, 13"</span></article></a>')


def c_row(name="Sony Alpha a6700", ref="?camera=Alpha-a6700", cls="camera-item flowbtn-lab"):
    return f'<a data-camera="{name}" href="{ref}" class="{cls}">{name}</a>'


def fixture(mapping):
    calls = []
    def fetch(url, force=False):
        calls.append((url, force))
        page = mapping[url].encode()
        return page, sha256(page).hexdigest(), "fixture"
    return IndependentLabDiscovery(fetch), calls


def test_notebookcheck_subject_cpu_and_directory_provenance():
    site, calls = fixture({NBC_URL: card()+card(cpu="Apple M3", url=REVIEW.replace("123", "456"))})
    found = site.discover(subject(), force=True)
    assert found.status == "found" and found.candidates == [REVIEW] and found.provider == "notebookcheck"
    assert found.index_sha256 == found.steps[0]["snapshot_sha256"] and len(found.index_sha256) == 64
    assert calls == [(NBC_URL, True)]


@pytest.mark.parametrize("page", [
    card(cpu="Apple M3"), card(cpu="Apple M4 Pro"), card(cpu="Intel, Apple M4"),
    card(title="Apple iPad Pro 11 (2024) review"),
    card(title="Apple iPad Pro 13 M5 review"),
    card(title="Other brand review - Apple iPad Pro 13 (2024) review"),
    card(title="Apple iPad Pro 13 vs rivals review"),
    card(url="https://example.org/Apple-iPad-Pro-13-review.123.0.html"),
    card(url="https://www.notebookcheck.net@other.example/page.123.0.html"),
    card()+card(url=REVIEW.replace("123", "456")),
    card().replace('class="introa_review_specs"', 'class="ad-title"'),
    card().replace('introa_large introa_review','search-recommendation')
])
def test_review_index_rejects_wrong_model_cpu_multiple_or_untrusted(page):
    site, calls = fixture({NBC_URL:page})
    result = site.discover(subject())
    assert result.status == "not_found" and not result.candidates and len(calls) == 1


@pytest.mark.parametrize("label", ["Read Lab Test Article", "Sony a6700 Lab Test - Rolling Shutter, Dynamic Range and Latitude"])
def test_camera_catalogue_exact_label_slug_and_mode(label):
    other = ARTICLE.replace("6700", "6600")
    site, calls = fixture({CAMERAS:c_row()+c_row("Sony Alpha a6600","?camera=Alpha-a6600"),
                           CAM_URL:f'<a href="{other}">{label}</a><a href="{ARTICLE}">{label}</a>'})
    result = site.discover(identify("Sony ILCE-6700"), force=True)
    assert result.provider == "cined" and result.candidates == [ARTICLE] and result.status == "found"
    assert calls == [(CAMERAS, True),(CAM_URL, True)]
    assert [s["url"] for s in result.steps] == [CAMERAS,CAM_URL]


@pytest.mark.parametrize("catalogue", [
    c_row(ref="?camera=Alpha-a6600"), c_row(name="Sony a6700 / Sony a6600"),
    c_row(name="Sony Alpha a6700 and others"), c_row(cls="camera-item"),
    c_row(ref="https://bad.example/camera-database/?camera=Alpha-a6700"),
    c_row(ref="?camera=Alpha-a6700&alternate=1"),
])
def test_camera_wrong_unscoped_or_inconsistent_catalogue(catalogue):
    site, calls = fixture({CAMERAS:catalogue})
    result = site.discover(identify("Sony a6700"))
    assert result.status == "not_found" and len(calls) == 1


@pytest.mark.parametrize("links", [
    f'<a href="{ARTICLE}">Top reviews</a>',
    f'<a href="{ARTICLE}">Sony a6600 Lab Test - Rolling Shutter, Dynamic Range and Latitude</a>',
    f'<a href="{ARTICLE}#comments">Read Lab Test Article</a>',
    f'<a href="{ARTICLE}">Read Lab Test Article</a><a href="{ARTICLE.replace("latitude","other")}">Read Lab Test Article</a>',
])
def test_camera_article_disagreement_excludes_candidates(links):
    site, _ = fixture({CAMERAS:c_row(),CAM_URL:links})
    assert site.discover(identify("Sony a6700")).status == "not_found"


def test_refusal_does_not_retry_or_guess():
    calls = []
    def deny(url, force=False):
        calls.append(url)
        raise SourceFailure("requires_verification","来源要求验证。")
    result = IndependentLabDiscovery(deny).discover(subject())
    assert result.status == "unavailable" and "验证" in result.message and not result.candidates
    assert calls == [NBC_URL]


def test_no_remote_fetch_for_other_categories_or_unresolved_requests():
    site, calls = fixture({})
    for text in ["iPad Pro", "Apple Watch Series 10", "Sony WH-1000XM5", "iPhone 16 Pro"]:
        result = site.discover(identify(text))
        assert result.status == "unsupported_family" and not result.candidates
    assert not calls
