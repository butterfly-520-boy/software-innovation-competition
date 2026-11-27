import httpx
import pytest
from unittest.mock import patch
from dynamic_backend.agent_model import AgentModel,ModelFailure,tools


def invoke(payload,status=200):
    seen=[]
    def respond(request):seen.append(request);return httpx.Response(status,json=payload)
    client=httpx.Client(transport=httpx.MockTransport(respond))
    model=AgentModel()
    with patch('dynamic_backend.agent_model.httpx.Client',return_value=client):value=model.decide([dict(role='user',content='test')],tools(),20)
    return value,seen


def test_structured_ollama_uses_local_endpoint_and_no_thinking_output():
    value,requests=invoke(dict(message=dict(role='assistant',thinking='hidden',content='{"tool":"inspect_evidence","arguments":{}}'),prompt_eval_count=12,eval_count=8))
    assert str(requests[0].url)=='http://127.0.0.1:11434/api/chat'
    assert value[0]=='inspect_evidence' and 'hidden' not in value[2]['content'] and 'thinking' not in value[2]
    assert value[4]==dict(input_tokens=12,output_tokens=8)
    assert 'authorization' not in requests[0].headers


@pytest.mark.parametrize('message',[
    dict(content='just trust me'),dict(tool_calls=[]),dict(tool_calls=[{},{}]),
    dict(tool_calls=[dict(function=dict(name='inspect_evidence',arguments='bad json'))]),
    dict(tool_calls=[dict(function=dict(name='inspect_evidence',arguments=['wrong']))])])
def test_ambiguous_model_output_rejected(message):
    with pytest.raises(ModelFailure):invoke(dict(message=message))


def test_model_transport_error_does_not_expose_endpoint_or_key():
    with pytest.raises(ModelFailure) as error:invoke(dict(error='sensitive server detail'),503)
    assert 'sensitive' not in str(error.value)
