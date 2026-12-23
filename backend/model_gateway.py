"""Provider-neutral access to Ollama and dsapi-compatible model endpoints."""

from dataclasses import dataclass
import json
import os
from urllib.parse import urlsplit

import requests

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11457/api/"
DEFAULT_OLLAMA_MODEL = "qwen3.5:4b"
DEFAULT_OLLAMA_EMBED = "qwen3-embedding:0.6b"
DEFAULT_DSAPI_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT = 240
PROVIDERS = {"ollama", "dsapi", "off"}


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class ChatReply:
    text: str
    input_tokens: int
    output_tokens: int
    model: str


@dataclass(frozen=True)
class EmbeddingReply:
    vectors: list[list[float]]
    input_tokens: int
    model: str


def _first(*names, default=""):
    for name in names:
        value = os.getenv(name)
        if value is not None and value.strip():
            return value.strip()
    return default


def _provider(name, default="ollama"):
    value = (os.getenv(name) or default).strip().lower()
    if value not in PROVIDERS:
        raise ModelError(f"{name} 必须为 ollama、dsapi 或 off")
    return value


def chat_provider():
    return _provider("SAIL_MODEL_PROVIDER")


def embed_provider():
    return _provider("SAIL_EMBED_PROVIDER")


def ollama_endpoint():
    return os.getenv("SAIL_OLLAMA", DEFAULT_OLLAMA_URL).strip()


def ollama_model_name():
    return os.getenv("SAIL_MODEL", DEFAULT_OLLAMA_MODEL).strip()


def dsapi_base_url():
    return _first("SAIL_DSAPI_BASE_URL", "DSAPI_BASE_URL")


def dsapi_api_key():
    return _first("SAIL_DSAPI_API_KEY", "DSAPI_API_KEY")


def dsapi_model_name():
    return _first(
        "SAIL_DSAPI_MODEL",
        "DSAPI_MODEL",
        default=DEFAULT_DSAPI_MODEL,
    )


def dsapi_embed_model_name():
    return _first(
        "SAIL_DSAPI_EMBED_MODEL",
        "DSAPI_EMBED_MODEL",
        "SAIL_EMBED",
    )


def model_timeout():
    raw = os.getenv("SAIL_MODEL_TIMEOUT", str(DEFAULT_TIMEOUT)).strip()
    try:
        value = int(raw)
    except ValueError:
        raise ModelError("SAIL_MODEL_TIMEOUT 必须为 5 至 600 的整数") from None
    if not 5 <= value <= 600:
        raise ModelError("SAIL_MODEL_TIMEOUT 必须为 5 至 600 的整数")
    return value


def chat_model():
    provider = chat_provider()
    if provider == "dsapi":
        return dsapi_model_name()
    if provider == "ollama":
        return ollama_model_name()
    return ""


def embed_model():
    provider = embed_provider()
    if provider == "dsapi":
        return dsapi_embed_model_name()
    if provider == "ollama":
        return os.getenv("SAIL_EMBED", DEFAULT_OLLAMA_EMBED).strip()
    return ""


def _missing_chat():
    provider = chat_provider()
    if provider == "dsapi":
        missing = []
        if not dsapi_base_url():
            missing.append("SAIL_DSAPI_BASE_URL")
        if not dsapi_api_key():
            missing.append("SAIL_DSAPI_API_KEY")
        if not dsapi_model_name():
            missing.append("SAIL_DSAPI_MODEL")
        return missing
    if provider == "ollama":
        missing = []
        if not ollama_endpoint():
            missing.append("SAIL_OLLAMA")
        if not ollama_model_name():
            missing.append("SAIL_MODEL")
        return missing
    return ["SAIL_MODEL_PROVIDER"]


def _missing_embed():
    provider = embed_provider()
    if provider == "dsapi":
        missing = []
        if not dsapi_base_url():
            missing.append("SAIL_DSAPI_BASE_URL")
        if not dsapi_api_key():
            missing.append("SAIL_DSAPI_API_KEY")
        if not dsapi_embed_model_name():
            missing.append("SAIL_DSAPI_EMBED_MODEL")
        return missing
    if provider == "ollama":
        missing = []
        if not ollama_endpoint():
            missing.append("SAIL_OLLAMA")
        if not embed_model():
            missing.append("SAIL_EMBED")
        return missing
    return ["SAIL_EMBED_PROVIDER"]


