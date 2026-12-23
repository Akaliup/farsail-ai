"""Provider-neutral chat and embedding contracts for Ollama and dsapi."""

import json

import pytest
from fastapi.testclient import TestClient

import demo_v32
import launch
from backend import (
    agents,
    main,
    mission,
    model_gateway,
    research,
    retrieval,
    runtime,
    store,
)


class Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


def configure_dsapi(monkeypatch):
    monkeypatch.setenv("SAIL_MODEL_PROVIDER", "dsapi")
    monkeypatch.setenv("SAIL_DSAPI_BASE_URL", "https://dsapi.example/v1")
    monkeypatch.setenv("SAIL_DSAPI_API_KEY", "dsapi-secret-value")
    monkeypatch.setenv("SAIL_DSAPI_MODEL", "deepseek-chat")


def test_dsapi_chat_contract(monkeypatch):
    configure_dsapi(monkeypatch)
    captured = {}

    def post(url, json, headers, timeout, allow_redirects):
        captured.update(
            url=url,
            json=json,
            headers=headers,
            timeout=timeout,
            allow_redirects=allow_redirects,
        )
        return Response(
            200,
            {
                "model": "deepseek-chat",
                "choices": [{"message": {"content": '{"risk":"supply"}'}}],
                "usage": {"prompt_tokens": 31, "completion_tokens": 7},
            },
        )

    monkeypatch.setattr(model_gateway.requests, "post", post)
    reply = model_gateway.chat(
        [{"role": "user", "content": "只输出 JSON"}],
        structured=True,
        schema={
            "type": "object",
            "properties": {"risk": {"type": "string"}},
            "required": ["risk"],
        },
        limit=123,
        temperature=0,
    )

    assert captured["url"] == "https://dsapi.example/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer dsapi-secret-value"
    assert captured["json"]["model"] == "deepseek-chat"
    assert captured["json"]["max_tokens"] == 123
    assert captured["json"]["temperature"] == 0
    assert captured["json"]["response_format"] == {"type": "json_object"}
    assert "properties" in captured["json"]["messages"][0]["content"]
    assert captured["timeout"] == (2, 240)
    assert captured["allow_redirects"] is False
    assert reply.text == '{"risk":"supply"}'
    assert reply.input_tokens == 31 and reply.output_tokens == 7
    assert model_gateway.chat_status() == {
        "provider": "dsapi",
        "model": "deepseek-chat",
        "ready": True,
    }


