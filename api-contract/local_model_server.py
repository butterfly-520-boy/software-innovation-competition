"""Run the portable project-local Ollama server without changing system PATH."""
import os
from pathlib import Path
import subprocess
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]


def main():
    executable=ROOT/'api-contract/var/llm-runtime/ollama.exe'
    if not executable.is_file():raise SystemExit('请先执行 prepare_agent_model.py，下载并校验官方运行环境。')
    env={**os.environ,'OLLAMA_HOST':'127.0.0.1:11434','OLLAMA_MODELS':str(ROOT/'api-contract/var/llm-models'),
        'OLLAMA_NO_CLOUD':'1','OLLAMA_CONTEXT_LENGTH':'4096','OLLAMA_NUM_PARALLEL':'1','OLLAMA_MAX_LOADED_MODELS':'1'}
    try:
        with httpx.Client(timeout=3,trust_env=False) as c:running=c.get('http://127.0.0.1:11434/api/version').is_success
    except httpx.HTTPError:running=False
    if running:
        print('本地模型服务已运行；复用现有服务，本进程退出不会关闭它。',flush=True)
        try:
            while True:time.sleep(5)
        except KeyboardInterrupt:return
    process=subprocess.Popen([str(executable),'serve'],env=env,cwd=executable.parent,creationflags=subprocess.CREATE_NO_WINDOW)
    try:process.wait()
    except KeyboardInterrupt:process.terminate();process.wait(timeout=10)


if __name__=='__main__':main()
