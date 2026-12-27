"""Controlled counterexamples for SKU binding, measurement contexts and advice."""
from copy import deepcopy
from datetime import datetime
import json
from types import SimpleNamespace

import pytest

from dynamic_backend.contracts import EvidenceAudit, PurchaseAdvice
from dynamic_backend.identification import identify, listing_identity, match_identity
from dynamic_backend.learning import baseline
from dynamic_backend.ocr_data import apply_review, candidates_from_lines, reviewed_source
from dynamic_backend.purchase_advice import purchase_advice
from dynamic_backend.repository import BackendError
from dynamic_backend.sources import parse_html
from test_evidence_audit import evidence, run


@pytest.mark.parametrize('listing, published, brand, other', [
    ('三星 Galaxy S25+ 12+512GB', 'Galaxy S25 Plus', 'Samsung', 'Samsung Galaxy S25'),
    ('三星 S25 Ultra 12+512GB', 'Galaxy S25 Ultra', '三星', '三星 S25 Edge'),
    ('华为 Mate 70 Pro+ 12+512GB', 'Mate 70 Pro+', 'Huawei', '华为 Mate 70 Pro'),
    ('华为 Pura80 Ultra 12+512GB', 'Pura 80 Ultra', 'Huawei', '华为 Pura 80'),
    ('荣耀Magic7 Pro 12+512GB', 'Magic 7 Pro', 'Honor', '荣耀 Magic7'),
    ('OPPO Find X8 Ultra 12+512GB', 'Find X8 Ultra', 'OPPO', 'OPPO Find X8 Pro'),
    ('vivo X200 Pro mini 12+512GB', 'X200 Pro Mini', 'vivo', 'vivo X200 Pro'),
    ('一加 13T 12+512GB', '13T', 'OnePlus', 'OnePlus 13'),
    ('谷歌 Pixel 9 Pro XL 12+512GB', 'Pixel 9 Pro XL', 'Google', 'Google Pixel 9 Pro'),
    ('红米 Note 14 Pro+ 12+512GB', 'Note 14 Pro+', 'Redmi', '红米 Note 14 Pro'),
])
def test_android_family_matching_keeps_variant_suffixes(listing, published, brand, other):
    product = identify(listing)
    sample = identify(published, brand=brand, source_kind='media')
    assert product.attributes == {'ram_gb':'12', 'storage_gb':'512'}
    assert match_identity(product, sample)[0] == 'model_reference'
    assert match_identity(product, identify(other))[0] == 'rejected'


def test_marketing_and_model_suffixes_are_not_ram_or_disk():
    assert identify('Samsung Galaxy S25+ 512GB').attributes == {'storage_gb':'512'}
    assert identify('一加 13T 送200GB云空间 5G+256GB').attributes == {'storage_gb':'256'}
    assert identify('华为 Mate 70 Pro 典藏版').status != 'identified'
    assert identify('苹果 iPhone 17 Pro 256/512GB').attributes == {'storage_status':'ambiguous'}


def listing(title, offer_sku='100001', storage=256, amount='3599.99'):
    node = {'@type':'Product', 'name':title, 'category':'phone',
            'offers':{'sku':offer_sku, 'price':amount, 'priceCurrency':'CNY'},
            'additionalProperty':[{'name':'ROM','value':storage,'unitText':'GB'},
                                  {'name':'RAM','value':12,'unitText':'GB'}]}
    html = '<script type="application/ld+json">'+json.dumps(node)+'</script>'
    return parse_html('https://item.jd.com/100001.html', html.encode())


def test_offer_must_match_jd_url_even_without_product_sku():
    source = listing('Samsung Galaxy S25 Ultra', offer_sku='100002')
    quote, = source.price_quotes
    assert quote['listing_sku']=='100001' and quote['selection']=='sku_mismatch'
    assert all(f.key!='purchase_cost' for f in source.facts)
    assert not listing('小米 17', amount='0').price_quotes


def test_capacity_property_limits_store_lookup_and_quote_scope():
    source = listing('小米 17')
    assert listing_identity(source).attributes == {'ram_gb':'12', 'storage_gb':'256'}
    quote, = source.price_quotes
    assert quote['amount']=='3599.99' and quote['configuration']=='12GB+256GB · 公开标价'
    cost, = [f for f in source.facts if f.key=='purchase_cost']
    terms = {row['key']:row['value']['value'] for row in cost.conditions}
    assert terms['storage_gb']=='256' and terms['ram_gb']=='12'
    conflict = listing('小米 17 512GB')
    assert listing_identity(conflict).attributes['storage_status']=='ambiguous'
    assert conflict.price_quotes[0]['selection']=='ambiguous_offer'
    assert all(f.key!='purchase_cost' for f in conflict.facts)


def test_ocr_offer_cannot_silently_bind_to_another_ram_option():
    line = dict(line_id='line_title', text='小米 17 12GB+256GB', bbox=[0,0,.8,.1], confidence=.99)
    _, suggested, _, _ = candidates_from_lines([line])
    assert '12GB+256GB' in suggested
    report = dict(lines=[line], revision=1, model_version='controlled', preview_sha256='0'*64)
    body = dict(expected_ocr_revision=1, model_text=suggested, amount='3599.99',
                currency='CNY', price_kind='member')
    with pytest.raises(BackendError, match='不一致'):
        apply_review(report, body, identify('小米 17 16GB+256GB'))
    with pytest.raises(BackendError, match='一种'):
        apply_review(report, dict(body,model_text='小米 17 12GB+256GB / 16GB+512GB'))
    reviewed = apply_review(report, body, identify('小米 17 12GB+256GB'))
    asset = dict(asset_id='asset_shot', sha256='0'*64, storage_key='fake', created_at=datetime(2026,1,1))
    source = reviewed_source(reviewed, asset)
    assert source.price_quotes[0]['configuration']=='12GB+256GB · 图中会员价'
    assert not source.price_quotes[0]['checkout_verified']


