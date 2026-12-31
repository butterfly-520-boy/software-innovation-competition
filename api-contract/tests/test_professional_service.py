"""Authenticated-route and real storage regression tests using small controlled HTML, not benchmark data."""
import os
from uuid import uuid4

import pytest
from dynamic_backend.sources import SourceCollector,SourceFailure
from dynamic_backend.worker import run_once
from test_dynamic_backend import system, call, GUEST
from test_dynamic_sources import page
from test_independent_labs import watch, WATCH

pytestmark=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL/Redis')
L42='https://item.jd.com/34000042.html'
L46='https://item.jd.com/34000046.html'


def test_sample_configuration_and_guest_revalidation_do_not_leak(system):
    client,b,_=system
    visited=[]
    blocked=set()
    def transport(url):
        visited.append(url)
        if url in blocked:raise SourceFailure('unavailable','source unavailable')
        if url==WATCH:return watch().encode(),url
        if url not in {L42,L46}:raise SourceFailure('unavailable','not in controlled fixture')
        size='42' if url==L42 else '46'
        return page(f'Apple Watch Series 10 {size}mm GPS 国行',sku=url.split('/')[-1].split('.')[0],
                    brand={'name':'Apple'},category='watch'),url
    b.collector=SourceCollector(transport)
    def run(links,owner):
        inputs=[{'kind':'link','entry':'share','payload':{'url':u}} for u in links]
        task=call(client,'POST','/tasks',{'inputs':inputs},key=uuid4().hex,guest=owner)
        assert task.status_code==201,task.text
        path='/tasks/'+task.json()['data']['task_id']
        for _ in range(10):
            run_once(b);status=call(client,'GET',path,guest=owner).json()['data']
            if status['active_run']['state']=='succeeded':break
        assert status['active_run']['state']=='succeeded',status
        result=call(client,'GET',path+'/results/'+status['latest_result_id'],guest=owner).json()['data']
        reviews=call(client,'GET',path+'/reviews',guest=owner).json()['data']['measurements']
        attempts=call(client,'GET',path+'/discovery',guest=owner).json()['data']
        return result,reviews,[a['details'] for a in attempts if a['details']['provider']=='guest_public_review_index']
    result,review,_=run([L42,L46,WATCH],GUEST)
    alts={alt['label']:alt['items'][0]['product_id'] for alt in result['alternatives']}
    assert len(alts)==2
    p42=next(pid for label,pid in alts.items() if '42' in label)
    assert len(review)==3 and all(row['target_product_ids']==[p42] for row in review)
    assert {r['evidence']['metric_id'] for r in review}=={'chargerlab_charge_50','chargerlab_charge_80','chargerlab_charge_full'}
    visited.clear()
    _,review,attempt=run([L42],GUEST)
    assert len(review)==3 and WATCH in visited and attempt[0]['status']=='found'
    visited.clear()
    _,review,attempt=run([L42],'guest_'+uuid4().hex)
    assert not review and not attempt and WATCH not in visited
    visited.clear();blocked.add(WATCH)
    _,review,attempt=run([L42],GUEST)
    assert not review and WATCH in visited and attempt[0]['status']=='not_found'
