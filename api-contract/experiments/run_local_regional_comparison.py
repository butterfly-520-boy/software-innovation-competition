"""Run the paired probe in a private loopback Ollama process; installed weights only."""
from pathlib import Path
import argparse, os, socket, subprocess, sys, time
import httpx
ROOT=Path(__file__).resolve().parents[2]
def main(port, output):
    if not 1024<=port<=65535 or output.exists():raise SystemExit("Choose an unused port and a new output file.")
    url=f"http://127.0.0.1:{port}";host=f"127.0.0.1:{port}"
    exe=ROOT/"api-contract/var/llm-runtime/ollama.exe"
    if not exe.is_file():raise SystemExit("No installed local model server.")
    with socket.socket() as test:
        if test.connect_ex(("127.0.0.1",port))==0:raise SystemExit("Port is occupied; leave existing process untouched.")
    env={**os.environ,"OLLAMA_HOST":host,"OLLAMA_MODELS":str(ROOT/"api-contract/var/llm-models"),"OLLAMA_NO_CLOUD":"1",
         "OLLAMA_NOPRUNE":"1","OLLAMA_CONTEXT_LENGTH":"4096","OLLAMA_NUM_PARALLEL":"1","OLLAMA_MAX_LOADED_MODELS":"1",
         "AGENT_MODEL_BASE_URL":url,"AGENT_PROVIDER":"ollama","AGENT_MODEL_NAME":"digitalselection-agent:latest","AGENT_MODEL_API_KEY":""}
    with httpx.Client(timeout=3,trust_env=False) as client,output.with_suffix(".runtime.log").open("x", encoding="utf8") as log:
        proc=subprocess.Popen([str(exe),"serve"],cwd=exe.parent,env=env,stdout=log,stderr=log,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        try:
            for _ in range(45):
                if proc.poll() is not None:raise RuntimeError("Experiment server stopped")
                try:tags=client.get(url+"/api/tags").raise_for_status().json()["models"];break
                except httpx.HTTPError:time.sleep(1)
            else:raise RuntimeError("Local experiment server was not ready")
            names={m["name"] for m in tags}
            if "digitalselection-agent:latest" not in names:
                if "qwen3:4b" not in names:raise SystemExit("Base weights not installed; no download attempted")
                subprocess.run([str(exe),"create","digitalselection-agent:latest","-f",str(ROOT/"api-contract/model-config/Modelfile")],
                               env=env,timeout=120,check=True,stdout=log,stderr=log)
            subprocess.run([sys.executable,"-B",str(Path(__file__).with_name("compare_regional_agent.py")),str(output)],
                           env=env,check=True,timeout=720)
        finally:
            if proc.poll() is None:proc.terminate();proc.wait(timeout=20)
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path);parser.add_argument("--port",type=int,default=11546)
    args=parser.parse_args();main(args.port,args.output)
