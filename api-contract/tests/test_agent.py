"""Controlled-model regressions. Live Ollama verification is a separate artifact."""
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace
import pytest
from sqlalchemy import update
from test_dynamic_backend import system,call,create,finish,GUEST
from dynamic_backend.repository import digest,utcnow,stamp
from dynamic_backend.agent import AgentExecutor,Halt
from dynamic_backend.agent_store import AgentStore
from dynamic_backend.agent_model import AgentModel,ModelFailure
from dynamic_backend.agent_worker import run_once
from dynamic_backend.contracts import AgentReport,agent_public
from dynamic_backend import schema as s
from dynamic_backend.worker import run_once as analysis_once

pytestmark=pytest.mark.skipif(os.environ.get('RUN_SERVICE_TESTS')!='1',reason='Requires project MySQL and Redis')
MODEL=dict(ready=True,provider='ollama',model='controlled-test-model',inference_location='local_pc')


class ScriptedModel:
    provider='ollama'
    def __init__(self,steps):self.steps=iter(steps)
    def decide(self,messages,tools,timeout):
        action=next(self.steps)
        if callable(action):action=action()
        if isinstance(action,Exception):raise action
        name,args=action
        return name,args,dict(role='assistant',content='',tool_calls=[dict(function=dict(name=name,arguments=args))]),None,dict(input_tokens=10,output_tokens=3)


@pytest.fixture(autouse=True)
def available_model():
    with patch('dynamic_backend.api.AgentModel.status',return_value=MODEL):yield


def ready(system,limits=None):
    client,b,_=system;task,_=create(client);task=finish(client,b,task)
    body=dict(result_id=task['latest_result_id'])
    if limits:body['limits']=limits
    r=call(client,'POST',f'/tasks/{task["task_id"]}/agents',body,'agent-create')
    assert r.status_code==201,r.text
    return task,r.json()['data']


def latest(system,task):return call(system[0],'GET',f'/tasks/{task["task_id"]}/agents/latest').json()['data']


def test_full_model_tool_loop_and_ownership(system):
    client,b,_=system;task,job=ready(system)
    assert call(client,'POST',f'/tasks/{task["task_id"]}/agents',dict(result_id=task['latest_result_id']),'agent-create').json()['data']['job_id']==job['job_id']
    assert call(client,'POST',f'/tasks/{task["task_id"]}/agents',dict(result_id=task['latest_result_id']),'other').status_code==409
    assert run_once(b,ScriptedModel([('inspect_evidence',{}),('finish',{'reason':'no_progress'})]))
    report=latest(system,task);AgentReport.model_validate(report)
    assert report['state']=='completed' and report['usage']['model_calls']==2 and report['usage']['input_tokens']==20
    assert [e['tool'] for e in report['events']]==['inspect_evidence','finish']
    assert 'candidates' not in report and 'executed' not in report
    assert call(client,'GET',f'/tasks/{task["task_id"]}/agents/{job["job_id"]}',guest='another_guest_12345678901234567890').status_code==404
    assert call(client,'POST',f'/tasks/{task["task_id"]}/agents/{job["job_id"]}/cancel',{},guest='another_guest_12345678901234567890').status_code==404


def test_missing_model_rejected_not_mocked(system):
    client,b,_=system;task,_=create(client);task=finish(client,b,task)
    with patch('dynamic_backend.api.AgentModel.status',return_value={**MODEL,'ready':False}):
        r=call(client,'POST',f'/tasks/{task["task_id"]}/agents',dict(result_id=task['latest_result_id']),'a')
    assert r.status_code==503 and r.json()['error']['code']=='AGENT_MODEL_UNAVAILABLE'


@pytest.mark.parametrize('action',[
    ('run_shell',{'command':'anything'}),('add_discovered_source',{'url':'http://127.0.0.1/private'}),
    ('add_discovered_source',{'candidate_id':'made_up'}),('discover_official_sources',{'product_id':'private_product'}),
    ModelFailure('controlled model failure')])
def test_invalid_actions_fail_closed(system,action):
    _,b,calls=system;task,_=ready(system);before=len(calls)
    run_once(b,ScriptedModel([action]));report=latest(system,task)
    assert report['state']=='failed' and len(calls)==before and report['usage']['analysis_updates']==0


def test_budget_and_duplicate_stop(system):
    _,b,_=system;task,_=ready(system,dict(model_calls=1))
    run_once(b,ScriptedModel([('inspect_evidence',{})]));assert latest(system,task)['state']=='budget_exhausted'
    r=call(system[0],'POST',f'/tasks/{task["task_id"]}/agents',dict(result_id=task['latest_result_id']),'duplicate-test');assert r.status_code==201
    run_once(b,ScriptedModel([('inspect_evidence',{}),('inspect_evidence',{})]))
    assert latest(system,task)['state']=='completed' and len(latest(system,task)['events'])==1


def test_user_input_is_actionable_and_not_a_fabricated_answer(system):
    _,b,_=system;task,_=ready(system)
    run_once(b,ScriptedModel([('request_user_input',{'kind':'screenshot'})]))
    report=latest(system,task)
    assert report['state']=='needs_input' and '截图' in report['requests'][0]
    assert report['current_result_id']==task['latest_result_id']


