"""Tests for provider-independent LLM switching, mock labeling, and demo/direct guards."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.providers.llm_structured import propose_structured_claims


def test_demo_and_direct_forbid_mock_provider():
    with pytest.raises(ValidationError, match="forbidden"):
        Settings(APP_ENV="demo", MODEL_PROVIDER="mock")

    with pytest.raises(ValidationError, match="forbidden"):
        Settings(APP_ENV="dev", HACKATHON_PHASE="direct", MODEL_PROVIDER="mock")


def test_provider_adapters_fail_closed_when_unconfigured(monkeypatch):
    monkeypatch.setattr(settings, "MODEL_PROVIDER", "local_openai_compat")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "")
    with pytest.raises(RuntimeError, match="LLM_BASE_URL"):
        propose_structured_claims("q", [{"evidence_id": "e1", "statement": "s"}])

    monkeypatch.setattr(settings, "MODEL_PROVIDER", "approved_chatgpt")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        propose_structured_claims("q", [{"evidence_id": "e1", "statement": "s"}])

    monkeypatch.setattr(settings, "MODEL_PROVIDER", "approved_bedrock")
    monkeypatch.setattr(settings, "AWS_REGION", "")
    with pytest.raises(RuntimeError, match="AWS_REGION"):
        propose_structured_claims("q", [{"evidence_id": "e1", "statement": "s"}])


def test_mock_responses_are_explicitly_labeled(client):
    sess = client.post("/api/v1/session").json()["session_token"]
    resp = client.post(
        "/api/v1/chat",
        headers={"X-Dhruva-Session": sess},
        json={"query": "minimum balance TEST Digital Savings"},
    )
    assert resp.status_code == 200
    body = resp.json()
    if body["status"] == "verified":
        assert body["is_mock_fixture"] is True
        assert body["provider_mode"] == "mock_fixture"
        assert body["answer"].startswith("[MOCK FIXTURE]")



def test_azure_openai_provider_fail_closed_and_structured_output(monkeypatch):
    import openai
    from app.providers import llm_structured

    monkeypatch.setattr(settings, "MODEL_PROVIDER", "approved_azure_openai")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "")
    with pytest.raises(RuntimeError, match="AZURE_OPENAI_ENDPOINT"):
        propose_structured_claims("q", [{"evidence_id": "e1", "statement": "s"}])

    captured: dict = {}

    class _FakeMsg:
        content = '{"claims":[{"claim_id":"c1","statement":"AU FD rate is 7.90%.","evidence_ids":["e1"]}],"missing_fields":[],"clarify_question":null}'

    class _FakeChoice:
        message = _FakeMsg()

    class _FakeResp:
        choices = [_FakeChoice()]

    class _FakeCompletions:
        def create(self, **kwargs):
            captured.update(kwargs)
            return _FakeResp()

    class _FakeChat:
        completions = _FakeCompletions()

    class _FakeAzureClient:
        def __init__(self, **kwargs):
            captured["init"] = kwargs
            self.chat = _FakeChat()

    monkeypatch.setattr(openai, "AzureOpenAI", _FakeAzureClient)
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "https://example.openai.azure.com")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "AZURE_OPENAI_DEPLOYMENT", "gpt-4.1-mini")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_VERSION", "2024-10-21")
    monkeypatch.setattr(llm_structured, "_azure_request_count", 0)

    ans = propose_structured_claims("FD rate?", [{"evidence_id": "e1", "statement": "AU FD rate is 7.90%."}])
    assert len(ans.claims) == 1
    assert ans.claims[0].evidence_ids == ["e1"]
    assert captured["model"] == "gpt-4.1-mini"
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["init"]["azure_endpoint"] == "https://example.openai.azure.com"
