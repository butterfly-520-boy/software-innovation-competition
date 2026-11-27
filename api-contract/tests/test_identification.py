import pytest
from dynamic_backend.identification import identify,match_identity,metric_applicable,display_label
from dynamic_backend.sources import Fact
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
