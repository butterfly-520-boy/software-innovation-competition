"""Blind model predictions and guarded training on an already frozen dataset."""
import argparse,json,time
from pathlib import Path
from dynamic_backend.learning_model import predict_pair
from dynamic_backend.agent_model import AgentModel,ModelFailure
from learning_eval import verify,evaluate,baseline_predictions
from learning_train import fit,fit_exploratory,load_model,predictions,predict_one


def qwen_predictions(dataset,partition='test',model=None,limit=100):
    verify(dataset);model=model or AgentModel()
    items=[x for x in dataset['items'] if dataset['split']['assignment'][x['sample_id']]==partition]
    if not items:raise ValueError('当前没有独立评估样本，未调用模型')
    if len(items)>limit:raise ValueError('样本数量超过本次明确的模型调用上限')
    result=[];events=[]
    for row in items:
        started=time.monotonic()
        try:
            draft=predict_pair(row['input'],model);label=draft['label'];status='valid';note=draft['note']
        except ModelFailure:
            label='abstain';status='invalid_or_unavailable';note='模型调用未成功，不使用规则响应替代。'
        result.append(dict(sample_id=row['sample_id'],label=label))
        events.append(dict(sample_id=row['sample_id'],status=status,seconds=round(time.monotonic()-started,3),note=note))
    return dict(dataset_id=dataset['dataset_id'],model=model.model,partition=partition,predictions=result,events=events,
        format_success_rate=sum(e['status']=='valid' for e in events)/len(events))


def main():
    parser=argparse.ArgumentParser();sub=parser.add_subparsers(dest='command',required=True)
    train=sub.add_parser('train');train.add_argument('manifest',type=Path);train.add_argument('--out',type=Path,required=True)
    exploratory=sub.add_parser('train-exploratory');exploratory.add_argument('manifest',type=Path);exploratory.add_argument('--out',type=Path,required=True)
    predict=sub.add_parser('predict-linear');predict.add_argument('manifest',type=Path);predict.add_argument('model',type=Path);predict.add_argument('--out',type=Path,required=True);predict.add_argument('--partition',choices=['test','validation'],default='test')
    qwen=sub.add_parser('predict-qwen');qwen.add_argument('manifest',type=Path);qwen.add_argument('--out',type=Path,required=True);qwen.add_argument('--partition',choices=['test','validation'],default='test');qwen.add_argument('--max-calls',type=int,choices=range(1,501),default=100)
    args=parser.parse_args();dataset=verify(json.loads(args.manifest.read_text(encoding='utf-8')))
    if args.out.exists():raise ValueError('输出文件已存在，拒绝覆盖原实验')
    if args.command=='train':output=fit(dataset)
    elif args.command=='train-exploratory':output=fit_exploratory(dataset)
    elif args.command=='predict-linear':output=predictions(load_model(args.model),dataset,args.partition)
    else:output=qwen_predictions(dataset,args.partition,limit=args.max_calls)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8') as stream:json.dump(output,stream,ensure_ascii=False,indent=2)


if __name__=='__main__':
    try:main()
    except (ValueError,OSError,ImportError) as exc:raise SystemExit(str(exc))
