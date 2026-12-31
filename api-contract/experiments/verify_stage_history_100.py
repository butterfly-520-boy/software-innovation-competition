"""Recheck retained 0.22/0.23 evidence against current production code without external requests.

Requires the local archived public bytes noted in original stage receipts. This script does
not mutate live databases or reclassify historical unavailable sources as a success.
"""
import argparse
import collections
import decimal
import hashlib
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

API=Path(__file__).resolve().parents[1]
ROOT=API.parent
sys.path.insert(0,str(API))
from dynamic_backend.category_specs import FIELDS
from dynamic_backend.identification import listing_identity
from dynamic_backend.product_html import parse_html
from experiments.replay_independent_labs import replay
from experiments.verify_lab_cold_start import run as cold_replay


def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(p):return json.loads(p.read_text('utf-8-sig'))
def save(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str)+'\n','utf-8')
def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
def blob(c,p):return git('show',f'{c}:{p}')
def route_operations(raw):
    spec=json.loads(raw)
    return {(p,m) for p,ops in spec['paths'].items() for m in ops if m in {'get','post','put','patch','delete','head','options','trace'}}


def refactor(out):
    pre,post,stage='7667da3','f055afd','c4f00fe'
    files={
        'AnalysisScreen.kt':'android/app/src/main/java/com/example/digitalselection/ui/AnalysisScreen.kt',
        'AnalysisCoordinator.kt':'android/app/src/main/java/com/example/digitalselection/ui/AnalysisCoordinator.kt',
        'ShoppingApi.kt':'android/app/src/main/java/com/example/digitalselection/data/ShoppingApi.kt',
        'service.py':'api-contract/dynamic_backend/service.py','repository.py':'api-contract/dynamic_backend/repository.py',
        'sources.py':'api-contract/dynamic_backend/sources.py','mock_api.py':'api-contract/mock_api.py'}
    result={'commits':{c:git('rev-parse',c).decode().strip() for c in (pre,post,stage)},
            'entry_line_counts':{k:[len(blob(c,p).splitlines()) for c in (pre,post,stage)] for k,p in files.items()},
            'refactor_contract_identity':{}}
    for p in ('api-contract/openapi.json','api-contract/openapi.yaml'):
        a,b=blob(pre,p),blob(post,p)
        assert a==b
        result['refactor_contract_identity'][p]={'before_sha256':digest(a),'after_sha256':digest(b),'byte_identical':True}
    a=route_operations(blob(pre,'api-contract/openapi.json'));b=route_operations(blob(post,'api-contract/openapi.json'))
    c=route_operations((API/'openapi.json').read_bytes())
    assert a==b and b <= c
    result['operations']={'before':len(a),'after':len(b),'current':len(c),'new':sorted(c-b)}
    pat=re.compile(rb'\.testTag\("([^"\n]+)"\)')
    original=set(pat.findall(blob(pre,files['AnalysisScreen.kt'])))
    def all_tags(commit):
        names=git('ls-tree','-r','--name-only',commit,'android/app/src/main/java/com/example/digitalselection').decode().splitlines()
        return {x for p in names if p.endswith('.kt') for x in pat.findall(blob(commit,p))}
    assert original<=all_tags(post) and original<=all_tags(stage)
    result['static_tags']={'original':len(original),'missing_refactor':0,'missing_stage_025':0}
    local=ROOT/'output/refactor-022'
    with zipfile.ZipFile(local/'base-021.zip') as z:
        assert z.testzip() is None
        result['original_backup']={'sha256':digest((local/'base-021.zip').read_bytes()),'crc_valid':True,'entries':len(z.namelist())}
    xml=ET.parse(local/'service02.xml').getroot()
    xml=xml[0] if xml.tag=='testsuites' else xml
    result['historical_022_service']={k:xml.attrib.get(k) for k in ('tests','failures','errors','skipped','time')}
    result['scope']='Exact Git objects and original backup/XML; not a re-run of legacy service, tags are static, source line counts do not imply speed.'
    save(out/'refactor-regression.json',result)


def publisher_sources(out):
    base=ROOT/'output/roadmap-023-resume'
    receipt=load(API/'verification/official-category-cohort-023.json')
    rows=[];categories=collections.Counter();keys=set();total=0
    for obs in receipt['observations']:
        if obs['status']!='verified_official_reference':
            rows.append({'name':obs['name'],'status':'historical_unverified','reason':obs.get('reason')})
            continue
        sha=obs['raw_sha256']
        assert re.fullmatch(r'[0-9a-f]{64}',sha)
        raw=(base/'official-cohort-final02/raw'/f'{sha}.bin').read_bytes()
        assert digest(raw)==sha
        item=parse_html(obs['url'],raw);identity=listing_identity(item)
        facts={f.key:f.value for f in item.facts if f.key in FIELDS}
        assert all(v['kind']=='number' and v['unit']==FIELDS[k][1] for k,v in facts.items())
        assert identity.model_key==obs['model_key'] and identity.category==obs['category']
        assert facts.keys()==obs['fields'].keys()
        assert all(decimal.Decimal(str(v['value']))==decimal.Decimal(str(obs['fields'][k])) for k,v in facts.items())
        categories[identity.category]+=1;keys.update(facts);total+=len(facts)
        rows.append({'name':obs['name'],'status':'snapshot_replayed','model_key':identity.model_key,
                     'category':identity.category,'sha256':sha,'fields':facts})
    assert len(categories)==6 and sum(categories.values())==16 and len(keys)==27 and total==71
    save(out/'official-cohort-replay.json',{'scope':'Original source receipt SHA matched, production parse; not a new live fetch.',
        'categories':dict(categories),'models':sum(categories.values()),'values':total,'metrics':len(keys),'rows':rows})
    for group in ('lab-public','lab-cohort2'):
        report=replay(base/group/'manifest.json')
        save(out/(group+'-replay.json'),report)
    original=base/'lab-cold-production';target=out/'lab-cold-replay';target.mkdir()
    manifest=load(original/'acquisition.json')
    shutil.copyfile(original/'acquisition.json',target/'acquisition.json')
    for request in manifest['requests'].values():
        if 'sha256' in request:
            sha=request['sha256'];assert re.fullmatch(r'[0-9a-f]{64}',sha)
            p=original/(sha+'.html');assert digest(p.read_bytes())==sha
            shutil.copyfile(p,target/p.name)
    report=cold_replay(target,[],True)
    found=[r for r in report['results'] if r['discovery']['status']=='found']
    assert len(found)==6 and sum(len(a['observations']) for r in found for a in r['articles'])==10
    assert any(r['target']=='apple:applewatchseries10' and r['discovery']['status']=='unsupported_family' for r in report['results'])
    print(dict(categories),total,len(keys),len(found),'cold-start cases')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',required=True,type=Path);a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    refactor(a.out);publisher_sources(a.out)
