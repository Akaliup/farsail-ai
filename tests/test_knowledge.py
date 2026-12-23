import json
from io import BytesIO

import numpy as np
import pytest
from docx import Document
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from backend import agents, knowledge, main, model_gateway, retrieval, store


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB", tmp_path / "knowledge.db")
    monkeypatch.setattr(store, "PG_URL", "")
    monkeypatch.setattr(agents, "URL", "")
    monkeypatch.setattr(main, "READ_ONLY", False)
    with TestClient(main.app) as app:
        yield app


def test_regression_and_abstention(client):
    response = client.post("/api/knowledge/evaluate", json={"semantic": False})
    assert response.status_code == 200
    report = response.json()
    assert report["size"] >= 28 and report["negatives"] >= 8
    assert report["metrics"][-1]["accuracy"] >= 90
    assert report["metrics"][-1]["rejection_rate"] >= 90
    assert client.get("/api/knowledge/evaluations").json()["reports"][0] == report
    assert client.post(
        "/api/search", json={"site": "US", "text": "员工年假可以休几天"}
    ).json()["abstained"]
    hit = client.post(
        "/api/search", json={"site": "US", "text": "ACoS 超过目标怎么办"}
    ).json()["docs"][0]
    assert hit["title"] == store.POLICIES[1][0]
    assert hit["bm25"] > 0 and hit["cosine"] is None
    assert hit["rrf"] > 0 and hit["lexical_rank"]
    assert (
        client.post("/api/search", json={"site": "US", "text": "   "}).status_code
        == 422
    )


def test_docx_text_and_tables_and_pdf_text():
    content = Document()
    content.add_paragraph("复检记录")
    table = content.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "批次"
    table.cell(0, 1).text = "WH-100"
    raw = BytesIO()
    content.save(raw)
    assert knowledge.extract("A.Docx", raw.getvalue()) == "复检记录\n批次 | WH-100"
    writer = PdfWriter()
    page = writer.add_blank_page(400, 400)
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 12 300 Td (Inspection standard) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    font = DictionaryObject(
        {
            NameObject(k): NameObject(v)
            for k, v in {
                "/Type": "/Font",
                "/Subtype": "/Type1",
                "/BaseFont": "/Helvetica",
            }.items()
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    raw = BytesIO()
    writer.write(raw)
    assert knowledge.extract("a.pdf", raw.getvalue()) == "Inspection standard"
    assert (
        knowledge.extract("a.MD", b"\xef\xbb\xbf# Orders\r\nitem") == "# Orders\nitem"
    )


@pytest.mark.parametrize(
    ("name", "raw", "code"),
    [
        ("bad.docx", b"bad", 422),
        ("bad.pdf", b"", 422),
        ("unknown.zip", b"test", 415),
        ("a.txt", b"\xff", 422),
        ("a.md", b"\x00", 422),
        ("a.txt", b"a" * 80001, 413),
    ],
)
def test_invalid_files(name, raw, code):
    with pytest.raises(HTTPException) as error:
        knowledge.extract(name, raw)
    assert error.value.status_code == code


def test_incremental_index_reuses_vectors_and_deletes_stale_chunks(client, monkeypatch):
    first = "物流发货前核对地址。" * 70
    last = "WH-100 拉链复检标准"

    def upload(body, replace=False):
        return client.post(
            "/api/knowledge/upload",
            files={"file": ("交运指南.txt", body.encode())},
            data={"replace": str(replace)},
        )

    r = upload(first + last).json()
    assert r["chunks"] > 1
    assert upload(first + last).json()["unchanged"]
    assert upload(first + "变更").status_code == 409
    calls = []

    def encoder(texts):
        calls.extend(texts)
        return [np.array([1.0, 0.0]) for _ in texts]

    monkeypatch.setattr(retrieval, "embed", encoder)
    assert (
        client.post("/api/knowledge/index", json={}).json()["vectors"]
        == r["chunks"] + 4
    )
    calls.clear()
    assert upload(first + "新包装复检标准", True).json()["updated"]
    client.post("/api/knowledge/index", json={}).raise_for_status()
    assert len(calls) == 1 and "新包装" in calls[0]
    assert (
        client.post(
            "/api/search", json={"site": "US", "text": "WH-100 拉链复检标准"}
        ).json()["docs"]
        == []
    )
    hits = client.post(
        "/api/search", json={"site": "US", "text": "新包装复检标准"}
    ).json()["docs"]
    assert hits[0]["id"] == r["id"] and hits[0]["chunk"] > 1
    client.delete("/api/docs/" + str(r["id"])).raise_for_status()
    assert client.get("/api/knowledge/status").json()["chunks"] == 4


def test_dense_retrieval_and_fallback(client, monkeypatch):
    monkeypatch.setattr(agents, "URL", "http://model.invalid/api/")
    monkeypatch.setattr(retrieval, "EMBED", "test-embed")
    monkeypatch.setattr(retrieval, "_retry_at", 0)

    def encode(url, json, timeout, allow_redirects):
        class Response:
            status_code = 200

            def json(self):
                return {
                    "embeddings": [
                        [1.0, 0.0] if ("货" in t or "断供" in t) else [0.0, 1.0]
                        for t in json["input"]
                    ],
                    "prompt_eval_count": len(json["input"]),
                }

        return Response()

    monkeypatch.setattr(model_gateway.requests, "post", encode)
    hit = client.post("/api/search", json={"site": "US", "text": "断供"}).json()[
        "docs"
    ][0]
    assert hit["cosine"] == 1 and hit["semantic_rank"] == 1 and hit["bm25"] == 0
    with store.db() as c:
        record = c.execute("SELECT * FROM traces WHERE name='知识检索'").fetchone()
        assert record["input_tokens"] == 5
        assert any(v["name"] == "向量编码" for v in json.loads(record["events"]))

    def offline(*args, **kwargs):
        raise model_gateway.requests.Timeout()

    monkeypatch.setattr(model_gateway.requests, "post", offline)
    res = client.post("/api/search", json={"site": "US", "text": "FBA 补货"}).json()
    assert res["docs"][0]["cosine"] is None and "向量" not in res["engine"]
