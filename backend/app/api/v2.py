"""首页2。UUID 全部在登录账号的 PostgreSQL 工作区内查询。"""
from typing import Annotated, Literal
from uuid import UUID
from urllib.parse import quote

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.database import execute, get_conn, query, query_one
from app.services.template_docx import MAX_SIZE, VARIABLE, parse_docx

router = APIRouter(prefix="/api/v2", tags=["首页2与投标模板库"])
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
LotName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Category = Literal["company", "owner", "sample", "section"]


class Project(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: Name
    kind: str = Field("", max_length=80)
    description: str = Field("", max_length=3000)


class NewProject(Project):
    lots: list[LotName] = Field(default_factory=list, max_length=100)


class NewLot(BaseModel):
    name: LotName


class LotUpdate(BaseModel):
    stage: int = Field(ge=1, le=6)
    version_id: UUID | None
    name: LotName


class Block(BaseModel):
    text: str = Field(min_length=1, max_length=100000)
    level: int = Field(ge=0, le=9)
    table: bool = False
    mode: Literal["fixed", "variable", "ai", "manual"]


class Draft(BaseModel):
    revision: int
    blocks: list[Block] = Field(min_length=1, max_length=10000)
    publish: bool = False


class Availability(BaseModel):
    active: bool


def required(row):
    if not row:
        raise HTTPException(404, "记录不存在或无权访问")
    return row


def project(pid):
    return required(query_one("SELECT * FROM v2_project WHERE id=%s", (pid,)))


LOT_SQL = """SELECT l.*, v.number, t.name AS template_name, t.id AS template_id, t.active
             FROM v2_lot l LEFT JOIN v2_template_version v ON v.id=l.version_id
             LEFT JOIN v2_template t ON t.id=v.template_id """


@router.get("/projects")
def list_projects():
    items = query("SELECT * FROM v2_project ORDER BY updated_at DESC")
    by_id = {p["id"]: [] for p in items}
    for lot in query(LOT_SQL + " ORDER BY l.position"):
        if lot["project_id"] in by_id:
            by_id[lot["project_id"]].append(lot)
    return [dict(p, lots=by_id[p["id"]]) for p in items]


@router.get("/projects/{pid}")
def get_project(pid: UUID):
    return dict(project(pid), lots=query(LOT_SQL + " WHERE l.project_id=%s ORDER BY l.position", (pid,)))


@router.post("/projects")
def create_project(data: NewProject):
    names = data.lots or ["全项目（不分标段）"]
    if len(set(names)) != len(names):
        raise HTTPException(422, "标段名称不能重复")
    with get_conn().transaction():
        pid = execute("INSERT INTO v2_project(name,kind,description) VALUES (%s,%s,%s) RETURNING id",
                      (data.name, data.kind, data.description))
        for idx, name in enumerate(names):
            execute("INSERT INTO v2_lot(project_id,position,name) VALUES (%s,%s,%s)", (pid, idx, name))
    return {"id": pid}


@router.put("/projects/{pid}")
def update_project(pid: UUID, data: Project):
    with get_conn().transaction():
        old=required(query_one("SELECT name FROM v2_project WHERE id=%s FOR UPDATE",(pid,)))
        execute("UPDATE v2_project SET name=%s, kind=%s, description=%s, updated_at=now() WHERE id=%s",
                (data.name, data.kind, data.description, pid))
        if old["name"] != data.name:
            execute("UPDATE v2_lot SET stage=1 WHERE project_id=%s",(pid,))
            execute("""UPDATE v2_workflow SET read_at=NULL,planned_at=NULL,revision=revision+1
                       WHERE lot_id IN (SELECT id FROM v2_lot WHERE project_id=%s)""",(pid,))
    return {"ok": True}


@router.delete("/projects/{pid}")
def delete_project(pid: UUID):
    required(execute("DELETE FROM v2_project WHERE id=%s", (pid,)))
    return {"ok": True}


def lock_project(pid):
    required(execute("UPDATE v2_project SET updated_at=now() WHERE id=%s", (pid,)))


@router.post("/projects/{pid}/lots")
def add_lot(pid: UUID, data: NewLot):
    with get_conn().transaction():
        lock_project(pid)
        lots = query("SELECT name FROM v2_lot WHERE project_id=%s", (pid,))
        if len(lots) >= 100 or any(r["name"] == data.name for r in lots):
            raise HTTPException(409, "标段名称重复或已达到 100 个标段")
        return {"id": execute("INSERT INTO v2_lot(project_id,position,name) VALUES (%s,%s,%s) RETURNING id",
                              (pid, len(lots), data.name))}


@router.put("/projects/{pid}/lots/{lid}")
def update_lot(pid: UUID, lid: UUID, data: LotUpdate):
    with get_conn().transaction():
        lock_project(pid)
        row = required(query_one("SELECT version_id,name,stage FROM v2_lot WHERE id=%s AND project_id=%s", (lid, pid)))
        if query_one("SELECT 1 FROM v2_lot WHERE project_id=%s AND name=%s AND id<>%s", (pid, data.name, lid)):
            raise HTTPException(409, "标段名称重复")
        if data.version_id and data.version_id != row["version_id"]:
            required(query_one("""SELECT t.id FROM v2_template_version v JOIN v2_template t ON t.id=v.template_id
                WHERE v.id=%s AND v.published_at IS NOT NULL AND t.active
                AND (t.scope_id IS NULL OR t.scope_id=%s) FOR SHARE OF t""", (data.version_id, pid)))
        stage = data.stage
        if query_one("SELECT 1 FROM v2_workflow WHERE lot_id=%s", (lid,)):
            stage = row["stage"]
            if data.name != row["name"]:
                execute("UPDATE v2_workflow SET read_at=NULL,planned_at=NULL,revision=revision+1 WHERE lot_id=%s", (lid,))
                stage = 1
            elif data.version_id != row["version_id"]:
                execute("UPDATE v2_workflow SET planned_at=NULL,revision=revision+1 WHERE lot_id=%s", (lid,))
                stage = min(stage, 2)
        execute("UPDATE v2_lot SET name=%s, stage=%s, version_id=%s WHERE id=%s AND project_id=%s",
                (data.name, stage, data.version_id, lid, pid))
    return {"ok": True}


@router.get("/templates")
def list_templates():
    return query("""SELECT t.*, p.name AS scope_name,
        (SELECT jsonb_agg(jsonb_build_object('id',v.id,'number',v.number,'published_at',v.published_at,
         'filename',v.filename,'count',jsonb_array_length(v.blocks)) ORDER BY v.number DESC)
         FROM v2_template_version v WHERE v.template_id=t.id) AS versions
        FROM v2_template t LEFT JOIN v2_project p ON p.id=t.scope_id ORDER BY t.updated_at DESC""")


def add_version(tid, number, file):
    if not file.filename or not file.filename.lower().endswith(".docx"):
        raise HTTPException(422, "仅支持 .docx 文件")
    data = file.file.read(MAX_SIZE + 1)
    blocks = parse_docx(data)
    return execute("""INSERT INTO v2_template_version(template_id,number,filename,original,blocks)
                      VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                   (tid, number, file.filename, data, Jsonb(blocks)))


@router.post("/templates")
def upload_template(file: UploadFile, name: Annotated[Name, Form()], category: Annotated[Category, Form()],
                    kind: str = Form("", max_length=80), scope_id: UUID | None = Form(None)):
    if category == "owner" and not scope_id:
        raise HTTPException(422, "招标人指定模板须选择所属项目")
    with get_conn().transaction():
        if scope_id:
            required(query_one("SELECT id FROM v2_project WHERE id=%s FOR KEY SHARE", (scope_id,)))
        tid = execute("INSERT INTO v2_template(name,category,kind,scope_id) VALUES (%s,%s,%s,%s) RETURNING id",
                      (name, category, kind.strip(), scope_id))
        return {"id": tid, "version_id": add_version(tid, 1, file)}


@router.patch("/templates/{tid}")
def toggle_template(tid: UUID, data: Availability):
    required(execute("UPDATE v2_template SET active=%s,updated_at=now() WHERE id=%s", (data.active, tid)))
    return {"ok": True}


@router.post("/templates/{tid}/versions")
def create_version(tid: UUID, file: UploadFile | None = File(None)):
    with get_conn().transaction():
        required(execute("UPDATE v2_template SET updated_at=now() WHERE id=%s AND active", (tid,)))
        last = required(query_one("""SELECT id, number, published_at FROM v2_template_version
                                     WHERE template_id=%s ORDER BY number DESC LIMIT 1""", (tid,)))
        if not last["published_at"]:
            raise HTTPException(409, "已有草稿，请继续校对")
        if file:
            vid = add_version(tid, last["number"] + 1, file)
        else:
            vid = execute("""INSERT INTO v2_template_version(template_id,number,filename,original,blocks)
                SELECT template_id,number+1,filename,original,blocks FROM v2_template_version
                WHERE id=%s RETURNING id""", (last["id"],))
        return {"version_id": vid}


@router.get("/versions/{vid}/original")
def download_original(vid: UUID, request: Request):
    if not request.state.user["can_export"]:
        raise HTTPException(403, "未授权下载模板原件")
    row = required(query_one("SELECT filename, original FROM v2_template_version WHERE id=%s", (vid,)))
    filename = quote(row["filename"].replace("\\", "/").split("/")[-1], safe="")
    return Response(content=row["original"],
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"})


@router.delete("/versions/{vid}")
def discard_draft(vid: UUID, revision: int):
    with get_conn().transaction():
        tid = required(query_one("SELECT template_id FROM v2_template_version WHERE id=%s", (vid,)))["template_id"]
        required(execute("UPDATE v2_template SET updated_at=now() WHERE id=%s", (tid,)))
        if not execute("DELETE FROM v2_template_version WHERE id=%s AND revision=%s AND published_at IS NULL",
                       (vid, revision)):
            raise HTTPException(409, "只能删除未经其他人修改的草稿")
        execute("""DELETE FROM v2_template WHERE id=%s AND NOT EXISTS
                   (SELECT 1 FROM v2_template_version WHERE template_id=%s)""", (tid, tid))
    return {"ok": True}


@router.get("/versions/{vid}")
def version(vid: UUID):
    return required(query_one("""SELECT v.id,v.template_id,v.number,v.filename,v.blocks,v.revision,v.published_at,
           t.name,t.category,t.kind,t.active FROM v2_template_version v
           JOIN v2_template t ON t.id=v.template_id WHERE v.id=%s""", (vid,)))


@router.put("/versions/{vid}")
def save_version(vid: UUID, data: Draft):
    if sum(len(b.text) for b in data.blocks) > 2_000_000:
        raise HTTPException(413, "模板内容过长")
    for i, b in enumerate(data.blocks, 1):
        if not b.text.strip() or "\x00" in b.text:
            raise HTTPException(422, f"第 {i} 段内容无效")
        if data.publish and b.mode == "variable" and not any(
                next(x for x in m.groups() if x is not None).strip() for m in VARIABLE.finditer(b.text)):
            raise HTTPException(422, f"第 {i} 段缺少变量，请使用【项目名称】等占位符")
    with get_conn().transaction():
        tid = required(query_one("SELECT template_id FROM v2_template_version WHERE id=%s", (vid,)))["template_id"]
        required(execute("UPDATE v2_template SET updated_at=now() WHERE id=%s AND active", (tid,)))
        if not execute("""UPDATE v2_template_version SET blocks=%s,revision=revision+1,
                published_at=CASE WHEN %s THEN now() ELSE NULL END
                WHERE id=%s AND revision=%s AND published_at IS NULL""",
                (Jsonb([b.model_dump() for b in data.blocks]), data.publish, vid, data.revision)):
            raise HTTPException(409, "版本已发布或已被修改，请刷新核对")
        return version(vid)
