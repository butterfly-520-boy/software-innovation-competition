import json
import pytest

from dynamic_backend.sources import parse_html, external_id, normalize_url, SourceCollector, PublicTransport, SourceFailure, policy


def page(name='New Camera Z900',sku='987654321',weight=417,**updates):
    node={'@context':'https://schema.org','@type':'Product','name':name,'sku':sku,'category':'camera',
          'brand':{'name':'Example Brand'},'weight':weight if isinstance(weight,dict) else {'value':weight,'unitCode':'GRM'},
          'offers':{'@type':'Offer','price':'2399.00','priceCurrency':'CNY'}}
    node.update(updates)
    return ('<html><h1>'+name+'</h1><script type="application/ld+json">'+json.dumps(node)+'</script></html>').encode()


@pytest.mark.parametrize('sku',['987654321','700000000001','8507320951214'])
def test_unknown_skus_use_one_adapter_without_registration(sku):
    url='https://item.jd.com/'+sku+'.html'
    parsed=parse_html(url,page(sku=sku))
    assert parsed.external_id==sku
    assert parsed.status=='parsed'
    assert parsed.title=='New Camera Z900'
    assert {f.key for f in parsed.facts}=={'carry_weight','purchase_cost'}


def test_different_categories_and_unit_normalization():
    parsed=parse_html('https://item.jd.com/123.html',page(sku='123',category='graphics_card',weight={'value':1.234,'unitCode':'KGM'}))
    assert parsed.category=='graphics_card'
    assert parsed.facts[0].value=={'kind':'number','value':1234.,'unit':'g'}
    assert normalize_url('http://item.jd.com/123.html?utm_source=x&sku=blue#reviews')=='https://item.jd.com/123.html?sku=blue'


def test_multi_variant_and_price_range_are_not_silently_selected():
    raw=page()+page('Another Camera',sku='other')
    parsed=parse_html('https://item.jd.com/123.html',raw)
    assert parsed.status=='metadata_only' and not parsed.facts
    raw=page(sku='123',offers={'@type':'AggregateOffer','lowPrice':'1','highPrice':'9','priceCurrency':'CNY'})
    assert not any(f.key=='purchase_cost' for f in parse_html('https://item.jd.com/123.html',raw).facts)


def test_source_states_and_host_boundaries():
    assert policy('item.jd.com')==('jd','retailer')
    assert policy('3.cn')==('jd','retailer')
    assert policy('jd.com.attacker.example') is None
    called=[]
    collector=SourceCollector(lambda url: called.append(url))
    assert collector.collect('http://127.0.0.1/private').status=='unsupported_source'
    assert collector.collect('https://unknown.example/item/1').status=='unsupported_source'
    assert not called
    assert parse_html('https://item.jd.com/1.html',b'<title>Just a moment</title><script src="https://challenges.cloudflare.com/turnstile/v0/api.js"></script>').status=='requires_verification'
    assert parse_html('https://item.jd.com/1.html','<title>京东登录</title>'.encode()).status=='requires_authorization'
    assert parse_html('https://item.jd.com/1.html',b'<html>empty</html>').status=='missing_data'


def test_public_dns_is_pinned_and_private_answers_rejected(monkeypatch):
    import socket
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))])
    with pytest.raises(SourceFailure) as exc: PublicTransport()('https://item.jd.com/1.html')
    assert exc.value.status=='invalid_url'


def test_brand_specs_parse_unregistered_model_and_preserve_variant_ambiguity():
    raw='<h1>iPhone Future Ultra - 技术规格</h1><p>重量： 203 克</p><p>厚度： 8.72 毫米</p>'.encode()
    parsed=parse_html('https://support.apple.com/zh-cn/999999',raw)
    assert parsed.title=='iPhone Future Ultra'
    assert {f.key:f.value['value'] for f in parsed.facts}=={'carry_weight':203.,'thickness':8.72}
    parsed=parse_html('https://support.apple.com/zh-cn/999999',raw+'<p>重量： 205 克</p>'.encode())
    assert not any(f.key=='carry_weight' for f in parsed.facts)


def test_opaque_jd_url_uses_page_main_sku_not_recommendations():
    raw=b'''<title>Example camera product</title><script>
    var pageConfig = {
      product: {
        modules: ['detail'],
        skuid: 765432123,
        cat: [652,654,5012],
      }
    };
    var recommendation = {skuid: 999999999};
    </script>'''
    parsed=parse_html('https://item.jd.com/product/OpaqueNewListing.html',raw)
    assert parsed.external_id=='765432123'
    assert parsed.category=='jd_category_5012'
    assert parsed.status=='metadata_only' and not parsed.facts
    mismatch=parse_html('https://item.jd.com/123456789.html',raw)
    assert mismatch.status=='metadata_only' and not mismatch.facts


def test_jd_generic_site_page_is_not_a_product_title():
    raw='<title>京东(JD.COM)-正品低价、品质保障、配送及时、轻松购物！</title>'.encode()
    parsed=parse_html('https://item.jd.com/100015420429.html',raw)
    assert parsed.status=='missing_data'
    assert parsed.title is None and not parsed.facts


def test_jd_short_link_is_resolved_to_an_unregistered_mobile_product():
    def transport(url):
        assert url=='https://3.cn/ExampleShort'
        return page(sku='987654321'),'https://item.m.jd.com/product/987654321.html'
    parsed=SourceCollector(transport).collect('https://3.cn/ExampleShort')
    assert parsed.platform=='jd' and parsed.external_id=='987654321'
    assert parsed.status=='parsed'


def test_transient_network_error_retries_once_but_verification_does_not():
    count=[]
    def transport(url):
        count.append(url)
        if len(count)==1:raise OSError('temporary reset')
        return page(sku='123'),url
    assert SourceCollector(transport).collect('https://item.jd.com/123.html').status=='parsed'
    assert len(count)==2
    count.clear()
    def blocked(url):count.append(url);raise SourceFailure('requires_verification','stop')
    assert SourceCollector(blocked).collect('https://item.jd.com/123.html').status=='requires_verification'
    assert len(count)==1


def test_default_server_does_not_import_fixed_catalogue_or_sqlite_pilot():
    import subprocess,sys
    from pathlib import Path
    code="import server, sys; assert 'real_sources' not in sys.modules; assert 'real_api' not in sys.modules; print('dynamic-only source imports')"
    result=subprocess.run([sys.executable,'-c',code],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_missing_service_configuration_has_explicit_unready_health(monkeypatch):
    from fastapi.testclient import TestClient
    from mock_api import create_app
    import dynamic_backend.api as api
    def missing(): raise ValueError('not configured')
    monkeypatch.setattr(api,'Backend',missing)
    with TestClient(create_app()) as client:
        response=client.get('/v1/live/health')
        assert response.status_code==503
        assert response.json()['data']=={'ready':False,'mysql':False,'redis':False,'schema_ready':False}
