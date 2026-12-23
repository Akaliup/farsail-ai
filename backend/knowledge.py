"""Document ingestion and incremental chunk index. Authorization is enforced by the app."""

import json
import re
from io import BytesIO
from pathlib import PurePosixPath
from typing import Annotated
from uuid import uuid4
from zipfile import ZipFile

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from . import retrieval
from .eval_retrieval import evaluate
from .observability import trace
from .security import require_site
from .storage import setup_vectors
from .store import audit, db, dump, now, rows

router = APIRouter(prefix="/api/knowledge", tags=["知识检索"])
MAX_BYTES = 8 * 1024 * 1024
MAX_TEXT = 80000
MAX_DOCS = 40
FORMATS = ("pdf", "docx", "md", "txt")


def init(c):
    from .store import POLICIES

    # Only upgrade an unchanged, bundled procedure in pre-v2 workspaces.
    # User edits, removals and other titles remain authoritative.
    previous = "按近 14 天日均订单估算需求。库存覆盖不足采购交期与安全期之和时触发补货。扣除已在途数量，整箱按 10 件向上取整。交期前有缺口时先核对加急渠道。"
    if c.execute(
        "UPDATE docs SET body=?,created=? WHERE id=1 AND title=? AND body=?",
        (POLICIES[0][1], now(), POLICIES[0][0], previous),
    ).rowcount:
        audit(c, "*", "更新内置补货说明", "启用滚动回测与短序列回退规则")
    c.execute("""CREATE TABLE IF NOT EXISTS knowledge_evaluations(
        id TEXT PRIMARY KEY, created TEXT NOT NULL, report TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS knowledge_chunks(
        chunk_id TEXT PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE,
        ordinal INTEGER NOT NULL, body TEXT NOT NULL, fingerprint TEXT NOT NULL,
        embedding TEXT, model TEXT)""")
    c.execute(
        "CREATE INDEX IF NOT EXISTS ix_knowledge_doc ON knowledge_chunks(doc_id,ordinal)"
    )
    for d in rows(c, "SELECT id,title,body FROM docs"):
        index_document(c, d["id"], d["title"], d["body"])
    setup_vectors(c)


def add_document(c, title, body):
    if c.execute("SELECT count(*) FROM docs").fetchone()[0] >= MAX_DOCS:
        raise HTTPException(
            422, f"知识库已达 {MAX_DOCS} 篇上限，请更新同名文档或清理旧文档"
        )
    return c.execute(
        "INSERT INTO docs(title,body,created) VALUES(?,?,?)", (title, body, now())
    ).lastrowid


def index_document(c, doc_id, title, body):
    chunks = retrieval.split_document(doc_id, title, body)
    current = {
        r["chunk_id"]: r["ordinal"]
        for r in rows(
            c, "SELECT chunk_id,ordinal FROM knowledge_chunks WHERE doc_id=?", doc_id
        )
    }
    for part in chunks:
        old = current.pop(part.chunk_id, None)
        if old is None:
            c.execute(
                """INSERT INTO knowledge_chunks(chunk_id,doc_id,ordinal,body,fingerprint)
                          VALUES (?,?,?,?,?)""",
                (part.chunk_id, doc_id, part.ordinal, part.body, part.fingerprint),
            )
        elif old != part.ordinal:
            c.execute(
                "UPDATE knowledge_chunks SET ordinal=? WHERE chunk_id=?",
                (part.ordinal, part.chunk_id),
            )
    for key in current:
        c.execute("DELETE FROM knowledge_chunks WHERE chunk_id=?", (key,))
    return len(chunks)


def _docx(raw):
    from defusedxml.ElementTree import fromstring
    from docx import Document
    from docx.text.paragraph import Paragraph

    with ZipFile(BytesIO(raw)) as archive:
        parts = archive.infolist()
        if len(parts) > 1000 or sum(p.file_size for p in parts) > 32 * 1024 * 1024:
            raise HTTPException(413, "DOCX 解压后超过 32 MB 或文件项过多")
        if "word/document.xml" not in archive.namelist():
            raise HTTPException(422, "未找到 DOCX 正文")
        for part in parts:
            if part.filename.lower().endswith((".xml", ".rels")):
                fromstring(archive.read(part), forbid_dtd=True)
    doc = Document(BytesIO(raw))
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            yield block.text
        else:
            for row in block.rows:
                yield " | ".join(cell.text for cell in row.cells)


def _pdf(raw):
    from pypdf import PdfReader, apply_configuration

    if not raw.startswith(b"%PDF-"):
        raise HTTPException(422, "PDF 文件头无效")
    with apply_configuration(
        maximum_declared_stream_length=16_000_000,
        zlib_maximum_output_length=16_000_000,
        stream_decoding_work_maximum_length=48_000_000,
        page_tree_maximum_entries=1024,
    ):
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise HTTPException(422, "请上传未加密的 PDF")
        if len(reader.pages) > 160:
            raise HTTPException(413, "PDF 最多 160 页")
        for page in reader.pages:
            yield page.extract_text() or ""


