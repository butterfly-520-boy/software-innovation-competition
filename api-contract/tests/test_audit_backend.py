import os
import pytest
from test_dynamic_backend import system,call,finish
from test_association_backend import configure,compare

pytestmark=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL/Redis')

def test_audit_snapshot_owner_scope_and_old_result_survive_refresh(system):
    client,b,_=system;configure(b)
    task,result=compare(client,b,['https://item.jd.com/10001.html','https://item.jd.com/10002.html'])
    path=f'/tasks/{task["task_id"]}/results/{result["result_id"]}/audit'
    r=call(client,'GET',path);assert r.status_code==200,r.text
    audit=r.json()['data']
    assert audit['result_id']==result['result_id'] and audit['task_revision']==task['revision']
    assert audit['counts']['comparable']>=1 and not audit['automatic_agent']
    assert call(client,'GET',path,guest='other_guest_12345678901234567890').status_code==404
    assert call(client,'GET',path.replace(result['result_id'],'result_wrong')).status_code==404
    changed=call(client,'POST',f'/tasks/{task["task_id"]}/runs',{'reason':'refresh'},'refresh-audit',task['revision'])
    assert changed.status_code==201
    newer=finish(client,b,task)
    assert newer['active_run']['state']=='succeeded'
    assert call(client,'GET',path).json()['data']==audit
    new=call(client,'GET',f'/tasks/{task["task_id"]}/results/{newer["latest_result_id"]}/audit').json()['data']
    assert new['run_id']!=audit['run_id']

def test_rejected_reference_cannot_appear_in_audit_records(system):
    client,b,_=system;configure(b,wrong=True)
    task,result=compare(client,b,['https://item.jd.com/10001.html'])
    audit=call(client,'GET',f'/tasks/{task["task_id"]}/results/{result["result_id"]}/audit').json()['data']
    assert not audit['groups']
    assert audit['actions'][0]['kind']=='add_screenshot'
