import pytest
import json
from types import SimpleNamespace
from dynamic_backend.identification import capacity_attributes,identify,match_identity,metric_applicable,display_label
from dynamic_backend.iphone_memory import iphone_ram_reference
from dynamic_backend.sources import Fact, parse_source
from dynamic_backend.discovery import OfficialDiscovery


@pytest.mark.parametrize('title,key,category,attrs',[
 ('Apple iPhone 17 Pro 5G手机 256GB 银色','apple:iphone17pro','phone',{'storage_gb':'256'}),
 ('苹果iPhone 17 Pro Max 512G 国行','apple:iphone17promax','phone',{'storage_gb':'512','sales_region':'china'}),
 ('AppleiPhone17Pro256GB','apple:iphone17pro','phone',{'storage_gb':'256'}),
 ('苹果17ProMax256GB','apple:iphone17promax','phone',{'storage_gb':'256'}),
 ('索尼A7M4单机身','sony:ilce7m4','camera',{'bundle':'body_only'}),
 ('Sony Alpha 7 IV (ILCE-7M4/A7M4) 单机身','sony:ilce7m4','camera',{'bundle':'body_only'}),
 ('Sony A7IV 单机身','sony:ilce7m4','camera',{'bundle':'body_only'}),
 ('索尼 WH-1000XM6 头戴耳机','sony:wh1000xm6','headphones',{}),
 ('Sony ILCE-7M4K 套机含镜头','sony:ilce7m4','camera',{'bundle':'lens_kit'}),
])
def test_normalizes_model_and_selected_attributes(title,key,category,attrs):
    p=identify(title)
    assert p.status=='identified' and p.model_key==key and p.category==category
    assert all(p.attributes.get(k)==v for k,v in attrs.items())


def test_conflicting_or_incomplete_identity_does_not_guess():
    assert identify('iPhone 17 Pro 与 iPhone 17 Pro Max').status=='ambiguous'
    assert identify('适用苹果iPhone 17 Pro手机壳').category=='accessory'
    assert identify('Sony 全新耳机').status=='unresolved'
    assert identify('iPhone 17 Pro 256GB/512GB').attributes['storage_status']=='ambiguous'
    assert identify('iPhone17ProPlus256GB').status=='unresolved'
    assert identify('iPhone17Pro/ProMax256GB').status=='ambiguous'
    assert identify('iPhone 17 Pro A1234/A2345').attributes['model_number_status']=='ambiguous'

@pytest.mark.parametrize('title,expected', [
    ('小米17 12GB+256GB 5G手机', {'ram_gb': '12', 'storage_gb': '256'}),
    ('小米17 16＋1TB，支持8GB内存扩展', {'ram_gb': '16', 'storage_gb': '1024'}),
    ('运行内存：12GB，机身存储：512GB', {'ram_gb': '12', 'storage_gb': '512'}),
    ('12GB运行内存 + 256GB机身存储', {'ram_gb': '12', 'storage_gb': '256'}),
    ('iPhone 16 Pro 5G手机 128GB', {'storage_gb': '128'}),
    ('小米17 12GB+256GB / 16GB+512GB', {'ram_status': 'ambiguous', 'storage_status': 'ambiguous'}),
])
def test_memory_and_storage_are_independent(title, expected):
    assert capacity_attributes(title) == expected


def test_explicit_listing_properties_become_capacity_evidence():
    html = b'''<script type="application/ld+json">
    {"@type":"Product","name":"Xiaomi 17","sku":"120001",
     "additionalProperty":[{"name":"RAM","value":"12GB"},{"name":"ROM","value":512,"unitText":"GB"},
     {"name":"Memory extension","value":"8GB"}]}</script>'''
    parsed = parse_source("https://item.jd.com/120001.html", html)
    assert {fact.key: fact.value["value"] for fact in parsed.facts} == {"ram_gb": "12", "storage_gb": "512"}


def test_ifixit_ram_uses_exact_model_and_ignores_multiple_configurations():
    def fetch(title, text):
        return lambda url, **kw: SimpleNamespace(url=url, collected_at="2026-12-01T00:00:00Z",
            raw=json.dumps({"title":title,"namespace":"CATEGORY","contents_raw":text}).encode())

    target = identify("iPhone 17 Pro 256GB")
    source = iphone_ram_reference(target, fetch("iPhone 17 Pro", "***RAM***: 12 GB LPDDR5X\n***Storage***: 256 GB"))
    assert [(fact.key, fact.value['value']) for fact in source.facts] == [('ram_gb','12')]
    assert iphone_ram_reference(target, fetch("iPhone 17 Pro Max", "***RAM***: 12 GB")) is None
    assert iphone_ram_reference(target, fetch("iPhone 17 Pro", "***RAM***: 12 GB / 16 GB")) is None


def test_generation_capacity_and_region_conflicts_rejected():
    p=identify('Apple iPhone 17 Pro 256GB 国行')
    for text in ['Apple iPhone 17 Pro Max 256GB 国行','Apple iPhone 17 Pro 512GB 国行','Apple iPhone 17 Pro 256GB 美版']:
        assert match_identity(p,identify(text))[0]=='rejected'
    official=identify('iPhone 17 Pro',brand='Apple',source_kind='manufacturer')
    assert match_identity(p,official)[0]=='model_reference'
    assert match_identity(identify('Apple iPhone 17 Pro A1234'),identify('Apple iPhone 17 Pro A2345'))[0]=='rejected'


def test_display_labels_distinguish_capacity_and_buying_scope():
    a=display_label(identify('Apple iPhone 17 Pro 256GB'),'raw')
    b=display_label(identify('Apple iPhone 17 Pro 512GB'),'raw')
    assert a!=b and '256GB' in a and '512GB' in b
    assert '含镜头套装' in display_label(identify('Sony ILCE-7M4 套机含镜头'),'raw')


def test_camera_body_reference_is_not_kit_total():
    target=identify('Sony ILCE-7M4 套机含镜头')
    official=identify('ILCE-7M4',brand='Sony',source_kind='manufacturer')
    assert match_identity(target,official)[0]=='model_reference'
    assert metric_applicable(target,Fact('carry_weight','weight',{},''))[0] is False


def test_discovery_reads_new_model_links_from_index_not_a_product_list():
    html='<a href="/999777">请参阅 iPhone 23 Pro 的技术规格</a><a href="/999778">请参阅 iPhone 23 Pro Max 的技术规格</a>'.encode()
    d=OfficialDiscovery(lambda root:(html,'a'*64,'official-indexes/test.bin'))
    found=d.discover(identify('Apple iPhone 23 Pro 256GB'))
    assert found.candidates==['https://support.apple.com/zh-cn/999777']
    assert found.index_sha256=='a'*64
    assert d.discover(identify('Sony 不明确耳机')).status=='identity_unresolved'


def test_sony_discovery_uses_model_link_and_does_not_follow_other_models():
    html=b'<a href="/electronics/support/e-mount-body-ilce-7-series/ilce-7m4">ILCE-7M4</a><a href="/electronics/support/e-mount-body-ilce-7-series/ilce-7m5">ILCE-7M5</a>'
    d=OfficialDiscovery(lambda root:(html,'a'*64,'index'))
    found=d.discover(identify('Sony A7M4 单机身'))
    assert found.candidates==['https://www.sony.com/electronics/support/e-mount-body-ilce-7-series/ilce-7m4/specifications']
