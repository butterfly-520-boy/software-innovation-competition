from __future__ import annotations

from threading import Lock
from typing import Annotated

from fastapi import APIRouter, Header, Query, Response, UploadFile, File
from fastapi.responses import FileResponse, HTMLResponse
import redis
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

import models as m
from . import schema as s
from .contracts import DynamicTask, DynamicProduct, DynamicCapabilities, DynamicInputMutation, TaskPage, ProductSearch, SourceDocument, Health,SourceAssociation,DiscoveryAttempt,PriceReport,ReviewReport,VideoReport,OcrReport,OcrReview
from .common import BackendError, digest, uid
from .service import Backend, meta
from .sources import POLICIES, normalize_url, text_urls
from .discovery import INDEXES
from .ocr_engine import LocalOCR
from .contracts import EvidenceAudit
from .contracts import AgentStart,AgentReport,AgentModelStatus,agent_public
from .agent_model import AgentModel
from .agent_store import AgentStore
from .learning import LearningStore,LearningReview,LearningSample,LearningPage,LearningDetail,LearningExport,LearningDataset
from .learning_model import SuggestionRequest,suggest
from .learning_comparison import AuditTriage,ResearchComparison,audit_triage,compare as compare_learning_model
from .contracts import StorefrontCatalog, PublicVideoFeed, PurchaseAdvice, JdAuthorizationStart, JdAuthorizationStatus
from .contracts import ComparisonRemoval
from .jd_authorization import JdAuthorization, return_page
from .storefront import jd_catalog, video_discovery, recommend_video
from .purchase_advice import purchase_advice
from typing import Literal

Session=Annotated[str,Header(alias='X-Client-Session',min_length=24,max_length=96,pattern=r'^[A-Za-z0-9_-]+$',description='本机开发游客随机标识；并非公网认证。')]
Key=Annotated[str,Header(alias='Idempotency-Key',min_length=1,max_length=128)]
Revision=Annotated[str|None,Header(alias='If-Task-Revision')]


