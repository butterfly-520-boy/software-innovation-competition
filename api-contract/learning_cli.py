"""Local review/export/evaluation workflow; session is read from a file or env."""
import argparse,json,os,sys,uuid
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from learning_eval import verify,write_bundle,baseline_predictions,evaluate


def main():
    parser=argparse.ArgumentParser(description='数码证据可比性样本工作流')
    parser.add_argument('--base',default='http://127.0.0.1:8765');parser.add_argument('--session-file',type=Path)
    sub=parser.add_subparsers(dest='command',required=True)
    collect=sub.add_parser('collect');collect.add_argument('task_id');collect.add_argument('result_id');collect.add_argument('--out',type=Path,required=True)
    listing=sub.add_parser('list');listing.add_argument('--out',type=Path,required=True)
    detail=sub.add_parser('detail');detail.add_argument('sample_id');detail.add_argument('--out',type=Path,required=True)
    review=sub.add_parser('review');review.add_argument('sample_id');review.add_argument('--file',type=Path,required=True);review.add_argument('--out',type=Path,required=True)
    export=sub.add_parser('export');export.add_argument('--samples',type=Path,required=True);export.add_argument('--directory',type=Path,required=True)
    export.add_argument('--label-policy',choices=['manual_only','ai_source_reviewed_exploratory'],default='manual_only')
    for name in ('check','baseline'):
        p=sub.add_parser(name);p.add_argument('manifest',type=Path)
        if name=='baseline':p.add_argument('--out',type=Path,required=True);p.add_argument('--partition',choices=['test','validation'],default='test')
    score=sub.add_parser('evaluate');score.add_argument('manifest',type=Path);score.add_argument('predictions',type=Path);score.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    def read(path):return json.loads(path.read_text(encoding='utf-8-sig'))
    def save(path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        # Artifacts are explicit new files, never silently replace a prior review.
        with path.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2)
    if args.command in ('check','baseline','evaluate'):
        data=verify(read(args.manifest))
        if args.command=='check':print(json.dumps(dict(dataset_id=data['dataset_id'],samples=len(data['items']),split=data['split']),ensure_ascii=False,indent=2))
        elif args.command=='baseline':save(args.out,baseline_predictions(data,args.partition))
        else:
            pred=read(args.predictions);save(args.out,evaluate(data,pred,pred.get('partition','test')))
        return
    endpoint=urlsplit(args.base)
    if endpoint.scheme not in ('http','https') or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:raise ValueError('服务根地址无效')
    if endpoint.scheme=='http' and endpoint.hostname not in ('localhost','127.0.0.1','::1'):raise ValueError('非本机服务请使用HTTPS')
    session=args.session_file.read_text(encoding='utf-8-sig').strip() if args.session_file else os.environ.get('SHOPPING_CLIENT_SESSION','')
    if not session:raise ValueError('请提供--session-file或SHOPPING_CLIENT_SESSION；工具不会寻找或打印账户密钥')
    with httpx.Client(base_url=args.base.rstrip('/')+'/v1/live',headers={'X-Client-Session':session},timeout=30,trust_env=False) as client:
        def call(method,path,body=None):
            response=client.request(method,path,json=body,headers={'Idempotency-Key':uuid.uuid4().hex} if method=='POST' else {})
            if not response.is_success:
                error=response.json().get('error',{});raise ValueError(error.get('message','请求未完成')+f' (HTTP {response.status_code})')
            return response.json()['data']
        if args.command=='collect':save(args.out,call('POST',f'/tasks/{args.task_id}/results/{args.result_id}/learning-samples'))
        elif args.command=='detail':save(args.out,call('GET',f'/learning/samples/{args.sample_id}'))
        elif args.command=='review':save(args.out,call('POST',f'/learning/samples/{args.sample_id}/reviews',read(args.file)))
        elif args.command=='list':
            rows=[];cursor=0
            while True:
                page=call('GET',f'/learning/samples?limit=100&cursor={cursor}');rows.extend(page['items'])
                if page['next_cursor'] is None:break
                cursor=page['next_cursor']
                if len(rows)>1000:raise ValueError('候选样本超过1000，本阶段请按批次导出')
            save(args.out,dict(items=rows))
        elif args.command=='export':
            source=read(args.samples);ids=[x['sample_id'] for x in source['items']]
            dataset=call('POST','/learning/export',dict(sample_ids=ids,label_policy=args.label_policy));write_bundle(dataset,args.directory)
            print(json.dumps(dict(samples=len(dataset['items']),excluded=dataset['excluded_count'],warnings=dataset['split']['warnings']),ensure_ascii=False))


if __name__=='__main__':
    try:main()
    except (ValueError,OSError,httpx.HTTPError) as exc:print(str(exc),file=sys.stderr);raise SystemExit(2)
