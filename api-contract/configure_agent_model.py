"""Reuse Qwen weights with an explicit closed thinking prefix for bounded tools.

The upstream tag's template always opens <think>; its metadata currently only
advertises True. This project alias uses Qwen's non-thinking prompt prefix,
without modifying weights or claiming a fine-tuned model.
"""
import json
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
MODEL='digitalselection-agent:latest'


def main():
    with httpx.Client(timeout=120,trust_env=False) as c:
        source=c.post('http://127.0.0.1:11434/api/show',json=dict(model='qwen3:4b'));source.raise_for_status();data=source.json()
        template=data['template'];old='<think>\n{{ end }}';new='<think>\n\n</think>\n\n{{ end }}'
        if template.count(old)!=1:raise RuntimeError('Upstream template changed; review before applying non-thinking prefix')
        template=template.replace(old,new)
        r=c.post('http://127.0.0.1:11434/api/create',json=dict(model=MODEL,**{'from':'qwen3:4b'},template=template,parameters=dict(temperature=0,num_ctx=4096),stream=False));r.raise_for_status()
        if r.json().get('error'):raise RuntimeError('Local model alias creation failed')
    out=ROOT/'api-contract/model-config';out.mkdir(exist_ok=True)
    (out/'Modelfile').write_text('FROM qwen3:4b\nTEMPLATE """'+template+'"""\nPARAMETER temperature 0\nPARAMETER num_ctx 4096\n',encoding='utf-8')
    (out/'provenance.json').write_text(json.dumps(dict(base_model='qwen3:4b',alias=MODEL,weight_change=False,base_details=data['details'],license='Apache-2.0',adaptation='closed empty thinking prefix in upstream tool-call template'),indent=2),encoding='utf-8')
    print('Local non-thinking Agent alias configured; original weights reused',flush=True)


if __name__=='__main__':main()
