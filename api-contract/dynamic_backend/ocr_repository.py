"""Private, immutable OCR revisions and task-scoped user confirmation."""
from sqlalchemy import select,insert,func
from . import schema as s
from .contracts import OcrReport
from .identification import Identity,identify,match_identity


class OcrRepository:
    def _ocr_row(self,c,assetid,revision=None):
        query=select(s.asset_ocr.c.report_json).where(s.asset_ocr.c.asset_id==assetid)
        if revision is not None:query=query.where(s.asset_ocr.c.revision==revision)
        return c.execute(query.order_by(s.asset_ocr.c.revision.desc()).limit(1)).scalar()

    def ocr_report(self,owner,assetid,revision=None,taskid=None,required=True):
        from .repository import BackendError
        self.asset_for(owner,assetid)
        with self.engine.connect() as c:
            report=self._ocr_row(c,assetid,revision)
            if report is None:
                if required:raise BackendError(404,'OCR_NOT_FOUND','这张截图还没有识别记录。')
                return None
            return self._ocr_wire(c,owner,report,taskid)

    def ocr_internal(self,owner,assetid,revision=None):
        self.asset_for(owner,assetid)
        with self.engine.connect() as c:return self._ocr_row(c,assetid,revision)

    def store_ocr(self,owner,assetid,report,taskid=None):
        from .repository import BackendError,utcnow
        with self.engine.begin() as c:
            asset=c.execute(select(s.asset).where(s.asset.c.asset_id==assetid,s.asset.c.guest_session_hash==owner).with_for_update()).mappings().first()
            if not asset:raise BackendError(404,'ASSET_NOT_FOUND','没有该截图。')
            existing=self._ocr_row(c,assetid)
            if existing:return self._ocr_wire(c,owner,existing,taskid)
            c.execute(insert(s.asset_ocr).values(asset_id=assetid,revision=1,report_json=report,created_at=utcnow()))
            return self._ocr_wire(c,owner,report,taskid)

    def _ocr_targets(self,c,owner,taskid,model_text):
        task=self._task(c,owner,taskid)
        if not task['latest_result_id']:return []
        result=c.execute(select(s.result.c.result_json).where(s.result.c.result_id==task['latest_result_id'])).scalar()
        if not result or result['task_revision']!=task['revision'] or result['run_id']!=task['active_run_id']:return []
        source=identify(model_text);targets=[]
        for alt in result['alternatives']:
            if len(alt['items'])!=1:continue
            pid=alt['items'][0]['product_id'];raw=c.execute(select(s.profile.c.normalized_json).where(s.profile.c.product_id==pid)).scalar()
            target=Identity(**raw) if raw else Identity()
            decision,reasons=match_identity(target,source)
            targets.append(dict(product_id=pid,label=alt['label'],match=decision,reasons=reasons))
        return targets

    def _ocr_wire(self,c,owner,report,taskid=None):
        wire={k:v for k,v in report.items() if k in OcrReport.model_fields}
        if taskid:wire['matching_products']=self._ocr_targets(c,owner,taskid,(report.get('review') or {}).get('model_text') or report['suggested_model_text'])
        return OcrReport.model_validate(wire).model_dump(mode='json')

    def validate_asset_input(self,c,owner,source,taskid=None):
        from .repository import BackendError
        payload=source['payload'];aid=payload['asset_id']
        if not c.execute(select(s.asset.c.asset_id).where(s.asset.c.asset_id==aid,s.asset.c.guest_session_hash==owner)).first():
            raise BackendError(404,'ASSET_NOT_FOUND','上传材料不存在或不属于当前游客。')
        if payload.get('ocr_revision') is not None:
            report=self._ocr_row(c,aid,payload['ocr_revision'])
            if not report:raise BackendError(404,'OCR_NOT_FOUND','没有这个截图核对版本。')
            if payload.get('target_product_id')!=(report.get('review') or {}).get('target_product_id'):
                raise BackendError(422,'OCR_TARGET_MISMATCH','截图关联与已核对版本不一致。')
        elif payload.get('target_product_id'):
            raise BackendError(422,'OCR_REVIEW_REQUIRED','先核对截图，再关联商品。')
        if payload.get('target_product_id'):
            targets=self._ocr_targets(c,owner,taskid,'') if taskid else []
            if payload['target_product_id'] not in {t['product_id'] for t in targets}:
                raise BackendError(422,'OCR_TARGET_NOT_IN_TASK','截图只能关联本次分析的当前商品。')

    def review_asset_for_task(self,c,owner,task,body):
        from .repository import BackendError,utcnow,stamp
        from .ocr_data import apply_review
        aid=body['asset_id'];request={k:v for k,v in body.items() if k!='asset_id'}
        asset=c.execute(select(s.asset).where(s.asset.c.asset_id==aid,s.asset.c.guest_session_hash==owner).with_for_update()).mappings().first()
        if not asset:raise BackendError(404,'ASSET_NOT_FOUND','没有该截图。')
        if task['state'] in ('queued','running'):raise BackendError(409,'TASK_BUSY','请等当前商品读取完成后再确认截图。')
        report=self._ocr_row(c,aid)
        if report is None:raise BackendError(404,'OCR_NOT_FOUND','请先识别截图。')
        target_identity=None;pid=request.get('target_product_id')
        if pid:
            targets=self._ocr_targets(c,owner,task['task_id'],request['model_text'])
            if pid not in {t['product_id'] for t in targets}:raise BackendError(422,'OCR_TARGET_NOT_IN_TASK','所选商品不属于当前分析结果。')
            raw=c.execute(select(s.profile.c.normalized_json).where(s.profile.c.product_id==pid)).scalar()
            target_identity=Identity(**raw) if raw else Identity()
        reviewed=apply_review(report,request,target_identity);reviewed['created_at']=stamp(utcnow())
        c.execute(insert(s.asset_ocr).values(asset_id=aid,revision=reviewed['revision'],report_json=reviewed,created_at=utcnow()))
        new_input=dict(kind='asset_ref',entry='upload',payload=dict(asset_id=aid,ocr_revision=reviewed['revision'],target_product_id=pid))
        inputs=[];replaced=False
        for source in task['inputs']:
            if source['kind']=='asset_ref' and source['payload']['asset_id']==aid:
                if not replaced:inputs.append(new_input);replaced=True
            else:inputs.append(source)
        if not replaced:inputs.append(new_input)
        if len(inputs)>20:raise BackendError(422,'INPUT_LIMIT','每次分析最多20项输入。')
        return inputs
