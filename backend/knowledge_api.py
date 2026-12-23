"""Shared operating procedures and store-scoped searches."""

import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from . import knowledge, retrieval
from .observability import span, trace
from .security import require_site
from .store import audit, db, rows

init = knowledge.init
router = APIRouter(tags=["知识库"])
router.include_router(knowledge.router)


class Document(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=knowledge.MAX_TEXT)


@router.post("/api/docs")
def save(data: Document):
    title, body = data.title.strip(), data.body.strip()
    if not title or not body or any(ord(ch) < 32 for ch in title) or "\x00" in body:
        raise HTTPException(422, "请填写有效的标题和正文")
    with db(True) as c:
        if c.execute("SELECT 1 FROM docs WHERE title=?", (title,)).fetchone():
            raise HTTPException(422, "标题已存在，请通过导入文件明确更新同名文档")
        doc_id = knowledge.add_document(c, title, body)
        count = knowledge.index_document(c, doc_id, title, body)
        audit(c, "*", "新增知识", title)
    return {"ok": True, "id": doc_id, "chunks": count}


@router.delete("/api/docs/{doc_id}")
def remove(doc_id: int):
    with db(True) as c:
        if not c.execute("DELETE FROM docs WHERE id=?", (doc_id,)).rowcount:
            raise HTTPException(404, "文档不存在")
        audit(c, "*", "删除知识", f"#{doc_id}")
    return {"ok": True}


class Ask(BaseModel):
    site: Literal["US", "GB", "DE", "MY"]
    text: str = Field(min_length=1, max_length=300)
    semantic: bool = True


@router.post("/api/search")
def search(data: Ask, request: Request):
    require_site(request, data.site)
    query = data.text.strip()
    if not query:
        raise HTTPException(422, "请填写检索问题")
    start = time.monotonic()
    with trace(data.site, "知识检索"):
        with span("读取文档快照"), db() as c:
            docs = rows(c, "SELECT * FROM docs ORDER BY id DESC")
        results, mode = retrieval.retrieve(query, docs, data.semantic)
    return {
        "docs": results,
        "engine": mode,
        "abstained": not results,
        "latency_ms": round((time.monotonic() - start) * 1000),
    }
