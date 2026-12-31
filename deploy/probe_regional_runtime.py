"""Read-only live deployment probe and separate fictional loopback journey; never fetch a product."""
import argparse, json, os, socket, subprocess, sys, time
from pathlib import Path
from datetime import datetime,timezone
import httpx
ROOT=Path(__file__).resolve().parents[1]
API=ROOT/"api-contract"
def probe(out):
    out.mkdir(exist_ok=False)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    result=dict(time_utc=datetime.now(timezone.utc).isoformat(),listen="127.0.0.1",physical_device=False)
    with (out/"live.log").open("x",encoding="utf8") as logfile:
        process=subprocess.Popen([sys.executable,"-m","uvicorn","live_server:app","--host","127.0.0.1","--port",str(port)],
            cwd=API,stdout=logfile,stderr=subprocess.STDOUT,env={**os.environ,"PYTHONUTF8":"1"},
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}",timeout=10,trust_env=False) as c:
                for _ in range(160):
                    if process.poll() is not None:raise RuntimeError("live process exited")
                    try:spec=c.get("/openapi.json").raise_for_status().json();break
                    except httpx.HTTPError:time.sleep(.25)
                else:raise RuntimeError("live process not ready")
                assert spec["paths"] and all(p.startswith("/v1/live/") for p in spec["paths"])
                result["live_openapi"]=dict(version=spec["info"]["version"],routes=len(spec["paths"]),mock_routes=0)
                data=c.get("/v1/live/health").raise_for_status().json()["data"]
                assert all(data[k] for k in ("ready","mysql","redis","schema_ready"))
                result["readiness"]={k:data[k] for k in ("ready","mysql","redis","schema_ready")}
                cap=c.get("/v1/live/capabilities").raise_for_status().json()["data"]
                result["live_features"]={k:cap["features"][k] for k in ("agent","screenshot_review","identity_normalization","variant_scope_checks")}
        finally:
            if process.poll() is None:process.terminate();process.wait(timeout=20)
    sys.path.insert(0,str(API))
    import verify_contract
    verify_contract.OUT=out
    smoke=verify_contract.http_smoke()
    result["mock_http"]=dict(passed=smoke["passed"],requests=smoke["request_count"],result_blocks=smoke["result_block_types"])
    result["limits"]="Live readiness and route isolation only. Mock requests use fictional products. No external account, purchase, or device."
    with (out/"report.json").open("x",encoding="utf8") as file:json.dump(result,file,ensure_ascii=False,indent=2)
    print(json.dumps(result,ensure_ascii=False))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("output",type=Path);probe(p.parse_args().output.resolve())
