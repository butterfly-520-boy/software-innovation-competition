"""Parser and provenance boundaries. All numbers in these fixtures are synthetic."""
import json
from datetime import datetime,timezone
import pytest
from dynamic_backend.sources import parse_html
from dynamic_backend.price_data import validity
from dynamic_backend.media_discovery import MediaDiscovery,CATALOG
from dynamic_backend.identification import identify


def listing(offers,**extra):
    node=dict({'@type':'Product','name':'Sony WH1000XM5/B','brand':{'name':'Sony'},'sku':'device-b','offers':offers},**extra)
    return ('<script type="application/ld+json">'+json.dumps(node)+'</script>').encode()


def article(hours=12,minutes=34,extra='',brand='Sony WH-1000XM5'):
    return f'''<h1>{brand} review</h1><h2>How good is the battery life of the {brand}?</h2>
    <p>Our standard battery test yielded a result of {hours} hours, {minutes} minutes with ANC on. Interestingly, disabling ANC and re-running the test improved the result, yielding a total battery life of 25 hours and 6 minutes under the same test conditions.</p>{extra}
    <h2>Rival comparison</h2><p>Another model lasted 99 hours, 59 minutes.</p>'''.encode()


def test_listing_quote_records_scope_and_never_checkout_claim():
    p=parse_html('https://electronics.sony.com/product/device',listing({'@type':'Offer','price':123.45,'priceCurrency':'USD'}))
    assert p.platform=='sony_store' and p.source_kind=='retailer'
    q=p.price_quotes[0]
    assert q['seller']=='Sony Electronics' and q['market']=='US' and not q['checkout_verified']
    f=next(f for f in p.facts if f.key=='purchase_cost')
    assert f.value=={'kind':'money','amount':'123.45','currency':'USD'}
    assert {'quote_kind','listing_sku','seller','market','availability','checkout_conditions'} <= {a['key'] for a in f.conditions}


@pytest.mark.parametrize('offer,selection',[
    ({'price':'12.00','priceCurrency':'USD','priceValidUntil':'2000-01-01'},'expired'),
    ({'price':'12.00','priceCurrency':'USD','priceValidUntil':'nonsense'},'invalid_validity'),
    ({'price':'12.00','priceCurrency':'USD','sku':'different'},'sku_mismatch'),
])
def test_expired_mismatched_or_invalid_offer_never_becomes_price_metric(offer,selection):
    p=parse_html('https://item.jd.com/123.html',listing(offer,sku='123'))
    assert p.price_quotes[0]['selection']==selection
    assert not any(f.key=='purchase_cost' for f in p.facts)


def test_multiple_offers_preserved_without_picking_lowest_and_range_ignored():
    p=parse_html('https://item.jd.com/123.html',listing([{'price':'12','priceCurrency':'CNY'},{'price':'19','priceCurrency':'CNY'}],sku='123'))
    assert len(p.price_quotes)==2 and all(q['selection']=='ambiguous_offer' for q in p.price_quotes)
    assert not p.facts
    p=parse_html('https://item.jd.com/123.html',listing({'@type':'AggregateOffer','price':'12','lowPrice':'9','priceCurrency':'CNY'},sku='123'))
    assert not p.facts and not p.price_quotes


def test_valid_until_date_includes_end_of_day():
    q=dict(selection='single_offer',valid_until='2030-01-01')
    assert validity(q,datetime(2030,1,1,20,tzinfo=timezone.utc))=='single_offer'
    assert validity(q,datetime(2030,1,2,tzinfo=timezone.utc))=='expired'


def test_structured_offer_cannot_override_different_jd_sku():
    p=parse_html('https://item.jd.com/123.html',listing({'price':'12','priceCurrency':'CNY'},sku='456'))
    assert p.status=='metadata_only' and not p.facts and not p.price_quotes


def test_media_uses_test_section_not_advertised_or_competitor_values():
    p=parse_html('https://www.soundguys.com/sony-wh-1000xm5-review-123/',article(extra='<p>We used a pre-production unit.</p>'))
    assert p.status=='parsed'
    assert {f.key:f.value['value'] for f in p.facts}=={'battery_runtime_anc_on':754,'battery_runtime_anc_off':1506}
    assert all(next(a for a in f.conditions if a['key']=='sample_status')['value']['value']=='pre-production sample' for f in p.facts)
    assert all(f.value['unit']=='min' for f in p.facts)
    bad=article().replace(b'Our standard battery test yielded a result of',b'The manufacturer advertised')
    # The explicit ANC-off test statement remains, but the advertised ANC-on value is excluded.
    assert 'battery_runtime_anc_on' not in {f.key for f in parse_html('https://www.soundguys.com/sony-wh-1000xm5-review-123/',bad).facts}


def test_media_catalogue_does_not_mislabel_specs_or_affiliate_price_as_measurement():
    p=parse_html('https://www.soundguys.com/product/sony-wh-1000xm5/',listing({'price':'123','priceCurrency':'USD'},additionalProperty={'name':'battery','value':999,'unitText':'h'}))
    assert not p.facts and not p.price_quotes


def test_media_discovery_uses_live_catalogue_and_exact_whole_slug():
    calls=[]
    def fetch(url,force=False):
        calls.append(url)
        if url==CATALOG:raw=b'<sitemapindex><sitemap><loc>https://www.soundguys.com/sitemap-products.xml?page=1</loc></sitemap></sitemapindex>'
        elif 'sitemap-products.xml' in url:raw=b'<urlset><url><loc>https://www.soundguys.com/product/case-for-sony-wh-1000xm5/</loc></url><url><loc>https://www.soundguys.com/product/sony-wh-1000xm5/</loc></url></urlset>'
        else:raw=b'<a href="/sony-wh-1000xm4-review-999/">Rival</a><a href="/sony-wh-1000xm5-review-123/">Full review</a>'
        return raw,'abc','indexes/abc.bin'
    result=MediaDiscovery(fetch).discover(identify('Sony WH-1000XM5'))
    assert result.status=='found' and result.candidates==['https://www.soundguys.com/sony-wh-1000xm5-review-123/']
    assert result.index_url==CATALOG and result.index_sha256=='abc'
    assert [s['url'] for s in result.steps]==calls and all(s['snapshot_sha256']=='abc' for s in result.steps)
    assert len(calls)==3
    assert MediaDiscovery(fetch).discover(identify('iPhone 17 Pro')).status=='unsupported_family'
def test_apple_store_chooses_full_price_for_exact_china_variant():
    import gzip
    import json
    from dynamic_backend.apple_store_price import decode_price_page, full_prices
    from dynamic_backend.identification import identify

    payload = {"currency": "CNY", "area": "shop", "category": "iphone_17", "products": [
        {"partNumber": "MG714CH/A", "name": "iPhone 17 256GB Sage",
         "price": {"fullPrice": 6799, "monthlyPrice": 284}},
        {"partNumber": "MG724CH/A", "name": "iPhone 17 512GB Black", "price": {"fullPrice": 8799}},
        {"partNumber": "MG999CH/A", "name": "iPhone 17 Pro 256GB Black", "price": {"fullPrice": 8999}},
    ]}
    html = decode_price_page(gzip.compress(json.dumps(payload).encode()))
    quotes = full_prices(html, identify("iPhone 17 256GB"), "https://www.apple.com.cn/shop/buy-iphone/iphone-17")
    assert [q["amount"] for q in quotes] == ["6799"]
    assert quotes[0]["quote_kind"] == "official_store"
    assert quotes[0]["configuration"].startswith("256GB")
