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

@pytest.mark.parametrize("content",[
    '{"tool":"unlisted","arguments":{}}',
    '{"tool":"inspect_evidence","arguments":{"url":"https://example.invalid"}}',
    '{"tool":"inspect_evidence","tool":"finish","arguments":{"reason":"no_progress"}}',
    '{"tool":"finish","arguments":{"reason":"no_progress","reason":"sufficient_evidence"}}',
    '{"tool":"finish","arguments":{"reason":NaN}}',
    '{"tool":"finish","arguments":null}',
    '{"tool":"finish","arguments":{"reason":"invented"}}',
])
def test_model_adapter_validates_every_returned_action_at_transport_boundary(content):
    with pytest.raises(ModelFailure):
        invoke(dict(message=dict(content=content)))

def test_invalid_usage_counts_do_not_pollute_quota_accounting():
    value,_=invoke(dict(message=dict(content='{"tool":"inspect_evidence","arguments":{}}'),
                        prompt_eval_count=-10,eval_count="arbitrary"))
    assert value[4]=={"input_tokens":0,"output_tokens":0}

def test_expired_model_call_never_opens_network_client():
    with patch('dynamic_backend.agent_model.httpx.Client') as client:
        with pytest.raises(ModelFailure):AgentModel().decide([],tools(),0)
        client.assert_not_called()

@pytest.mark.parametrize("choices",[
    [],
    [{"message":{"tool_calls":[{"id":"a","function":{"name":"not_allowed","arguments":"{}"}}]}}],
    [{"message":{"tool_calls":[{"id":"a","function":{"name":"inspect_evidence","arguments":"{\"unexpected\":1}"}}]}}],
    [{"message":{"tool_calls":[{"id":"a","function":{"name":"inspect_evidence","arguments":None}}]}}],
])
def test_native_api_rejects_missing_ambiguous_or_unapproved_tool_payload(choices):
    client=httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,json={"choices":choices})))
    model=AgentModel();model.provider="openai_compatible";model.protocol="native_tools"
    with patch("dynamic_backend.agent_model.httpx.Client",return_value=client):
        with pytest.raises(ModelFailure):model.decide([],tools(),10)

def test_native_api_retains_only_validated_tool_and_usage():
    data={"choices":[{"message":{"content":"ignore this prose",
          "tool_calls":[{"id":"approved","function":{"name":"finish","arguments":"{\"reason\":\"no_progress\"}"},"thinking":"private"}]}}],
          "usage":{"prompt_tokens":10,"completion_tokens":4}}
    model=AgentModel();model.provider="openai_compatible";model.protocol="native_tools"
    client=httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,json=data)))
    with patch("dynamic_backend.agent_model.httpx.Client",return_value=client):
        name,args,assistant,call_id,usage=model.decide([],tools(),10)
    assert name=="finish" and args=={"reason":"no_progress"} and call_id=="approved"
    assert assistant["content"]=="" and "thinking" not in assistant["tool_calls"][0]
    assert usage=={"input_tokens":10,"output_tokens":4}
