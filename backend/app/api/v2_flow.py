"""首页2 S1/S2。按登录账号、项目、标段三重限定，写入时校验修订号。"""
from typing import Annotated, Literal
from uuid import UUID
from urllib.parse import quote
from io import BytesIO

from fastapi import APIRouter, HTTPException, UploadFile, Form, Request, Response
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, StringConstraints

from app.api.v2 import required, lock_project
from app.core.database import query, query_one, get_conn, execute
from app.core.workspace import ai_allowed
from app.services.template_docx import MAX_SIZE
from app.services.v2_read import parse_source, local_extract, chunks, mentions
from app.services.v2_plan import differences, distribute_batch, response_batch, start_automatic_plan
from app.graphs.v2 import progress, run

router = APIRouter(prefix="/api/v2/projects/{pid}/lots/{lid}", tags=["首页2 · 智能读标与编制策划"])
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
Kind = Literal["tender", "addendum", "support"]


class Change(BaseModel):
    revision: int


class Item(BaseModel):
    id: UUID
    source: UUID
    line: int = Field(ge=0)
    kind: Literal["fact","score","requirement","heading"]
    title: Label
    value: str = Field("", max_length=3000)
    points: float | None = Field(None, ge=0, le=1000)
    origin: Literal["规则","AI","人工"] = "人工"
    accepted: bool = True


class Reading(Change):
    items: list[Item] = Field(max_length=5000)
    confirm: bool = False


class Chapter(BaseModel):
    id: UUID
    level: int = Field(ge=1, le=9)
    title: Label
    origin: str = Field("人工", max_length=24)


class Outline(Change):
    chapters: list[Chapter] = Field(min_length=1, max_length=1000)

    def check_levels(self):
        prev = 0
        for c in self.chapters:
            if c.level > prev+1:
                raise HTTPException(422, "目录应从一级标题开始，不能跳级")
            prev = c.level


class MatrixBatch(Outline):
    item_ids: list[UUID] = Field(min_length=1, max_length=32)


class Planning(Outline):
    mapping: dict[UUID, list[UUID]]
    note: str = Field("", max_length=3000)
    confirm: bool = False


def lot_info(pid, lid):
    return required(query_one("""SELECT l.name,l.id,l.stage,l.version_id,p.name AS project_name,
        v.number,t.name AS template_name FROM v2_lot l JOIN v2_project p ON p.id=l.project_id
        LEFT JOIN v2_template_version v ON v.id=l.version_id LEFT JOIN v2_template t ON t.id=v.template_id
        WHERE l.project_id=%s AND l.id=%s""", (pid,lid)))


def state(pid, lid, revision=None, lock=False):
    if lock:
        lock_project(pid)
    lot = lot_info(pid, lid)
    if lock:
        execute("INSERT INTO v2_workflow(lot_id) VALUES (%s) ON CONFLICT DO NOTHING", (lid,))
    flow = query_one("SELECT * FROM v2_workflow WHERE lot_id=%s", (lid,)) or dict(
        revision=0, items=[], read_at=None, plan={}, planned_at=None)
    if revision is not None and flow["revision"] != revision:
        raise HTTPException(409, "标段资料已变化，请刷新后重新核对")
    return lot, flow


def template(lot):
    if not lot["version_id"]:
        return []
    blocks = query_one("SELECT blocks FROM v2_template_version WHERE id=%s", (lot["version_id"],))["blocks"]
    return [r for r in blocks if r["level"]]


def current(items):
    return [i for i in items if i["accepted"]]


def reset_read(lid, items, confirmed=False):
    if len(items) > 5000:
        raise HTTPException(422, "识别条目超过 5000 条，请拆分材料")
    execute("""UPDATE v2_workflow SET revision=revision+1, items=%s,
            read_at=CASE WHEN %s THEN now() ELSE NULL END, planned_at=NULL WHERE lot_id=%s""",
            (Jsonb(items), confirmed, lid))
    execute("UPDATE v2_lot SET stage=%s WHERE id=%s", (progress(read=confirmed), lid))


