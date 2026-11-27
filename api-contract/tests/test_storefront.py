from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
import hashlib
import json

from dynamic_backend.storefront import RankingCards, jd_catalog, video_discovery
from dynamic_backend.service import Backend


def test_ranking_joins_title_and_image_using_the_source_sku():
    parser = RankingCards()
    parser.feed("""
        <a href="https://item.jd.com/123456789.html">
          <img src="//img14.360buyimg.com/n7/s80x80_jfs/t1/device.jpg">
        </a>
        <a href="https://item.jd.com/123456789.html" title="Apple iPhone 17 Pro 银色">设备</a>
        <a href="https://other.example/123456789.html" title="无关链接"></a>
        <img src="https://other.example/comment.jpg">
    """)
    assert list(parser.records.values()) == [{
        "sku": "123456789",
        "url": "https://item.jd.com/123456789.html",
        "title": "Apple iPhone 17 Pro 银色",
        "image_url": "https://img14.360buyimg.com/n7/s80x80_jfs/t1/device.jpg",
        "brand": "Apple",
    }]


def test_live_video_selection_checks_exact_device_and_video_id():
    good = "BV1Enpxz5Ef3"
    other = "BV1qqsH69EmC"
    html = f"""
        <a href="//www.bilibili.com/video/{good}/">
          <h3 class="bili-video-card__info--tit" title="iPhone 17 Pro 续航测评"></h3>
        </a>
        <a href="//www.bilibili.com/video/{other}/">
          <h3 class="bili-video-card__info--tit" title="OPPO Reno 17 Pro 体验"></h3>
        </a>
    """.encode()

    class Backend:
        def fetch_public(self, url, force=False, max_age_seconds=3600):
            assert url.startswith("https://search.bilibili.com/all?")
            assert max_age_seconds == 600
            return SimpleNamespace(raw=html, collected_at="2026-11-26T08:00:00+00:00")

        def collect(self, url):
            assert url == f"https://www.bilibili.com/video/{good}/"
            return SimpleNamespace(video_metadata={"bvid": good, "title": "iPhone 17 Pro 续航测评"})

    data = video_discovery(Backend(), "Apple iPhone 17 Pro")
    assert [clip["bvid"] for clip in data["videos"]] == [good]


def test_public_cache_uses_observation_age_and_keeps_original_time(tmp_path):
    url = "https://www.jd.com/phb/key_99874aafbe2beeeae786.html"
    old_raw = b"catalog snapshot"
    old_hash = hashlib.sha256(old_raw).hexdigest()
    (tmp_path / "snapshot").write_bytes(old_raw)
    old_time = datetime.now(timezone.utc) - timedelta(seconds=400)
    snapshot = {"url": url, "storage_key": "snapshot", "sha256": old_hash,
                "collected_at": old_time.isoformat()}
    reads = []

    def transport(request):
        reads.append(request)
        return b"fresh catalog snapshot", request

    backend = SimpleNamespace(
        settings=SimpleNamespace(namespace="verification"),
        redis=SimpleNamespace(get=lambda _: json.dumps(snapshot), setex=lambda *_: None),
        collector=SimpleNamespace(transport=transport),
        _path=lambda key: tmp_path / key,
        _write_raw=lambda raw, _: (hashlib.sha256(raw).hexdigest(), "fresh"),
    )
    reused = Backend.fetch_public(backend, url, max_age_seconds=600)
    assert reused.raw == old_raw
    assert reused.collected_at == old_time.isoformat()
    assert not reads
    latest = Backend.fetch_public(backend, url, max_age_seconds=300)
    assert latest.raw == b"fresh catalog snapshot"
    assert reads == [url]


def test_public_catalog_paginates_publisher_links(monkeypatch):
    monkeypatch.setattr("dynamic_backend.storefront.JD_CHANNELS", (("phone", "手机", "key_99874aafbe2beeeae786"),))
    monkeypatch.setattr("dynamic_backend.storefront.EXTRA_PUBLIC_BOARDS", {})
    first = "https://www.jd.com/phb/key_99874aafbe2beeeae786.html"
    second = "https://www.jd.com/phb/key_99876fd6b6d082d5bdae.html"
    boards = {
        first: '<a href="https://item.jd.com/100000001.html" title="一号数码手机"></a>'
               '<a href="/phb/key_99876fd6b6d082d5bdae.html">另一份手机榜单</a>',
        second: '<a href="https://item.jd.com/100000002.html" title="二号数码手机"></a>',
    }
    backend = SimpleNamespace(fetch_public=lambda url, **_:
                              SimpleNamespace(raw=boards[url].encode(), collected_at="2026-11-26T08:00:00+00:00"))
    page1 = jd_catalog(backend)
    page2 = jd_catalog(backend, page=page1["next_page"])
    assert page1["next_page"] == 2
    assert page2["categories"][0]["products"][0]["sku"] == "100000002"
    assert page2["next_page"] is None