def extract(filename, raw):
    ext = PurePosixPath(filename).suffix.lower().lstrip(".")
    if ext not in FORMATS:
        raise HTTPException(415, "仅支持 PDF、DOCX、MD、TXT 文件")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "单个知识文件最多 8 MB")
    try:
        pieces = (
            _pdf(raw)
            if ext == "pdf"
            else _docx(raw)
            if ext == "docx"
            else (raw.decode("utf-8-sig"),)
        )
        parts = []
        size = 0
        for value in pieces:
            if "\x00" in value:
                raise HTTPException(422, "检测到二进制内容，请确认文件格式")
            value = re.sub(
                r"\n{3,}", "\n\n", value.replace("\r\n", "\n").replace("\r", "\n")
            ).strip()
            if value:
                size += len(value) + (1 if parts else 0)
                if size > MAX_TEXT:
                    raise HTTPException(413, "正文超过 80,000 字符，请拆成多份文档")
                parts.append(value)
        if not parts:
            raise HTTPException(422, "没有可提取的正文，扫描件请先进行 OCR 识别")
        return "\n".join(parts)
    except HTTPException:
        raise
    except UnicodeError as exc:
        raise HTTPException(422, "请将文本转换为 UTF-8 编码后上传") from exc
    except Exception as exc:
        raise HTTPException(
            422, "文档无法解析，请检查格式、加密状态或损坏情况"
        ) from exc


@router.post("/upload")
def upload(
    file: Annotated[UploadFile, File()],
    title: str = Form(""),
    replace: bool = Form(False),
):
    filename = (file.filename or "").replace("\\", "/").split("/")[-1]
    name = title.strip() or PurePosixPath(filename).stem.strip()
    if not 1 <= len(name) <= 80 or any(ord(ch) < 32 for ch in name):
        raise HTTPException(422, "请指定 1 至 80 个字符的知识标题")
    body = extract(filename, file.file.read(MAX_BYTES + 1))
    with db(True) as c:
        old = c.execute("SELECT id,body FROM docs WHERE title=?", (name,)).fetchone()
        unchanged = bool(old and old["body"] == body)
        if old:
            doc_id = old["id"]
            if not unchanged:
                if not replace:
                    raise HTTPException(
                        409, "同名知识已存在，请更改文件名或明确选择更新"
                    )
                c.execute(
                    "UPDATE docs SET body=?,created=? WHERE id=?", (body, now(), doc_id)
                )
        else:
            doc_id = add_document(c, name, body)
        count = index_document(c, doc_id, name, body)
        if not unchanged:
            audit(
                c,
                "*",
                "更新知识" if old else "导入知识",
                f"{name} · {len(body)} 字符 · {count} 个片段",
            )
        return {
            "id": doc_id,
            "title": name,
            "chunks": count,
            "characters": len(body),
            "updated": bool(old and not unchanged),
            "unchanged": unchanged,
        }


@router.get("/status")
def status():
    with db() as c:
        selected = retrieval.embed_name()
        stats = c.execute(
            """SELECT count(*) AS chunks,count(CASE WHEN model=? AND embedding IS NOT NULL THEN 1 END) AS vectors
            FROM knowledge_chunks""",
            (selected,),
        ).fetchone()
        count = c.execute("SELECT count(*) FROM docs").fetchone()[0]
    ready = retrieval.semantic_ready()
    return {
        "documents": count,
        "chunks": stats["chunks"],
        "vectors": stats["vectors"],
        "model": selected,
        "formats": list(FORMATS),
        "semantic_enabled": ready,
        "capacity": MAX_DOCS,
        "engine": "BM25 + 向量 · RRF · 特征精排"
        if stats["vectors"] and ready
        else "BM25 · 特征精排",
        "chunk_size": retrieval.CHUNK_SIZE,
        "overlap": retrieval.OVERLAP,
    }


class Options(BaseModel):
    semantic: bool = True
    site: str = "US"


@router.post("/index")
def rebuild(request: Request, options: Options | None = None):
    options = options or Options()
    require_site(request, options.site)
    with db(True) as c:
        init(c)
        docs = rows(c, "SELECT * FROM docs ORDER BY id DESC")
    parts = retrieval.chunks_for(docs)
    if parts:
        retrieval.sparse_index(tuple(p.text for p in parts))
    warning = None
    if options.semantic and parts:
        try:
            with trace(options.site, "知识索引"):
                retrieval.ensure_vectors(parts)
        except ValueError as exc:
            warning = str(exc)
    result = status()
    if warning:
        result["warning"] = warning
    return result


@router.get("/evaluations")
def evaluations():
    with db() as c:
        reports = rows(
            c,
            "SELECT report FROM knowledge_evaluations ORDER BY created DESC,id DESC LIMIT 10",
        )
    return {"reports": [json.loads(row["report"]) for row in reports]}


@router.post("/evaluate")
def benchmark(request: Request, options: Options | None = None):
    options = options or Options()
    require_site(request, options.site)
    with trace(options.site, "知识检索评测"):
        result = evaluate(options.semantic)
    result.update(id=uuid4().hex, created=now())
    with db(True) as c:
        c.execute(
            "INSERT INTO knowledge_evaluations(id,created,report) VALUES(?,?,?)",
            (result["id"], result["created"], dump(result)),
        )
        c.execute("""DELETE FROM knowledge_evaluations WHERE id NOT IN
                     (SELECT id FROM knowledge_evaluations ORDER BY created DESC,id DESC LIMIT 10)""")
        metric = result["metrics"][-1]
        audit(
            c,
            "*",
            "知识检索评测",
            f"{result['engine']} · {metric['correct']}/{metric['total']}",
        )
    return result