def create_router(backend=None):
    router=APIRouter(prefix='/v1/live',tags=['动态来源与分析'],responses={code:{'model':m.ErrorResponse} for code in (400,404,409,412,422,503)})
    instance=backend; lock=Lock()
    def get():
        nonlocal instance
        if instance is None:
            with lock:
                if instance is None:
                    try: instance=Backend()
                    except ValueError: raise BackendError(503,'CONFIGURATION_REQUIRED','请先配置MySQL和Redis连接。')
        return instance

    def validate(body):
        for source in body.inputs:
            urls=[str(source.payload.url)] if source.kind=='link' else text_urls(source.payload.text) if source.kind in ('query','text') else []
            for url in urls:
                try: normalize_url(url)
                except ValueError as exc: raise BackendError(422,'INVALID_URL',str(exc))

    @router.get('/capabilities',response_model=m.Envelope[DynamicCapabilities],operation_id='liveCapabilities')
    def capabilities():
        return meta(dict(supported_platforms=sorted({p[0] for p in POLICIES.values()}),official_discovery_families=[b+':'+c for b,c in INDEXES],input_kinds=['query','link','text','asset_ref','product_ref'],
            features=dict(evidence_audit=True,evidence_gap_plan=True,unit_normalization=True,dynamic_inputs=True,indexed_search=True,real_source_fetch=True,source_status=True,snapshots=True,upload_storage=True,identity_normalization=True,official_discovery=True,variant_scope_checks=True,public_listing_prices=True,guest_public_review_reuse=True,bounded_publisher_review_directory=True,media_measurements=True,bounded_media_discovery=True,chinese_lab_discovery=True,bilibili_metadata=True,video_transcript=False,ocr=LocalOCR().available(),screenshot_review=True,global_review_discovery=False,trained_model=False,agent=True,shopping_turn_context=True,professional_purchase_preferences=True),
            price_sources=['Product JSON-LD Offer on supported merchant/manufacturer pages','Sony US official store','Apple China official store','DJI China official store'],media_sources=['SoundGuys review article battery tests','Notebookcheck Wi-Fi runtime (bounded Apple laptop/tablet review directory or supplied review links)','CineD rolling shutter (bounded Sony camera directory or supplied lab links)','ChargerLAB watch charging (supplied review links)','Geekerwan SOCPK whole-device battery and charging data','Bilibili public video metadata (not full video analysis)'],media_discovery_categories=['headphones','phone','laptop','tablet','camera'],
            limits=dict(inputs_per_task=20,upload_bytes=10485760,source_bytes=3000000)))

    @router.get('/health',response_model=m.Envelope[Health],operation_id='liveHealth',responses={503:{'model':m.Envelope[Health]}})
    def health(response:Response):
        mysql_ok=redis_ok=schema_ok=False
        try:
            service=get()
            with service.repo.engine.connect() as c: c.execute(select(1)); mysql_ok=True
            schema_ok=service.repo.schema_ready()
        except (SQLAlchemyError,ValueError,BackendError): pass
        try: redis_ok=bool(get().redis.ping())
        except (redis.RedisError,ValueError,BackendError): pass
        ready=mysql_ok and redis_ok and schema_ok
        response.status_code=200 if ready else 503
        return meta(dict(ready=ready,mysql=mysql_ok,redis=redis_ok,schema_ready=schema_ok))

    @router.get('/storefront', response_model=m.Envelope[StorefrontCatalog], operation_id='liveStorefront')
    def storefront(session: Session, refresh: bool = False, page: Annotated[int, Query(ge=1)] = 1):
        return meta(jd_catalog(get(), force=refresh, page=page))

    @router.get('/public-videos', response_model=m.Envelope[PublicVideoFeed], operation_id='livePublicVideos')
    def public_videos(session: Session, keyword: Annotated[str, Query(min_length=2, max_length=65)],
                      rank: bool = False, refresh: bool = False):
        feed = video_discovery(get(), keyword, force=refresh)
        return meta(recommend_video(feed) if rank else feed)

    @router.post('/tasks/{task_id}/results/{result_id}/purchase-advice',
                 response_model=m.Envelope[PurchaseAdvice], operation_id='livePurchaseAdvice')
    def purchase_reason(task_id: m.Id, result_id: m.Id, session: Session,
                        priority: Literal["battery", "carry", "charging"] = "battery"):
        return meta(purchase_advice(get().repo, digest(session), task_id, result_id, priority))

    def jd_oauth():
        backend = get()
        return JdAuthorization(backend.redis, backend.settings.namespace)

    @router.post('/jd-authorization/start', response_model=m.Envelope[JdAuthorizationStart], operation_id='liveStartJdAuthorization')
    def jd_start(session: Session, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return meta(jd_oauth().start(digest(session)))

    @router.get('/jd-authorization/callback', response_class=HTMLResponse, operation_id='liveJdAuthorizationCallback')
    def jd_callback(state: str | None = None, code: str | None = None):
        return return_page(jd_oauth().finish(state, code))

    @router.get('/jd-authorization/{attempt}', response_model=m.Envelope[JdAuthorizationStatus], operation_id='liveJdAuthorizationStatus')
    def jd_status(attempt: str, session: Session, response: Response):
        response.headers["Cache-Control"] = "no-store"
        return meta(jd_oauth().status(digest(session), attempt))

    @router.get('/products/search',response_model=m.Envelope[ProductSearch],operation_id='liveSearchProducts')
    def search(q:Annotated[str,Query(min_length=1,max_length=300)],limit:Annotated[int,Query(ge=1,le=50)]=20,cursor:Annotated[int,Query(ge=0,le=10000)]=0):
        return meta(get().repo.search(q,limit,cursor))

    @router.get('/products/{product_id}',response_model=m.Envelope[DynamicProduct],operation_id='liveGetProduct')
    def product(product_id:m.Id,session:Session): return meta(get().repo.get_product(digest(session),product_id))

    @router.get('/tasks',response_model=m.Envelope[TaskPage],operation_id='liveListTasks')
    def history(session:Session,limit:Annotated[int,Query(ge=1,le=50)]=20,cursor:Annotated[int,Query(ge=0,le=10000)]=0):
        return meta(get().repo.history(digest(session),cursor,limit))

    @router.post('/tasks',response_model=m.Envelope[DynamicTask],status_code=201,operation_id='liveCreateTask')
    def create(body:m.TaskCreate,session:Session,key:Key,response:Response):
        validate(body); service=get()
        task=service.repo.create(digest(session),key,body.model_dump(mode='json'))
        service.notify()
        response.headers['Task-Revision']=str(task['revision']); response.headers['Location']='/v1/live/tasks/'+task['task_id']
        return meta(task)

    @router.get('/tasks/{task_id}',response_model=m.Envelope[DynamicTask],operation_id='liveGetTask')
    def task(task_id:m.Id,session:Session,response:Response):
        result=get().repo.get_task(digest(session),task_id); response.headers['Task-Revision']=str(result['revision'])
        return meta(result)

    @router.patch('/tasks/{task_id}',response_model=m.Envelope[DynamicTask],operation_id='livePatchTask')
    def patch(task_id:m.Id,body:m.TaskPatch,session:Session,key:Key,response:Response,revision:Revision=None):
        service=get(); result=service.repo.mutate(digest(session),key,task_id,revision,body.model_dump(mode='json',exclude_unset=True))
        service.notify(); response.headers['Task-Revision']=str(result['revision']); return meta(result)

    @router.post('/tasks/{task_id}/inputs',response_model=m.Envelope[DynamicInputMutation],operation_id='liveAppendInputs')
    def append(task_id:m.Id,body:m.InputsAppend,session:Session,key:Key,response:Response,revision:Revision=None):
        # Reuse TaskCreate's field validation without changing the user's input semantics.
        validate(m.TaskCreate(inputs=body.inputs)); service=get()
        payload=body.model_dump(mode='json',exclude={'add_to_comparison'})
        if body.add_to_comparison:
            payload['add_to_comparison']=True
        task=service.repo.mutate(digest(session),key,task_id,revision,payload,'append')
        service.notify(); response.headers['Task-Revision']=str(task['revision'])
        return meta(dict(task=task,added_input_indexes=list(range(len(task['inputs'])-len(body.inputs),len(task['inputs'])))))

    @router.post('/tasks/{task_id}/comparison/remove',response_model=m.Envelope[DynamicTask],operation_id='liveRemoveComparisonItem',
                 responses={428:{'model':m.ErrorResponse}})
    def remove_comparison(task_id:m.Id,body:ComparisonRemoval,session:Session,key:Key,response:Response,revision:Revision=None):
        if revision is None:
            raise BackendError(428,'REVISION_REQUIRED','请先读取当前任务版本。')
        service=get()
        task=service.repo.mutate(digest(session),key,task_id,revision,body.model_dump(exclude_none=True),'remove_comparison')
        service.notify()
        response.headers['Task-Revision']=str(task['revision'])
        return meta(task)

    @router.post('/tasks/{task_id}/runs',response_model=m.Envelope[m.Run],status_code=201,operation_id='liveCreateRun')
    def refresh(task_id:m.Id,body:m.RunCreate,session:Session,key:Key,response:Response,revision:Revision=None):
        service=get(); result=service.repo.mutate(digest(session),key,task_id,revision,body.model_dump(mode='json'),'refresh')
        service.notify(); response.headers['Task-Revision']=str(result['revision']); return meta(result['active_run'])

    @router.get('/runs/{run_id}',response_model=m.Envelope[m.Run],operation_id='liveGetRun')
    def run(run_id:m.Id,session:Session): return meta(get().repo.get_run(digest(session),run_id))

    @router.get('/tasks/{task_id}/results/{result_id}',response_model=m.Envelope[m.Result],operation_id='liveGetResult')
    def result(task_id:m.Id,result_id:m.Id,session:Session): return meta(get().repo.get_result(digest(session),task_id,result_id))

    @router.get('/tasks/{task_id}/results/{result_id}/audit',response_model=m.Envelope[EvidenceAudit],operation_id='liveGetEvidenceAudit')
    def evidence_audit(task_id:m.Id,result_id:m.Id,session:Session):return meta(get().repo.get_audit(digest(session),task_id,result_id))

    @router.get('/tasks/{task_id}/results/{result_id}/audit/triage',response_model=m.Envelope[AuditTriage],operation_id='liveGetAuditTriage')
    def evidence_audit_triage(task_id:m.Id,result_id:m.Id,session:Session):
        return meta(audit_triage(get().repo,digest(session),task_id,result_id))

    @router.get('/tasks/{task_id}/evidence/{evidence_id}',response_model=m.Envelope[m.Evidence],operation_id='liveGetEvidence')
    def evidence(task_id:m.Id,evidence_id:m.Id,session:Session,version:Annotated[int,Query(ge=1)]=1):
        return meta(get().repo.get_evidence(digest(session),task_id,evidence_id,version))

    @router.get('/tasks/{task_id}/sources',response_model=m.Envelope[list[SourceDocument]],operation_id='liveListSources')
    def sources(task_id:m.Id,session:Session): return meta(get().repo.get_task(digest(session),task_id)['source_documents'])

    @router.get('/tasks/{task_id}/associations',response_model=m.Envelope[list[SourceAssociation]],operation_id='liveListAssociations')
    def associations(task_id:m.Id,session:Session):return meta(get().repo.associations(digest(session),task_id))

    @router.get('/tasks/{task_id}/discovery',response_model=m.Envelope[list[DiscoveryAttempt]],operation_id='liveListDiscovery')
    def discoveries(task_id:m.Id,session:Session):return meta(get().repo.discoveries(digest(session),task_id))

    @router.get('/tasks/{task_id}/prices',response_model=m.Envelope[PriceReport],operation_id='liveGetPrices')
    def prices(task_id:m.Id,session:Session):return meta(get().repo.price_report(digest(session),task_id))

    @router.get('/tasks/{task_id}/reviews',response_model=m.Envelope[ReviewReport],operation_id='liveGetReviews')
    def reviews(task_id:m.Id,session:Session):return meta(get().repo.review_report(digest(session),task_id))

    @router.get('/tasks/{task_id}/videos',response_model=m.Envelope[VideoReport],operation_id='liveGetVideos')
    def videos(task_id:m.Id,session:Session):return meta(get().repo.video_report(digest(session),task_id))

    @router.get('/tasks/{task_id}/sources/{document_id}/snapshot',operation_id='liveDownloadSnapshot',response_class=FileResponse,
        responses={200:{'content':{'application/octet-stream':{}},'description':'原始快照附件；不在同源页面中执行HTML。'}})
    def snapshot(task_id:m.Id,document_id:m.Id,session:Session):
        service=get()
        with service.repo.engine.connect() as c:
            service.repo._task(c,digest(session),task_id)
            row=c.execute(select(s.document).where(s.document.c.task_id==task_id,s.document.c.document_id==document_id)).mappings().first()
            if not row or not row['storage_key']: raise BackendError(404,'SNAPSHOT_NOT_FOUND','该来源没有原始快照。')
            path=service._path(row['storage_key'])
            if not path.exists(): raise BackendError(404,'SNAPSHOT_NOT_FOUND','原始材料已不可用。')
            return FileResponse(path,media_type='application/octet-stream',filename=document_id+'.bin',headers={'Content-Security-Policy':'sandbox','X-Content-Type-Options':'nosniff'})

    @router.post('/assets',response_model=m.Envelope[m.Asset],status_code=201,operation_id='liveUploadAsset',responses={413:{'model':m.ErrorResponse}})
    def upload(session:Session,file:UploadFile=File()):
        # File/SQL writes execute in FastAPI's thread pool, not its event loop.
        raw=file.file.read(10485761)
        if len(raw)>10485760: raise BackendError(413,'UPLOAD_TOO_LARGE','图片大小不能超过10MB。')
        mime='image/png' if raw.startswith(b'\x89PNG\r\n\x1a\n') else 'image/jpeg' if raw.startswith(b'\xff\xd8\xff') else 'image/webp' if raw[:4]==b'RIFF' and raw[8:12]==b'WEBP' else None
        if not mime or file.content_type not in (mime,'application/octet-stream'):
            raise BackendError(422,'UNSUPPORTED_IMAGE','仅接受PNG、JPEG或WebP图片。')
        service=get(); aid=uid('asset'); owner=digest(session); sha,key=service._write_raw(raw,'uploads/'+owner)
        return meta(service.repo.store_asset(owner,aid,mime,len(raw),sha,key))

    @router.post('/assets/{asset_id}/ocr',response_model=m.Envelope[OcrReport],operation_id='liveExtractScreenshot')
    def extract_screenshot(asset_id:m.Id,session:Session,task_id:m.Id|None=None):
        return meta(get().extract_ocr(digest(session),asset_id,task_id))

    @router.get('/assets/{asset_id}/ocr',response_model=m.Envelope[OcrReport],operation_id='liveGetScreenshotReview')
    def screenshot_review(asset_id:m.Id,session:Session,version:Annotated[int|None,Query(ge=1)]=None,task_id:m.Id|None=None):
        return meta(get().repo.ocr_report(digest(session),asset_id,version,task_id))

    @router.get('/assets/{asset_id}/preview',response_class=FileResponse,operation_id='liveGetScreenshotPreview',responses={200:{'content':{'image/png':{}},'description':'经方向归一化的私有PNG预览，与OCR坐标一一对应。'}})
    def screenshot_preview(asset_id:m.Id,session:Session,version:Annotated[int|None,Query(ge=1)]=None):
        service=get();report=service.repo.ocr_internal(digest(session),asset_id,version)
        if not report:raise BackendError(404,'OCR_NOT_FOUND','还没有可预览的识别截图。')
        path=service._path(report['preview_storage_key'])
        if not path.is_file():raise BackendError(404,'PREVIEW_NOT_FOUND','截图预览暂不可用。')
        return FileResponse(path,media_type='image/png',headers={'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

    @router.post('/tasks/{task_id}/screenshots/{asset_id}/review',response_model=m.Envelope[DynamicTask],operation_id='liveConfirmScreenshotReview')
    def confirm_screenshot(task_id:m.Id,asset_id:m.Id,body:OcrReview,session:Session,key:Key,response:Response,revision:Revision=None):
        service=get();data=dict(asset_id=asset_id,**body.model_dump(mode='json'))
        result=service.repo.mutate(digest(session),key,task_id,revision,data,'ocr_review')
        service.notify();response.headers['Task-Revision']=str(result['revision']);return meta(result)

    @router.get('/agent/model',response_model=m.Envelope[AgentModelStatus],operation_id='liveAgentModel')
    def agent_model():return meta(AgentModel().status())

    @router.post('/tasks/{task_id}/agents',response_model=m.Envelope[AgentReport],status_code=201,operation_id='liveStartAgent')
    def agent_start(task_id:m.Id,body:AgentStart,session:Session,key:Key):
        model=AgentModel().status()
        if not model['ready'] and body.mode == 'audit':
            raise BackendError(503,'AGENT_MODEL_UNAVAILABLE','本地模型尚未就绪，请先启动模型服务并下载模型。')
        data=body.model_dump(mode='json')
        if not data['previous_job_id']:
            data.pop('previous_job_id')  # Preserve older start idempotency.
        if not data['jd_quotes']:
            data.pop('jd_quotes')  # Keep older clients' idempotency fingerprints stable.
        if body.mode == 'audit':
            data.pop('mode')  # preserve the fingerprint of existing audit idempotency keys
        report=AgentStore(get().repo).create(digest(session),task_id,key,data,model)
        return meta(agent_public(report))

    @router.get('/tasks/{task_id}/agents/latest',response_model=m.Envelope[AgentReport],operation_id='liveLatestAgent')
    def agent_latest(task_id:m.Id,session:Session):return meta(agent_public(AgentStore(get().repo).get(digest(session),task_id)))

    @router.get('/tasks/{task_id}/agents/{job_id}',response_model=m.Envelope[AgentReport],operation_id='liveGetAgent')
    def agent_get(task_id:m.Id,job_id:m.Id,session:Session):return meta(agent_public(AgentStore(get().repo).get(digest(session),task_id,job_id)))

    @router.post('/tasks/{task_id}/agents/{job_id}/cancel',response_model=m.Envelope[AgentReport],operation_id='liveCancelAgent')
    def agent_cancel(task_id:m.Id,job_id:m.Id,session:Session):return meta(agent_public(AgentStore(get().repo).cancel(digest(session),task_id,job_id)))

    @router.post('/tasks/{task_id}/results/{result_id}/learning-samples',response_model=m.Envelope[LearningPage],operation_id='liveCollectLearningSamples')
    def collect_learning(task_id:m.Id,result_id:m.Id,session:Session,key:Key,limit:Annotated[int,Query(ge=1,le=100)]=50):
        return meta(LearningStore(get().repo).collect(digest(session),task_id,result_id,key,limit))

    @router.get('/learning/samples',response_model=m.Envelope[LearningPage],operation_id='liveListLearningSamples')
    def list_learning(session:Session,cursor:Annotated[int,Query(ge=0,le=100000)]=0,limit:Annotated[int,Query(ge=1,le=100)]=50):
        return meta(LearningStore(get().repo).list(digest(session),cursor,limit))

    @router.get('/learning/samples/{sample_id}',response_model=m.Envelope[LearningDetail],operation_id='liveGetLearningSample')
    def learning_detail(sample_id:m.Id,session:Session):return meta(LearningStore(get().repo).detail(digest(session),sample_id))

    @router.post('/learning/samples/{sample_id}/reviews',response_model=m.Envelope[LearningSample],operation_id='liveReviewLearningSample')
    def learning_review(sample_id:m.Id,body:LearningReview,session:Session,key:Key):
        return meta(LearningStore(get().repo).review(digest(session),sample_id,key,body.model_dump(mode='json')))

    @router.post('/learning/export',response_model=m.Envelope[LearningDataset],response_model_exclude_none=True,operation_id='liveExportLearningDataset')
    def learning_export(body:LearningExport,session:Session):return meta(LearningStore(get().repo).export(digest(session),body.sample_ids,body.label_policy))

    @router.post('/learning/samples/{sample_id}/suggestion',response_model=m.Envelope[LearningSample],operation_id='liveSuggestLearningReview')
    def learning_suggestion(sample_id:m.Id,body:SuggestionRequest,session:Session,key:Key):
        return meta(suggest(get().repo,digest(session),sample_id,key,body.expected_revision))

    @router.get('/learning/samples/{sample_id}/comparison',response_model=m.Envelope[ResearchComparison],operation_id='liveCompareResearchModel')
    def research_comparison(sample_id:m.Id,session:Session):return meta(compare_learning_model(get().repo,digest(session),sample_id))

    return router
