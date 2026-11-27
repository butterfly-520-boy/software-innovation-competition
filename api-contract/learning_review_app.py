"""Loopback-only review workbench. Backend guest session stays server-side."""
import argparse,hmac,json,secrets,uuid
from pathlib import Path
from urllib.parse import urlsplit
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import HTMLResponse,JSONResponse
from pydantic import BaseModel,Field
import httpx


class ReviewForm(BaseModel):
    expected_revision:int=Field(ge=0)
    label:str
    status:str
    reason_code:str
    note:str=Field(min_length=8,max_length=1000)
    manual_confirmed:bool=False


def create_review_app(session,base='http://127.0.0.1:8765',client=None):
    import re
    if not re.fullmatch(r'[A-Za-z0-9_-]{24,96}',session):raise ValueError('工作台会话标识无效')
    endpoint=urlsplit(base)
    if endpoint.scheme!='http' or endpoint.hostname not in ('127.0.0.1','localhost','::1') or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:raise ValueError('复核工作台仅连接本机后端')
    app=FastAPI(title='数码证据复核工作台',docs_url=None,redoc_url=None);token=secrets.token_urlsafe(32)
    api=client or httpx.Client(base_url=base.rstrip('/')+'/v1/live',headers={'X-Client-Session':session},timeout=90,trust_env=False)

    @app.middleware('http')
    async def local_only(request,call_next):
        host=request.url.hostname
        if host not in ('127.0.0.1','localhost','::1'):return JSONResponse({'detail':'只接受本机请求'},status_code=403)
        if request.method not in ('GET','HEAD'):
            origin=request.headers.get('origin')
            if origin and origin!=str(request.base_url).rstrip('/'):return JSONResponse({'detail':'跨站请求已拒绝'},status_code=403)
            if not hmac.compare_digest(request.headers.get('x-review-token',''),token):return JSONResponse({'detail':'请重新打开本机复核页面'},status_code=403)
        response=await call_next(request)
        response.headers['Cache-Control']='no-store';response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Content-Security-Policy']=f"default-src 'self'; script-src 'nonce-{token}'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        return response

    def forward(method,path,body=None):
        response=api.request(method,path,json=body,headers={'Idempotency-Key':uuid.uuid4().hex} if method=='POST' else {})
        return JSONResponse(response.json(),status_code=response.status_code)

    @app.get('/',response_class=HTMLResponse)
    def home():return (Path(__file__).parent/'review_workbench.html').read_text(encoding='utf-8').replace('__TOKEN__',token)

    @app.get('/api/samples')
    def samples(cursor:int=0):return forward('GET',f'/learning/samples?limit=100&cursor={max(0,cursor)}')

    @app.get('/api/samples/{sid}')
    def detail(sid:str):
        _id(sid);return forward('GET','/learning/samples/'+sid)

    @app.post('/api/samples/{sid}/suggestion')
    def suggestion(sid:str,body:dict):
        _id(sid);return forward('POST','/learning/samples/'+sid+'/suggestion',body)

    @app.post('/api/samples/{sid}/review')
    def review(sid:str,body:ReviewForm):
        _id(sid)
        if body.status=='reviewed' and not body.manual_confirmed:raise HTTPException(422,'需要复核者明确确认已核查，不能自动确认人工标签')
        data=body.model_dump(exclude={'manual_confirmed'});data['origin']='manual'
        return forward('POST','/learning/samples/'+sid+'/reviews',data)

    @app.post('/api/export')
    def export(body:dict):return forward('POST','/learning/export',body)

    @app.get('/api/samples/{sid}/comparison')
    def comparison(sid:str):
        _id(sid);return forward('GET','/learning/samples/'+sid+'/comparison')

    return app


def _id(value):
    import re
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,95}',value):raise HTTPException(422,'样本编号无效')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--session-file',type=Path,required=True);parser.add_argument('--base',default='http://127.0.0.1:8765');parser.add_argument('--port',type=int,default=8787);args=parser.parse_args()
    import uvicorn
    uvicorn.run(create_review_app(args.session_file.read_text(encoding='utf-8-sig').strip(),args.base),host='127.0.0.1',port=args.port)