def chat_ready():
    provider = chat_provider()
    if provider == "off":
        return False
    if provider == "dsapi":
        try:
            _validate_dsapi(_production(), chat=True)
            return True
        except ModelError:
            return False
    return not _missing_chat()


def embed_ready():
    provider = embed_provider()
    if provider == "off":
        return False
    if provider == "dsapi":
        try:
            _validate_dsapi(_production(), embed=True)
            return True
        except ModelError:
            return False
    return not _missing_embed()


def chat_status():
    return {
        "provider": chat_provider(),
        "model": chat_model(),
        "ready": chat_ready(),
    }


def embed_status():
    return {
        "provider": embed_provider(),
        "model": embed_model(),
        "ready": embed_ready(),
    }


def _loopback(host):
    return host in {"127.0.0.1", "localhost", "::1"}


def _production():
    from .runtime import production

    return production()


def _validate_dsapi(production, *, chat=False, embed=False):
    base = dsapi_base_url()
    if not base:
        raise ModelError("dsapi 配置缺少：SAIL_DSAPI_BASE_URL")
    parsed = urlsplit(base)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ModelError(
            "SAIL_DSAPI_BASE_URL 必须为不含凭据、查询或片段的 HTTP(S) 地址"
        )
    if production and parsed.scheme != "https" and not _loopback(parsed.hostname):
        raise ModelError("生产环境 dsapi 必须使用 HTTPS")
    key = dsapi_api_key()
    if not key:
        raise ModelError("dsapi 配置缺少：SAIL_DSAPI_API_KEY")
    if "\r" in key or "\n" in key:
        raise ModelError("SAIL_DSAPI_API_KEY 含非法字符")
    if chat and not dsapi_model_name():
        raise ModelError("dsapi 配置缺少：SAIL_DSAPI_MODEL")
    if embed and not dsapi_embed_model_name():
        raise ModelError(
            "dsapi 向量配置缺少：SAIL_DSAPI_EMBED_MODEL（兼容 SAIL_EMBED）"
        )


def validate(production=False):
    model_timeout()
    chat = chat_provider()
    embed = embed_provider()
    if chat == "dsapi" or embed == "dsapi":
        _validate_dsapi(
            production,
            chat=chat == "dsapi",
            embed=embed == "dsapi",
        )


def _endpoint(base, suffix):
    value = base.strip().rstrip("/")
    for known in ("/chat/completions", "/embeddings"):
        if value.endswith(known):
            value = value[: -len(known)]
            break
    return value.rstrip("/") + "/" + suffix


def _post(url, payload, *, headers=None, timeout=None):
    options = {
        "json": payload,
        "timeout": (2, timeout or model_timeout()),
        "allow_redirects": False,
    }
    if headers is not None:
        options["headers"] = headers
    try:
        response = requests.post(url, **options)
    except requests.RequestException:
        raise ModelError("模型服务请求失败") from None
    if not 200 <= response.status_code < 300:
        raise ModelError(f"模型服务返回 HTTP {response.status_code}")
    try:
        body = response.json()
    except (ValueError, TypeError):
        raise ModelError("模型服务返回无效 JSON") from None
    if not isinstance(body, dict):
        raise ModelError("模型服务返回无效 JSON 对象")
    return body


def _schema_messages(messages, schema):
    if schema is None:
        return [dict(message) for message in messages]
    output = [dict(message) for message in messages]
    note = (
        "只输出一个 JSON 对象，必须符合以下 JSON Schema，不要代码围栏或额外说明。"
        + json.dumps(schema, ensure_ascii=False, separators=(",", ":"))
    )
    if output and output[0].get("role") == "system":
        output[0]["content"] = str(output[0].get("content", "")) + "\n" + note
    else:
        output.insert(0, {"role": "system", "content": note})
    return output


def _ollama_chat(
    messages,
    *,
    structured,
    schema,
    limit,
    temperature,
    timeout,
    ollama_url,
    ollama_model,
):
    url = ollama_endpoint() if ollama_url is None else ollama_url
    model = ollama_model_name() if ollama_model is None else ollama_model
    if not url or not model:
        raise ModelError("Ollama 未配置")
    payload = {
        "model": model,
        "think": False,
        **(
            {"format": schema if schema is not None else "json"}
            if structured or schema is not None
            else {}
        ),
        "stream": False,
        "keep_alive": "25m",
        "options": {
            "temperature": temperature,
            "num_predict": limit,
            "num_ctx": 4096,
        },
        "messages": _schema_messages(messages, schema)
        if schema is not None
        else messages,
    }
    body = _post(url.rstrip("/") + "/chat", payload, timeout=timeout)
    if body.get("done") is False:
        raise ModelError("Ollama 响应不完整")
    message = body.get("message")
    if not isinstance(message, dict):
        raise ModelError("Ollama 响应无效")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ModelError("Ollama 返回空内容")
    return ChatReply(
        text=content.strip(),
        input_tokens=int(body.get("prompt_eval_count") or 0),
        output_tokens=int(body.get("eval_count") or 0),
        model=str(body.get("model") or model),
    )