def require_ai():
    if not ai_allowed.get():
        raise HTTPException(403, "未授权调用 AI")


def check_read(flow):
    if not flow["read_at"]:
        raise HTTPException(409, "请先确认读标结果")


def documents(lid):
    return query("""SELECT id,filename,kind,segments,warnings,created_at FROM v2_source
                    WHERE lot_id=%s ORDER BY created_at,id""", (lid,))


@router.get("/workflow")
def get_workflow(pid: UUID, lid: UUID):
    with get_conn().transaction():
        required(query_one("SELECT id FROM v2_project WHERE id=%s FOR SHARE", (pid,)))
        lot, flow = state(pid, lid)
        docs = documents(lid)
        for doc in docs:
            lines = doc.pop("segments")
            doc["count"] = len(lines)
            doc["batches"] = len(chunks(lines, lot["name"]))
            doc["lots"] = list(dict.fromkeys(c for r in lines for c in mentions(r["text"])))[:100]
        plan = flow["plan"]
        return dict(**flow, documents=docs, lot=lot, differences=differences(
            current(flow["items"]), plan.get("chapters", []), template(lot)) if plan else [])


@router.post("/sources")
def upload_source(pid: UUID, lid: UUID, file: UploadFile, kind: Annotated[Kind, Form()], revision: int = Form()):
    lot, _ = state(pid, lid, revision)
    data = file.file.read(MAX_SIZE+1)
    filename = (file.filename or "").replace("\\", "/").split("/")[-1]
    lines, warnings = parse_source(filename, data)
    with get_conn().transaction():
        _, flow = state(pid,lid,revision,True)
        sid = execute("""INSERT INTO v2_source(lot_id,kind,filename,original,segments,warnings)
                         VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                      (lid,kind,filename,data,Jsonb(lines),Jsonb(warnings)))
        found = local_extract(sid, lines, lot["name"])
        reset_read(lid, flow["items"] + found)
    return {"id":sid, "added":len(found)}


@router.get("/sources/{sid}")
def view_source(pid: UUID, lid: UUID, sid: UUID):
    lot_info(pid,lid)
    return required(query_one("SELECT filename,segments FROM v2_source WHERE lot_id=%s AND id=%s", (lid,sid)))


@router.delete("/sources/{sid}")
def delete_source(pid: UUID, lid: UUID, sid: UUID, revision: int):
    with get_conn().transaction():
        _, flow = state(pid,lid,revision,True)
        required(execute("DELETE FROM v2_source WHERE lot_id=%s AND id=%s", (lid,sid)))
        reset_read(lid, [i for i in flow["items"] if i["source"] != str(sid)])
    return {"ok": True}


@router.post("/sources/{sid}/extract")
def improve(pid: UUID, lid: UUID, sid: UUID, data: Change, batch: int = 0):
    require_ai()
    lot, _ = state(pid,lid,data.revision)
    doc = view_source(pid,lid,sid)
    batches = chunks(doc["segments"], lot["name"])
    if not 0 <= batch < len(batches):
        raise HTTPException(422, "所选分段不存在")
    found, rejected = run(pid,lid,"S1","extract",dict(source=sid,batch=batches[batch],lot=lot["name"]),doc["filename"])
    with get_conn().transaction():
        _, flow = state(pid,lid,data.revision,True)
        items = flow["items"]
        seen = {(i["source"],i["line"],i["kind"],i["title"]) for i in items}
        added = 0
        for i in found:
            key = (i["source"],i["line"],i["kind"],i["title"])
            if key not in seen:
                seen.add(key)
                items.append(i)
                added += 1
        if added:
            reset_read(lid, items)
    return {"added":added, "rejected":rejected, "revision":data.revision+int(added>0)}


@router.put("/reading")
def save_reading(pid: UUID, lid: UUID, body: Reading):
    with get_conn().transaction():
        state(pid,lid,body.revision,True)
        docs = query("SELECT id,kind,jsonb_array_length(segments) AS n FROM v2_source WHERE lot_id=%s", (lid,))
        limits = {d["id"]:d["n"] for d in docs}
        if len({i.id for i in body.items}) != len(body.items):
            raise HTTPException(422, "条目编号重复")
        facts = {}
        for r in body.items:
            if r.source not in limits or r.line >= limits[r.source]:
                raise HTTPException(422, "条目必须关联本标段有效原文")
            if not body.confirm or not r.accepted:
                continue
            if r.kind == "fact":
                if not r.value.strip() or facts.setdefault(r.title,r.value.strip()) != r.value.strip():
                    raise HTTPException(422, f"「{r.title}」缺值或有冲突，请核对补遗并取消采纳旧值")
            if r.kind == "score" and r.points is None:
                raise HTTPException(422, "请填写已采纳评分项的分值")
        if body.confirm and (not any(d["kind"]=="tender" for d in docs) or not any(i.accepted for i in body.items)):
            raise HTTPException(422, "请上传招标文件，并至少核对采纳一条内容")
        reset_read(lid, [r.model_dump(mode="json") for r in body.items], body.confirm)
    return {"ok":True}


@router.post("/recommend")
def propose(pid: UUID, lid: UUID, body: Change, ai: bool=False):
    if ai:
        require_ai()
    lot, flow = state(pid,lid,body.revision)
    check_read(flow)
    items = current(flow["items"])
    headings = template(lot)
    plan = run(pid,lid,"S2","plan",dict(lot=lot["name"],items=items,template=headings,ai=ai),
               " ".join(i["title"] for i in items if i["kind"]=="heading")[:2000],ai=ai)
    return dict(**plan,differences=differences(items,plan["chapters"],headings))


@router.post("/matrix")
def suggest_matrix(pid: UUID, lid: UUID, body: MatrixBatch):
    require_ai()
    lot, flow = state(pid,lid,body.revision)
    check_read(flow)
    body.check_levels()
    if len({c.id for c in body.chapters}) != len(body.chapters):
        raise HTTPException(422, "目录编号重复，请重新核对")
    available = {r["id"]:r for r in current(flow["items"]) if r["kind"] in ("score","requirement")}
    ids = [str(i) for i in body.item_ids]
    if len(set(ids)) != len(ids) or any(i not in available for i in ids):
        raise HTTPException(422, "请选择本标段已采纳且不重复的评分项或招标要求")
    chapters = [c.model_dump(mode="json") for c in body.chapters]
    mapping = run(pid,lid,"S2","matrix",dict(lot=lot["name"],chapters=chapters,
                  targets=[available[i] for i in ids]), " ".join(c["title"] for c in chapters)[:2000])
    return {"mapping":mapping}


def store_plan(lid, plan, complete):
    execute("""UPDATE v2_workflow SET plan=%s, revision=revision+1,
               planned_at=CASE WHEN %s THEN now() ELSE NULL END WHERE lot_id=%s""",
            (Jsonb(plan),complete,lid))
    execute("UPDATE v2_lot SET stage=%s WHERE id=%s", (progress(read=True,planned=complete),lid))


@router.post("/auto-plan")
def auto_plan(pid: UUID, lid: UUID, body: Change):
    """每次推进一批。模型运行期间不持锁，写入时重新校验标段修订号。"""
    lot, flow = state(pid,lid,body.revision)
    check_read(flow)
    if flow["planned_at"]:
        return {"complete":True,"revision":body.revision}
    items = current(flow["items"])
    targets = [r for r in items if r["kind"] in ("score","requirement")]
    plan = flow["plan"]
    if plan.get("automation",{}).get("revision") != body.revision:
        version = str(lot["version_id"]) if lot["version_id"] else None
        plan = start_automatic_plan(items, template(lot), plan, version)
    auto = plan["automation"]
    chapters = plan["chapters"]
    def suggest(rows):
        return run(pid,lid,"S2","matrix",dict(lot=lot["name"],chapters=chapters,targets=rows),
                   " ".join(c["title"] for c in chapters)[:2000])
    use_ai = ai_allowed.get() and auto["failed_batches"] < 2
    batch = response_batch(targets, plan["mapping"])
    distribute_batch(plan, batch, suggest if use_ai else None)
    complete = all(plan["mapping"].get(r["id"]) or r["id"] in auto["scopes"] for r in targets)
    auto["revision"] = body.revision+1
    with get_conn().transaction():
        state(pid,lid,body.revision,True)
        store_plan(lid, plan, complete)
    return dict(complete=complete, revision=auto["revision"], processed=len(plan["mapping"]), total=len(targets))


@router.put("/plan")
def save_plan(pid: UUID, lid: UUID, body: Planning):
    with get_conn().transaction():
        lot, flow = state(pid,lid,body.revision,True)
        check_read(flow)
        items = current(flow["items"])
        required_ids = {UUID(i["id"]) for i in items if i["kind"] in ("score","requirement")}
        ids = {c.id for c in body.chapters}
        if len(ids)!=len(body.chapters) or not set(body.mapping).issubset(required_ids):
            raise HTTPException(422, "目录或矩阵编号无效，请重新核对")
        for refs in body.mapping.values():
            if not set(refs).issubset(ids) or len(set(refs))!=len(refs):
                raise HTTPException(422, "分配的章节不存在或重复")
        plan = body.model_dump(mode="json",exclude={"revision","confirm"})
        plan["version_id"] = str(lot["version_id"]) if lot["version_id"] else None
        if body.confirm:
            body.check_levels()
            if any(not body.mapping.get(i) for i in required_ids):
                raise HTTPException(422, "仍有评分项或招标要求未分配章节")
            notes = differences(items,plan["chapters"],template(lot))
            if notes and not body.note.strip():
                raise HTTPException(422, "存在目录差异，请先填写处理说明")
        store_plan(lid, plan, body.confirm)
    return {"ok":True}


def export_permission(request):
    if not request.state.user["can_export"]:
        raise HTTPException(403, "未授权导出")


@router.get("/sources/{sid}/file")
def download_source(pid: UUID, lid: UUID, sid: UUID, request: Request):
    export_permission(request)
    lot_info(pid,lid)
    row = required(query_one("SELECT filename,original FROM v2_source WHERE lot_id=%s AND id=%s", (lid,sid)))
    return Response(row["original"],media_type="application/octet-stream",
                    headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(row["filename"],safe="")})


@router.get("/report")
def report(pid: UUID, lid: UUID, request: Request):
    export_permission(request)
    with get_conn().transaction():
        required(query_one("SELECT id FROM v2_project WHERE id=%s FOR SHARE",(pid,)))
        lot, flow = state(pid,lid)
        check_read(flow)
        docs = {str(d["id"]):d for d in documents(lid)}
    book = Workbook()
    book.remove(book.active)

    def sheet(name, labels, rows, widths):
        ws = book.create_sheet(name)
        ws.append(labels)
        ws.freeze_panes = "A2"
        for i, cell in enumerate(ws[1]):
            cell.font = Font(color="FFFFFF", bold=True)
            cell.fill = PatternFill("solid", fgColor="215389")
            ws.column_dimensions[cell.column_letter].width = widths[i]
        for data in rows:
            ws.append(data)
            for c in ws[ws.max_row]:
                if c.data_type == "f":
                    c.data_type = "s"
        ws.auto_filter.ref = ws.dimensions

    items = current(flow["items"])
    plan = flow["plan"]
    chapters = {c["id"]:c["title"] for c in plan.get("chapters",[])}
    sheet("读标报告",["核对内容","结果"],[
        ["项目",lot["project_name"]],["标段",lot["name"]],["读标确认",str(flow["read_at"])],
        ["文件数",len(docs)],["采纳评分项满分合计",round(sum(i["points"] or 0 for i in items if i["kind"]=="score"),2)],
        ["模板",f'{lot["template_name"]} V{lot["number"]}' if lot["number"] else "未绑定"],
        ["策划状态",("自动完成" if plan.get("automation") else "已确认") if flow["planned_at"] else "待完成"],
        ["差异处理",plan.get("note","") if flow["planned_at"] else ""]],[28,80])
    kinds = {"fact":"工程事实","score":"评分项","requirement":"招标要求","heading":"指定目录"}
    def detail(r):
        doc = docs[r["source"]]
        line = doc["segments"][r["line"]]
        refs = plan.get("mapping",{}).get(r["id"],[]) if flow["planned_at"] else []
        scope = plan.get("automation",{}).get("scopes",{}).get(r["id"],"") if flow["planned_at"] else ""
        return [kinds[r["kind"]],r["title"],r["value"],r["points"],doc["filename"],line["loc"],
                line["text"],scope or "、".join(chapters[x] for x in refs)]
    for name, values in [("事实表", [r for r in items if r["kind"]=="fact"]),
                         ("响应矩阵",[r for r in items if r["kind"] in ("score","requirement")]),
                         ("指定目录",[r for r in items if r["kind"]=="heading"]),
                         ("未采纳记录",[r for r in flow["items"] if not r["accepted"]])]:
        sheet(name,["类型","名称","内容","满分","来源文件","位置","原文","响应章节或核验范围"],
              [detail(i) for i in values],[15,32,52,10,28,18,64,42])
    if flow["planned_at"]:
        sheet("确认目录",["层级","标题","来源"],[[r["level"],r["title"],r["origin"]] for r in plan["chapters"]],[10,55,16])
    output = BytesIO()
    book.save(output)
    filename = quote(lot["name"]+"-读标报告.xlsx",safe="")
    return Response(output.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition":"attachment; filename*=UTF-8''"+filename})


class AssignSource(Change):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


@router.post("/sources/{sid}/assign")
def assign_source(pid: UUID, lid: UUID, sid: UUID, data: AssignSource):
    """用户指定同项目的另一个标段，复用共同原件，独立重提取。"""
    with get_conn().transaction():
        state(pid,lid,data.revision,True)
        doc = required(query_one("SELECT filename,kind,segments FROM v2_source WHERE lot_id=%s AND id=%s", (lid,sid)))
        dest = query_one("SELECT id FROM v2_lot WHERE project_id=%s AND name=%s", (pid,data.name))
        if dest:
            target = dest["id"]
            if target == lid or query_one("SELECT 1 FROM v2_source WHERE lot_id=%s AND filename=%s", (target,doc["filename"])):
                raise HTTPException(409, "目标标段已存在同名文件，请先核对")
        else:
            count = query_one("SELECT count(*) AS n FROM v2_lot WHERE project_id=%s",(pid,))["n"]
            if count >= 100:
                raise HTTPException(422, "标段数量已达到上限")
            target = execute("INSERT INTO v2_lot(project_id,position,name) VALUES (%s,%s,%s) RETURNING id",
                             (pid,count,data.name))
        _, flow = state(pid,target,lock=True)
        if flow["read_at"]:
            raise HTTPException(409,"目标标段已确认读标，请在该标段直接上传补充资料")
        new_id = execute("""INSERT INTO v2_source(lot_id,kind,filename,original,segments,warnings)
            SELECT %s,kind,filename,original,segments,warnings FROM v2_source WHERE id=%s AND lot_id=%s RETURNING id""",
                         (target,sid,lid))
        reset_read(target, flow["items"] + local_extract(new_id, doc["segments"], data.name))
        return {"id":target}