def test_dsapi_mission_review_accepts_fenced_json(monkeypatch):
    configure_dsapi(monkeypatch)
    monkeypatch.setattr(
        model_gateway.requests,
        "post",
        lambda *a, **kw: Response(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"priority":"profit","1":"supply"}\n```'
                        }
                    }
                ],
                "usage": {"prompt_tokens": 18, "completion_tokens": 9},
            },
        ),
    )

    flags, prompt_tokens, output_tokens = mission.infer(
        [{"rank": 1}], [{"snippet": "核对交期"}]
    )

    assert flags == {"priority": "profit", "1": "supply"}
    assert (prompt_tokens, output_tokens) == (18, 9)


def test_dsapi_embedding_contract(monkeypatch):
    configure_dsapi(monkeypatch)
    monkeypatch.setenv("SAIL_EMBED_PROVIDER", "dsapi")
    monkeypatch.setenv("SAIL_DSAPI_EMBED_MODEL", "dsapi-embed")
    monkeypatch.setattr(retrieval, "EMBED", "dsapi-embed")
    monkeypatch.setattr(retrieval, "_retry_at", 0)
    captured = {}

    def post(url, json, headers, timeout, allow_redirects):
        captured.update(
            url=url,
            json=json,
            headers=headers,
            allow_redirects=allow_redirects,
        )
        return Response(
            200,
            {
                "data": [{"index": 0, "embedding": [3.0, 4.0]}],
                "usage": {"prompt_tokens": 4},
            },
        )

    monkeypatch.setattr(model_gateway.requests, "post", post)
    vectors = retrieval.embed(["补货"])

    assert captured["url"] == "https://dsapi.example/v1/embeddings"
    assert captured["json"] == {"model": "dsapi-embed", "input": ["补货"]}
    assert captured["headers"]["Authorization"] == "Bearer dsapi-secret-value"
    assert captured["allow_redirects"] is False
    assert vectors[0].tolist() == pytest.approx([0.6, 0.8])
    assert retrieval.semantic_ready() is True


def test_dsapi_configuration_validation(monkeypatch):
    monkeypatch.setenv("SAIL_ENV", "local")
    configure_dsapi(monkeypatch)
    runtime.validate()

    monkeypatch.delenv("SAIL_DSAPI_API_KEY")
    with pytest.raises(RuntimeError, match="SAIL_DSAPI_API_KEY"):
        runtime.validate()

    configure_dsapi(monkeypatch)
    monkeypatch.setenv("SAIL_DSAPI_BASE_URL", "http://remote.example/v1")
    with pytest.raises(RuntimeError, match="HTTPS"):
        model_gateway.validate(production=True)
    monkeypatch.setenv("SAIL_ENV", "production")
    with pytest.raises(model_gateway.ModelError, match="HTTPS"):
        model_gateway.chat([{"role": "user", "content": "测试"}])


def test_dsapi_rejects_malformed_response(monkeypatch):
    configure_dsapi(monkeypatch)
    monkeypatch.setattr(
        model_gateway.requests,
        "post",
        lambda *a, **kw: Response(200, {"choices": ["invalid"]}),
    )
    with pytest.raises(model_gateway.ModelError, match="响应结构无效"):
        model_gateway.chat([{"role": "user", "content": "测试"}])


def test_dsapi_configuration_is_visible_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "models.db")
    configure_dsapi(monkeypatch)

    with TestClient(main.app) as client:
        state = client.get("/api/state?site=US").json()
        health = client.get("/api/health").json()

    assert state["model_provider"] == "dsapi"
    assert state["model"] == "deepseek-chat"
    assert state["model_ready"] is True
    assert health["model_provider"] == "dsapi"
    assert "dsapi-secret-value" not in json.dumps(state)
    assert "dsapi.example" not in json.dumps(state)
    assert "dsapi-secret-value" not in json.dumps(health)


def test_missing_dsapi_configuration_falls_back_without_leaking_key(monkeypatch):
    configure_dsapi(monkeypatch)
    monkeypatch.delenv("SAIL_DSAPI_API_KEY")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(agents, "MODEL", "deepseek-chat")

    assert agents.infer("生成一段经营建议") is None


def test_dsapi_research_review_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "research-model.db")
    configure_dsapi(monkeypatch)
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(
        research,
        "read_input",
        lambda *args, **kwargs: {
            "fingerprint": "fp",
            "source": "FastMoss",
            "count": 1,
            "items": [],
        },
    )
    monkeypatch.setattr(
        research,
        "analyze",
        lambda *args: {
            "rows": [
                {
                    "rank": 1,
                    "status": "推荐",
                    "dimensions": {},
                    "finance": {"scenarios": [-1, 1, 3]},
                    "trend": {"delta": 3},
                    "product": {
                        "lead": 20,
                        "ontime": 95,
                        "moq": 100,
                        "sellers": 20,
                    },
                    "score": 88,
                }
            ],
            "counts": {"推荐": 1},
            "elapsed": 0,
        },
    )
    monkeypatch.setattr(agents, "infer", lambda *a, **kw: '{"1":"profit"}')

    with TestClient(main.app) as client:
        response = client.post(
            "/api/research/run",
            data={
                "site": "US",
                "source": "FastMoss",
                "policy": "{}",
                "fingerprint": "fp",
                "use_model": "true",
            },
            files={"file": ("research.csv", "sku,name\nA,测试\n", "text/csv")},
        )

    assert response.status_code == 200, response.text
    with store.db() as c:
        summary = json.loads(
            c.execute(
                "SELECT summary FROM studies WHERE uid=?",
                (response.json()["id"],),
            ).fetchone()[0]
        )
    assert summary["engine"] == "deepseek-chat · 复核前 1 款"


def test_demo_v32_does_not_inherit_dsapi_configuration(monkeypatch):
    configure_dsapi(monkeypatch)
    monkeypatch.setenv("SAIL_EMBED_PROVIDER", "dsapi")
    assert demo_v32.environment(smoke=True)["SAIL_MODEL_PROVIDER"] == "off"
    assert demo_v32.environment(smoke=True)["SAIL_EMBED_PROVIDER"] == "off"
    local = demo_v32.environment()
    assert local["SAIL_MODEL_PROVIDER"] == "ollama"
    assert local["SAIL_EMBED_PROVIDER"] == "off"
    assert local["SAIL_OLLAMA"].startswith("http://127.0.0.1:")


def test_launcher_skips_ollama_when_both_providers_are_remote_or_off(monkeypatch):
    monkeypatch.setenv("SAIL_MODEL_PROVIDER", "dsapi")
    monkeypatch.setenv("SAIL_EMBED_PROVIDER", "off")
    assert launch.uses_local_model() is False
    monkeypatch.setenv("SAIL_EMBED_PROVIDER", "ollama")
    assert launch.uses_local_model() is True


def test_ollama_contract_remains_compatible(monkeypatch):
    monkeypatch.setenv("SAIL_MODEL_PROVIDER", "ollama")
    monkeypatch.setenv("SAIL_OLLAMA", "http://127.0.0.1:11457/api/")
    captured = {}

    def post(url, json, timeout, allow_redirects):
        captured.update(
            url=url,
            json=json,
            timeout=timeout,
            allow_redirects=allow_redirects,
        )
        return Response(
            200,
            {
                "model": "qwen3.5:4b",
                "done": True,
                "message": {"content": "本地结果"},
                "prompt_eval_count": 12,
                "eval_count": 5,
            },
        )

    monkeypatch.setattr(model_gateway.requests, "post", post)
    reply = model_gateway.chat(
        [{"role": "user", "content": "分析"}],
        structured=False,
        limit=100,
        ollama_url="http://127.0.0.1:11457/api/",
        ollama_model="qwen3.5:4b",
    )

    assert captured["url"] == "http://127.0.0.1:11457/api/chat"
    assert captured["json"]["options"]["num_predict"] == 100
    assert captured["allow_redirects"] is False
    assert reply.text == "本地结果"
    assert (reply.input_tokens, reply.output_tokens) == (12, 5)


def test_ollama_embedding_contract_remains_compatible(monkeypatch):
    monkeypatch.setenv("SAIL_EMBED_PROVIDER", "ollama")
    monkeypatch.setenv("SAIL_OLLAMA", "http://127.0.0.1:11457/api/")
    monkeypatch.setenv("SAIL_EMBED", "qwen3-embedding:0.6b")
    captured = {}

    def post(url, json, timeout, allow_redirects):
        captured.update(
            url=url,
            json=json,
            timeout=timeout,
            allow_redirects=allow_redirects,
        )
        return Response(
            200,
            {
                "embeddings": [[0.3, 0.4]],
                "prompt_eval_count": 3,
            },
        )

    monkeypatch.setattr(model_gateway.requests, "post", post)
    reply = model_gateway.embedding(["补货"])

    assert captured["url"] == "http://127.0.0.1:11457/api/embed"
    assert captured["json"]["model"] == "qwen3-embedding:0.6b"
    assert captured["timeout"] == (2, 45)
    assert captured["allow_redirects"] is False
    assert reply.vectors == [[0.3, 0.4]]
    assert reply.input_tokens == 3