def test_different_price_terms_or_memory_split_result_audit_and_rule():
    def quoted(pid, eid, disk, kind):
        extra = [('product_category','phone'), ('storage_gb',disk), ('price_kind',kind),
                 ('seller','来源未提供')]
        row = evidence(eid,pid,1,kind='retailer_listing',extra=extra)
        return dict(row,metric_id='purchase_cost',value=dict(kind='money',amount='100.00',currency='CNY'))

    rows = [quoted('product_one','ev_a','256','图中标价'), quoted('product_two','ev_b','512','图中标价'),
            quoted('product_two','ev_c','512','图中会员价')]
    result, audit = run(rows)
    assert len(audit['groups'])==3 and all(g['status']=='missing' for g in audit['groups'])
    assert all({'销售方','运行内存'} <= set(g['missing_conditions']) for g in audit['groups'])
    assert {g['title'] for g in audit['groups']}=={'图中标价 · 256GB','图中标价 · 512GB','图中会员价 · 512GB'}
    assert len([b for b in result['blocks'] if b.get('metric_id')=='purchase_cost'])==3
    feature = dict(category='phone',metric_id='purchase_cost',unit='CNY',evidence_type='retailer_listing')
    left = dict(feature, conditions={'storage_gb':'256'})
    right = dict(feature, conditions={'storage_gb':'512'})
    assert baseline(dict(left=left,right=right))['label']=='not_comparable'


def test_each_measurement_gets_its_own_title_comparability_and_shared_context():
    rows = [evidence('ev_x','product_one',230,extra=[('configuration_scope','裸机')]),
            evidence('ev_a','product_one',260,extra=[('configuration_scope','含壳'),('snapshot_sha256','a')]),
            evidence('ev_b','product_two',280,extra=[('configuration_scope','含壳'),('snapshot_sha256','b')])]
    _, audit = run(rows)
    by_scope = {g['conditions']['configuration_scope']:g for g in audit['groups']}
    assert by_scope['裸机']['status']=='missing' and by_scope['含壳']['status']=='comparable'
    assert 'snapshot_sha256' not in by_scope['含壳']['conditions']
    EvidenceAudit.model_validate(audit)


def advice(rows, focus, model=None):
    result, audit = run(rows)
    repo=SimpleNamespace(get_task=lambda *_:dict(latest_result_id=result['result_id'],result_is_current=True),
                         get_result=lambda *_:result, get_audit=lambda *_:audit)
    return PurchaseAdvice.model_validate(purchase_advice(repo,'guest',result['task_id'],result['result_id'],focus,model))


def laboratory(duration, product, **conditions):
    charging='charger_power_w' in conditions
    protocol='SOCPK original-charger input-energy curve' if charging else 'SOCPK battery-life 5.0'
    terms = dict(publisher='极客湾 SOCPK', test_protocol=protocol, dataset_version='controlled', **conditions)
    row=evidence('ev_'+product,'product_'+product,duration,'min','media_report',terms.items())
    return dict(row,metric_id='charging_duration_full') if charging else row


@pytest.mark.parametrize('field',['ambient_temperature','workload','screen_brightness','measurement_scope'])
def test_published_reference_chart_cannot_recombine_incompatible_conditions(field):
    rows = [laboratory(390,'one',**{field:'A'}), laboratory(400,'two',**{field:'B'})]
    assert len(run(rows)[1]['groups'])==2
    reply = advice(rows,'battery')
    assert not reply.dimensions and reply.status=='insufficient'
    assert reply.next_check.evidence_refs and reply.reason.kind=='conditional'


def test_charging_references_keep_charger_and_system_without_a_winner():
    rows = [laboratory(55,'one',charger_power_w='30',system_version='A'),
            laboratory(45,'two',charger_power_w='65',system_version='B')]
    assert len(run(rows)[1]['groups'])==2
    answer = advice(rows,'charging')
    chart, = answer.dimensions
    assert chart.display_mode=='benchmark' and chart.winner_id is None and not chart.larger_is_better
    assert chart.gap=='10 min' and '65 W' in chart.points[0].context and '30 W' in chart.points[1].context
    assert answer.status=='insufficient' and answer.reason.kind=='conditional'
    assert [r.evidence_id for r in answer.reason.evidence_refs]==['ev_two','ev_one']
    tie = deepcopy(rows)
    tie[1]['value']['value']=55
    assert '相同' in advice(tie,'charging').reason.title


def test_agent_receives_gap_size_but_cannot_invent_discount_in_words():
    def decide(messages, *_):
        assert '差距较小' in messages[1]['content']
        return ('select_purchase_reason', {'reason_id':'r1','rationale':
                '单手使用时先确认握持手感，通勤携带时可以先到店体验两款机器。价格更低可以少花五百元，购买前先核对容量和报价。'},
                None,None,{})
    answer = advice([evidence('ev_a','product_one',199), evidence('ev_b','product_two',204)],'carry',
                    SimpleNamespace(model='controlled',decide=decide))
    assert '199 g' in answer.reason.narrative
    assert '五百' not in answer.reason.narrative and '价格更低' not in answer.reason.narrative