def _dsapi_chat(
    messages,
    *,
    structured,
    schema,
    limit,
    temperature,
    timeout,
):
    _validate_dsapi(_production(), chat=True)
    payload = {
        "model": dsapi_model_name(),
        "messages": _schema_messages(messages, schema),
        "temperature": temperature,
        "max_tokens": limit,
        "stream": False,
    }
    if structured or schema is not None:
        payload["response_format"] = {"type": "json_object"}
    body = _post(
        _endpoint(dsapi_base_url(), "chat/completions"),
        payload,
        headers={
            "Authorization": "Bearer " + dsapi_api_key(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        timeout=timeout,
    )
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelError("dsapi 返回空响应")
    choice = choices[0]
    if not isinstance(choice, dict):
        raise ModelError("dsapi 响应结构无效")
    message = choice.get("message")
    if not isinstance(message, dict):
        raise ModelError("dsapi 响应结构无效")
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(
            str(part.get("text", "")) if isinstance(part, dict) else str(part)
            for part in content
        )
    if not isinstance(content, str) or not content.strip():
        raise ModelError("dsapi 返回空内容")
    usage = body.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    return ChatReply(
        text=content.strip(),
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
        model=str(body.get("model") or dsapi_model_name()),
    )


def chat(
    messages,
    *,
    structured=False,
    schema=None,
    limit=420,
    temperature=0.15,
    timeout=None,
    ollama_url=None,
    ollama_model=None,
):
    provider = chat_provider()
    timeout = model_timeout() if timeout is None else timeout
    if provider == "off":
        raise ModelError("文本模型未启用")
    if provider == "ollama":
        return _ollama_chat(
            messages,
            structured=structured,
            schema=schema,
            limit=limit,
            temperature=temperature,
            timeout=timeout,
            ollama_url=ollama_url,
            ollama_model=ollama_model,
        )
    return _dsapi_chat(
        messages,
        structured=structured,
        schema=schema,
        limit=limit,
        temperature=temperature,
        timeout=timeout,
    )


def embedding(texts, *, model=None, timeout=45, ollama_url=None):
    if not texts:
        return EmbeddingReply([], 0, model or embed_model())
    provider = embed_provider()
    if provider == "off":
        raise ModelError("向量模型未启用")
    selected = model or embed_model()
    if not selected:
        raise ModelError("向量模型名未配置")
    if provider == "ollama":
        url = ollama_endpoint() if ollama_url is None else ollama_url
        if not url:
            raise ModelError("Ollama 未配置")
        body = _post(
            url.rstrip("/") + "/embed",
            {"input": texts, "model": selected, "keep_alive": "15m"},
            timeout=timeout,
        )
        vectors = body.get("embeddings")
        tokens = int(body.get("prompt_eval_count") or 0)
    else:
        _validate_dsapi(_production(), embed=True)
        body = _post(
            _endpoint(dsapi_base_url(), "embeddings"),
            {"model": selected, "input": texts},
            headers={
                "Authorization": "Bearer " + dsapi_api_key(),
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            timeout=timeout,
        )
        data = body.get("data")
        if not isinstance(data, list) or not all(
            isinstance(item, dict) for item in data
        ):
            raise ModelError("dsapi 向量响应无效")
        ordered = sorted(
            enumerate(data),
            key=lambda pair: int(pair[1].get("index", pair[0])),
        )
        vectors = [item.get("embedding") for _, item in ordered]
        usage = body.get("usage")
        tokens = int(
            (usage.get("prompt_tokens") if isinstance(usage, dict) else 0) or 0
        )
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ModelError("向量条数与请求不一致")
    return EmbeddingReply(vectors=vectors, input_tokens=tokens, model=selected)


def parse_json(text):
    value = text.strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        value = "\n".join(lines).strip()
    return json.loads(value)
