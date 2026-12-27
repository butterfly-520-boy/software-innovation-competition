import json
from copy import deepcopy
from dynamic_backend.comparison import build_comparison
from dynamic_backend.identification import identify
from dynamic_backend.sources import Fact

def evidence(eid,pid,value,unit='g',kind='manufacturer_spec',extra=()):
    return dict(evidence_id=eid,version=1,product_id=pid,metric_id='carry_weight' if kind=='manufacturer_spec' else 'battery_runtime_socpk_5',value=dict(kind='number',value=value,unit=unit),evidence_type=kind,
        source=dict(kind='web',source_id='doc_'+eid),conditions=[dict(key=k,label=k,value=dict(kind='text',value=v)) for k,v in extra])

def run(rows):
    task=dict(task_id='task_audit',run_id='run_audit',revision=1,constraints_json={})
    alts=[dict(alternative_id='alt_'+p,label=p,items=[dict(product_id=p,quantity=1)]) for p in ('product_one','product_two')]
    profiles={p:identify('Apple iPhone 17 Pro') for p in ('product_one','product_two')}
    facts={r['evidence_id']:Fact(r['metric_id'],'测试指标',r['value'],'controlled fixture') for r in rows}
    audit={};result=build_comparison(task,alts,[(r,'测试指标') for r in rows],[],profiles,[],facts,audit)
    return result,audit

def test_ram_and_storage_have_distinct_rows_and_independent_source_links():
    rows = [
        dict(evidence('ev_ram','product_one',1), metric_id='ram_gb', value=dict(kind='text',value='12')),
        dict(evidence('ev_disk','product_one',1), metric_id='storage_gb', value=dict(kind='text',value='256')),
        dict(evidence('ev_conflicting_ram','product_two',1), metric_id='ram_gb', value=dict(kind='text',value='8')),
        dict(evidence('ev_conflicting_ram_2','product_two',1), metric_id='ram_gb', value=dict(kind='text',value='12')),
    ]
    result,_=run(rows)
    matrix=next(b for b in result['blocks'] if b['type']=='capability_matrix')
    specs={row['capability_id']:row['cells'] for row in matrix['rows']}
    assert specs['ram_gb'][0]['value']['value']=='12'
    assert specs['ram_gb'][0]['basis']['refs']==[{'evidence_id':'ev_ram','version':1}]
    assert specs['ram_gb'][1]['value']['kind']=='missing'
    assert specs['storage_gb'][0]['value']['value']=='256'
    assert specs['storage_gb'][1]['value']['kind']=='missing'

def test_equivalent_units_do_not_create_fake_conflicts():
    result,a=run([evidence('ev_one','product_one',.2,'kg'),evidence('ev_two','product_one',200.),evidence('ev_three','product_two',231.)])
    assert len(a['groups'])==1 and a['groups'][0]['status']=='comparable'
    metric=next(b for b in result['blocks'] if b['type']=='metric_comparison')
    assert metric['unit']=='g' and metric['data'][0]['value']['value']==200
    assert metric['data'][0]['basis']['kind']=='calculation'

def test_conflicts_preserve_both_original_references_even_when_chart_is_missing():
    _,a=run([evidence('ev_one','product_one',200.),evidence('ev_two','product_one',205.),evidence('ev_three','product_two',231.)])
    group=a['groups'][0];assert group['status']=='conflict'
    assert {r['evidence_ref']['evidence_id'] for r in group['records']}=={'ev_one','ev_two','ev_three'}
    assert group['conflicting_alternative_ids']==['alt_product_one']

def test_system_versions_and_dataset_versions_are_separate_contexts():
    base=[('publisher','极客湾'),('test_protocol','battery 5.0')]
    rows=[evidence('ev_one','product_one',439.,'min','media_report',base+[('system_version','iOS 26.5'),('dataset_version','v1')]),
          evidence('ev_two','product_one',445.,'min','media_report',base+[('system_version','iOS 27'),('dataset_version','v2')]),
          evidence('ev_three','product_two',534.,'min','media_report',base+[('system_version','iOS 26.5'),('dataset_version','v1')])]
    result,a=run(rows)
    assert len(a['groups'])==2 and not any(g['status']=='conflict' for g in a['groups'])
    assert len([b for b in result['blocks'] if b['type']=='metric_comparison'])==2
    assert any(g['missing_alternative_ids']==['alt_product_two'] for g in a['groups'])
    assert a['automatic_agent'] is False and all(not action['automatic'] for action in a['actions'])

def test_different_prices_without_checkout_conditions_are_not_called_verified_conflicts():
    rows=[evidence('ev_one','product_one',1),evidence('ev_two','product_one',1),evidence('ev_three','product_two',1)]
    for r,amount in zip(rows,['5999.00','6099.00','6999.00']):
        r.update(metric_id='purchase_cost',evidence_type='retailer_listing',value=dict(kind='money',amount=amount,currency='CNY'))
    _,audit=run(rows)
    assert audit['groups'][0]['status']=='reference_only'
    assert not audit['groups'][0]['conflicting_alternative_ids']
    assert len(audit['groups'][0]['records'])==3
