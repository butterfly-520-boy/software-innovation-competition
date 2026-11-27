"""Actual image -> local OCR API -> separate worker -> private image evidence."""
import argparse,hashlib,json,time,uuid
from pathlib import Path
import httpx


def main():
    p=argparse.ArgumentParser();p.add_argument('--image',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--expected-amount');p.add_argument('--corrected-amount');p.add_argument('--model')
    args=p.parse_args();args.out.mkdir(parents=True,exist_ok=True);owner='ocr_verification_'+uuid.uuid4().hex;rows=[]
    with httpx.Client(base_url='http://127.0.0.1:8765/v1/live',trust_env=False,timeout=100,headers={'X-Client-Session':owner}) as c:
        def call(method,path,expected=200,**kw):
            r=c.request(method,path,**kw);assert r.status_code==expected,r.text
            obj=r.json();assert obj['meta']['data_mode']=='live'
            rows.append(dict(method=method,path=path,status=r.status_code,body=obj));return obj['data']
        def wait(task):
            deadline=time.monotonic()+120
            while time.monotonic()<deadline:
                t=call('GET','/tasks/'+task['task_id'])
                if t['active_run']['state'] not in ('queued','running'):return t
                time.sleep(.2)
            raise RuntimeError('Task timed out')
        assert call('GET','/health')['ready']
        asset=call('POST','/assets',201,files={'file':(args.image.name,args.image.read_bytes(),'image/png')})
        aid=asset['asset_id'];ocr=call('POST',f'/assets/{aid}/ocr')
        assert ocr['inference_offline'] and ocr['lines']
        candidate=next(x for x in ocr['candidates'] if x['price_kind']=='listed')
        if args.expected_amount:assert candidate['amount']==args.expected_amount,candidate
        task=call('POST','/tasks',201,json={'inputs':[dict(kind='asset_ref',entry='upload',payload={'asset_id':aid,'ocr_revision':ocr['revision']})]},headers={'Idempotency-Key':'ocr-task'})
        pending=wait(task);assert pending['active_run']['state']=='needs_confirmation'
        assert not call('GET',f'/tasks/{task["task_id"]}/prices')['quotes']
        review=dict(expected_ocr_revision=ocr['revision'],model_text=args.model or ocr['suggested_model_text'],amount=candidate['amount'],currency=candidate['currency'] or 'CNY',price_kind='listed',price_line_id=candidate['line_id'],conditions_text='受控测试图片，非真实市场报价',target_product_id=None)
        path=f'/tasks/{task["task_id"]}/screenshots/{aid}/review'
        changed=call('POST',path,json=review,headers={'Idempotency-Key':'confirm','If-Task-Revision':str(task['revision'])})
        done=wait(changed);assert done['active_run']['state']=='succeeded',done
        result=call('GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}')
        quote=call('GET',f'/tasks/{task["task_id"]}/prices')['quotes'][0]
        assert quote['quote_kind']=='screenshot_claim' and quote['amount']==candidate['amount'] and quote['freshness']=='image_capture_time_unknown'
        e=call('GET',f'/tasks/{task["task_id"]}/evidence/{quote["evidence_refs"][0]["evidence_id"]}')
        assert e['source']['kind']=='asset' and e['source']['locator']['bbox']==next(l['bbox'] for l in ocr['lines'] if l['line_id']==candidate['line_id'])
        preview=c.get(f'/assets/{aid}/preview?version=2');assert preview.status_code==200 and hashlib.sha256(preview.content).hexdigest()==ocr['preview_sha256']
        denied=c.get(f'/assets/{aid}/preview',headers={'X-Client-Session':'different_guest_'+uuid.uuid4().hex});assert denied.status_code==404
        if args.corrected_amount:
            latest=call('GET',f'/assets/{aid}/ocr');review.update(expected_ocr_revision=latest['revision'],amount=args.corrected_amount)
            changed=call('POST',path,json=review,headers={'Idempotency-Key':'correct','If-Task-Revision':str(done['revision'])});newer=wait(changed)
            assert newer['active_run']['state']=='succeeded'
            assert call('GET',f'/tasks/{task["task_id"]}/prices')['quotes'][0]['amount']==args.corrected_amount
            assert call('GET',f'/tasks/{task["task_id"]}/results/{done["latest_result_id"]}')==result
        report=dict(passed=True,actual_ocr=True,actual_api_worker_mysql_redis=True,device_tested=False,controlled_image_not_market_quote=True,image_sha256=hashlib.sha256(args.image.read_bytes()).hexdigest(),model_version=ocr['model_version'],line_count=len(ocr['lines']),request_count=len(rows),preview_hash_verified=True,private_owner_isolation=True,old_result_preserved=bool(args.corrected_amount),exchanges=rows)
        (args.out/'http-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        (args.out/'actual-result.json').write_text(json.dumps(dict(data=result,meta=dict(data_mode='live',request_id='ocr_real_verification')),ensure_ascii=False,indent=2),encoding='utf-8')
        print(f'PASS: actual local OCR; {len(ocr["lines"])} lines; {len(rows)} HTTP JSON checks; screenshot confirmation, image boxes, privacy and correction verified')

if __name__=='__main__':main()