def test_user_refresh_same_revision_fences_agent(system):
    _,b,_=system;task,_=ready(system)
    def changed():
        b.repo.mutate(digest(GUEST),'user-refresh',task['task_id'],str(task['revision']),dict(reason='refresh'),'refresh')
        return 'refresh_analysis',{}
    run_once(b,ScriptedModel([changed]))
    report=latest(system,task)
    assert report['state']=='superseded' and report['usage']['analysis_updates']==0


def test_cancel_during_model_call_cannot_be_overwritten(system):
    client,b,_=system;task,job=ready(system);started=threading.Event();release=threading.Event()
    def pending():started.set();assert release.wait(10);return 'refresh_analysis',{}
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(run_once,b,ScriptedModel([pending]))
        assert started.wait(10)
        stopped=call(client,'POST',f'/tasks/{task["task_id"]}/agents/{job["job_id"]}/cancel',{})
        release.set();future.result(timeout=15)
    assert stopped.status_code==200 and latest(system,task)['state']=='cancelled'
    assert b.repo.get_task(digest(GUEST),task['task_id'])['active_run']['run_id']==task['active_run']['run_id']


def test_expired_lease_fails_without_repeating_decision(system):
    _,b,_=system;task,job=ready(system);store=AgentStore(b.repo);store.claim()
    with b.repo.engine.begin() as c:c.execute(update(s.agent_job).where(s.agent_job.c.job_id==job['job_id']).values(lease_until=utcnow()-timedelta(seconds=1)))
    assert not run_once(b,ScriptedModel([]))
    assert latest(system,task)['state']=='failed'


def test_official_candidate_adds_source_and_updates_real_result(system):
    client,b,calls=system;task,_=ready(system)
    result=b.repo.get_result(digest(GUEST),task['task_id'],task['latest_result_id']);pid=result['alternatives'][0]['items'][0]['product_id']
    b.discovery=SimpleNamespace(discover=lambda *a,**k:SimpleNamespace(candidates=['https://item.jd.com/987654322.html'],message='Controlled discovery'))
    def add_candidate():
        report=AgentStore(b.repo).get(digest(GUEST),task['task_id'])
        return 'add_discovered_source',dict(candidate_id=next(iter(report['candidates'])))
    stop=threading.Event()
    def worker():
        while not stop.wait(.03):analysis_once(b)
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    try:run_once(b,ScriptedModel([('discover_official_sources',dict(product_id=pid)),add_candidate,('finish',dict(reason='no_progress'))]))
    finally:stop.set();thread.join(5)
    report=latest(system,task)
    assert report['state']=='completed' and report['current_result_id']!=task['latest_result_id']
    assert report['usage']['analysis_updates']==1 and report['usage']['source_reads']==1
    current=b.repo.get_task(digest(GUEST),task['task_id'])
    assert len(current['inputs'])==2 and current['result_is_current']
    assert b.repo.get_audit(digest(GUEST),task['task_id'],task['latest_result_id'])['result_id']==task['latest_result_id']


def test_stale_start_and_limits_validation(system):
    client,b,_=system;task,job=ready(system)
    call(client,'POST',f'/tasks/{task["task_id"]}/agents/{job["job_id"]}/cancel',{})
    assert call(client,'POST',f'/tasks/{task["task_id"]}/agents',dict(result_id='result_old'),'stale').status_code==412
    assert call(client,'POST',f'/tasks/{task["task_id"]}/agents',dict(result_id=task['latest_result_id'],limits=dict(model_calls=1000)),'badlimit').status_code==422


def test_source_budget_prevents_provider_call(system):
    _,b,_=system;task,_=ready(system,dict(source_reads=0))
    result=b.repo.get_result(digest(GUEST),task['task_id'],task['latest_result_id']);pid=result['alternatives'][0]['items'][0]['product_id']
    def forbidden(*a,**k):raise AssertionError('source budget ignored')
    b.discovery=SimpleNamespace(discover=forbidden)
    run_once(b,ScriptedModel([('discover_official_sources',dict(product_id=pid)),('finish',dict(reason='no_progress'))]))
    assert latest(system,task)['state']=='completed' and latest(system,task)['usage']['source_reads']==0


def test_total_deadline_stops_before_a_model_request(system):
    _,b,_=system;task,_=ready(system,dict(seconds=15));store=AgentStore(b.repo);report=store.claim()
    report['started_at']=stamp(utcnow()-timedelta(seconds=20))
    AgentExecutor(b,ScriptedModel([])).run(report)
    assert latest(system,task)['state']=='budget_exhausted' and latest(system,task)['usage']['model_calls']==0


def test_slow_source_cannot_hold_executor_past_deadline(system):
    _,b,_=system;task,_=ready(system);executor=AgentExecutor(b,ScriptedModel([]));report=executor.store.claim();release=threading.Event()
    started=time.monotonic()
    try:
        with pytest.raises(Halt):executor.read_with_deadline(report,time.monotonic()+.03,lambda:release.wait(3))
        assert time.monotonic()-started<2
        assert latest(system,task)['state']=='budget_exhausted'
    finally:release.set()
