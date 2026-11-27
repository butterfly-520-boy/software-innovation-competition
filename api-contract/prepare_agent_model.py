"""Project-local official Ollama deployment; no global PATH/service changes."""
from pathlib import Path
import concurrent.futures,hashlib,httpx,json,os,subprocess,zipfile,time

ROOT=Path(__file__).resolve().parents[1];RUNTIME=ROOT/'api-contract/var/llm-runtime';MODELS=ROOT/'api-contract/var/llm-models';OUT=ROOT/'output/agent-module'
URL='https://github.com/ollama/ollama/releases/download/v0.40.17/ollama-windows-amd64.zip'
SHA='3dd80f6e3a9699f2eadf4ac418f00529cee594df9557541806eda1f1f3f5588a'

def main():
    OUT.mkdir(parents=True,exist_ok=True);RUNTIME.mkdir(parents=True,exist_ok=True);MODELS.mkdir(parents=True,exist_ok=True)
    archive=RUNTIME/'ollama-official.zip'
    if not (RUNTIME/'ollama.exe').exists():
        with httpx.Client(timeout=60,follow_redirects=True,trust_env=False) as c:
            meta=c.get('https://api.github.com/repos/ollama/ollama/releases/tags/v0.40.17').json()
            asset=next(a for a in meta['assets'] if a['name']=='ollama-windows-amd64.zip');size=asset['size']
            assert asset['digest']=='sha256:'+SHA
            resolved=c.head(URL).url
        def piece(i):
            start=size*i//8;end=size*(i+1)//8-1;part=RUNTIME/f'ollama.part{i}'
            if part.exists() and part.stat().st_size==end-start+1:return part
            for attempt in range(3):
                try:
                    with httpx.Client(timeout=120,trust_env=False,follow_redirects=True) as client,client.stream('GET',resolved,headers={'Range':f'bytes={start}-{end}'}) as r:
                        assert r.status_code==206,(r.status_code,i)
                        with part.open('wb') as f:
                            for chunk in r.iter_bytes(1048576):f.write(chunk)
                    assert part.stat().st_size==end-start+1
                    print('Runtime segment ready',i,flush=True);return part
                except Exception:
                    if attempt==2:raise
        if not archive.exists():
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:parts=list(pool.map(piece,range(8)))
            with archive.open('wb') as dest:
                for part in parts:
                    with part.open('rb') as src:
                        while chunk:=src.read(1048576):dest.write(chunk)
        digest=hashlib.sha256()
        with archive.open('rb') as f:
            while chunk:=f.read(1048576):digest.update(chunk)
        assert digest.hexdigest()==SHA
        with zipfile.ZipFile(archive) as z:
            assert all((RUNTIME/n.filename).resolve().is_relative_to(RUNTIME.resolve()) for n in z.infolist())
            z.extractall(RUNTIME)
        print('Official runtime checksum verified and extracted',flush=True)
    env={**os.environ,'OLLAMA_HOST':'127.0.0.1:11434','OLLAMA_MODELS':str(MODELS),'OLLAMA_NO_CLOUD':'1','OLLAMA_CONTEXT_LENGTH':'4096','OLLAMA_NUM_PARALLEL':'1','OLLAMA_MAX_LOADED_MODELS':'1'}
    with httpx.Client(timeout=2,trust_env=False) as c:
        try:ready=c.get('http://127.0.0.1:11434/api/version').is_success
        except httpx.HTTPError:ready=False
    if not ready:
        log=(OUT/'ollama-server.log').open('ab')
        p=subprocess.Popen([str(RUNTIME/'ollama.exe'),'serve'],env=env,cwd=RUNTIME,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
        (OUT/'model-server-process.json').write_text(json.dumps(dict(pid=p.pid,executable=str(RUNTIME/'ollama.exe'))),encoding='utf-8')
        for _ in range(60):
            try:
                if httpx.get('http://127.0.0.1:11434/api/version',timeout=2,trust_env=False).is_success:break
            except httpx.HTTPError:time.sleep(1)
    with httpx.Client(timeout=600,trust_env=False) as c,c.stream('POST','http://127.0.0.1:11434/api/pull',json={'model':'qwen3:4b','stream':True}) as r:
        r.raise_for_status();last=-1
        for line in r.iter_lines():
            if not line:continue
            item=json.loads(line)
            if item.get('error'):raise RuntimeError(item['error'])
            total=item.get('total',0);done=item.get('completed',0);percent=int(done*100/total) if total else -1
            if percent>=0 and percent//10!=last:print('Model download',percent,'%',flush=True);last=percent//10
            if item.get('status')=='success':print('Local model ready',flush=True)
    from configure_agent_model import main as configure
    configure()
    print('Project-local Ollama and Qwen Agent alias ready',flush=True)

if __name__=='__main__':main()
