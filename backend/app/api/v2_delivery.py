"""首页2第三、四批。每次写操作串行校验该标段的工作流修订号。"""
from datetime import datetime, timezone
import json
from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.api.v2 import required
from app.api.v2_flow import Change, Label, current, export_permission, require_ai, state
from app.core.database import execute, get_conn, query, query_one
from app.graphs.v2 import events, progress, run
from app.agents.v2_stages import advice_input
from app.services.s4_images import image_folder, save_image
from app.services.s4_revision import FigureRevision
from app.services.v2_delivery import as_html, clean, facts, layout_blocks, plain, prepare_evidence, sources
from app.services.template_docx import VARIABLE


router=APIRouter(prefix="/api/v2/projects/{pid}/lots/{lid}/delivery", tags=["首页2 · 核验、编写、审查与导出"])


class Todo(BaseModel):
    text: Label
    done: bool=False


class Evidence(Change):
    references: list[str]=Field(max_length=25)
    basis: str=Field("",max_length=3000)
    todos: list[Todo]=Field(default_factory=list,max_length=100)
    confirm: bool=False


class Outline(Change):
    text: str=Field(max_length=12000)
    confirm: bool=False


class Draft(Change):
    body: str=Field(max_length=500000)
    lesson: str=Field("",max_length=2000)
    manual_checked: bool=False
    fills: dict[str,str]=Field(default_factory=dict,max_length=200)
    confirm: bool=False


class Generate(Change):
    action: Literal["outline","write","revise","lesson"]
    instruction: str=Field("",max_length=3000)


class Decision(Change):
    action: Literal["check","return","approve","pending"]
    chapter: UUID | None=None
    note: str=Field("",max_length=4000)


class Cover(Change):
    text: str=Field("",max_length=20000)


def must(ok,detail):
    if not ok:
        raise HTTPException(409,detail)


def blank():
    return dict(refs=[],todos=[],basis="",verified=False,outline="",outlined=False,body="",
                lesson="",confirmed=False,number=None,manual_checked=False,feedback="",fills={})


def load(pid,lid,revision=None,lock=False):
    lot,flow=state(pid,lid,revision,lock)
    must(flow["planned_at"] and flow["read_at"],"请先确认当前标段的读标和目录分配")
    ctx=dict(plan=flow["planned_at"].isoformat(),version=str(lot["version_id"]),project=lot["project_name"])
    saved=query_one("SELECT * FROM v2_delivery WHERE lot_id=%s",(lid,))
    fresh=bool(saved and saved["context"]==ctx)
    previous=saved["chapters"] if saved else {}
    plan=flow["plan"]
    accepted=current(flow["items"])
    scopes=plan.get("automation",{}).get("scopes",{})
    whole_document=[r for r in accepted if scopes.get(r["id"])=="全文核验"]
    values=facts(lot,accepted)
    template=[]
    if lot["version_id"]:
        template=required(query_one("SELECT blocks FROM v2_template_version WHERE id=%s",(lot["version_id"],)))["blocks"]
    layouts,unmatched=layout_blocks(template,plan["chapters"],values)
    sections={}
    chapters=[]
    for c in plan["chapters"]:
        cid=c["id"]
        blocks=layouts[cid]
        targets=[r for r in accepted if cid in plan["mapping"].get(r["id"],[])]
        frozen=[v for v in blocks if v["mode"] in ("fixed","variable")]
        variables=list(dict.fromkeys(m[0] for block in frozen if block["mode"]=="variable"
                                     for m in VARIABLE.finditer(block["text"])))
        s=previous.get(cid,blank())
        if not fresh:
            s.update(verified=False,outlined=False,confirmed=False,manual_checked=False,refs=[])
            s["fills"]={}
        for block in frozen:
            if block["mode"]=="variable":
                for token in variables:
                    if s["fills"].get(token):
                        block["text"]=block["text"].replace(token,s["fills"][token])
        chapters.append(dict(**c,blocks=blocks,targets=targets,fixed=as_html(frozen),variables=variables))
        sections[cid]=s
    cover=previous.get("_cover","") if fresh else ""
    front=layouts["front"]
    pending=not cover.strip() and any(b["mode"] in ("manual","ai") or VARIABLE.search(b["text"]) for b in front)
    return dict(context=ctx,revision=flow["revision"],lot=lot,chapters=chapters,sections=sections,
                whole_document=whole_document,
                facts=values,discarded=[r for r in flow["items"] if not r["accepted"]],
                front=front,front_pending=pending,cover=cover,unmatched=unmatched,
                review=saved["review"] if fresh else {},approved_at=saved["approved_at"] if fresh else None)


def stage(b):
    sections=b["sections"].values()
    return progress(read=True,planned=True,verified=all(s["verified"] for s in sections),
                    written=all(s["confirmed"] for s in sections),
                    approved=bool(b["approved_at"] or b["review"].get("pending_at")))


def save(b,reset=True):
    if reset:
        b["review"]={"history":b["review"].get("history",[])}
        b["approved_at"]=None
    lid=b["lot"]["id"]
    execute("""INSERT INTO v2_delivery(lot_id,context,chapters,review,approved_at)
               VALUES (%s,%s,%s,%s,%s) ON CONFLICT(lot_id) DO UPDATE SET context=excluded.context,
               chapters=excluded.chapters,review=excluded.review,approved_at=excluded.approved_at""",
            (lid,Jsonb(b["context"]),Jsonb(dict(b["sections"],_cover=b["cover"])),Jsonb(b["review"]),b["approved_at"]))
    execute("UPDATE v2_workflow SET revision=revision+1 WHERE lot_id=%s",(lid,))
    next_stage=stage(b)
    execute("UPDATE v2_lot SET stage=%s WHERE id=%s",(next_stage,lid))
    return {"revision":b["revision"]+1,"stage":next_stage}


def section(b,cid):
    return required(b["sections"].get(str(cid)))


@router.get("")
def delivery(pid:UUID,lid:UUID):
    with get_conn().transaction():
        required(query_one("SELECT id FROM v2_project WHERE id=%s FOR SHARE",(pid,)))
        b=load(pid,lid)
        b["stage"]=stage(b)
        if b["stage"]==3:
            prepare_evidence(b)
        b["versions"]=query("""SELECT id,chapter_id,title,number,created_at FROM v2_snapshot
                             WHERE lot_id=%s ORDER BY created_at DESC""",(lid,))
        b["exports"]=query("SELECT * FROM v2_output WHERE lot_id=%s ORDER BY created_at DESC LIMIT 50",(lid,))
        return b


@router.post("/confirm-evidence")
def confirm_evidence(pid:UUID,lid:UUID,data:Change):
    b=load(pid,lid,data.revision)
    must(stage(b)==3,"当前标段已完成资料核验")
    prepare_evidence(b)
    for s in b["sections"].values():
        if not s["verified"]:
            must(s["refs"] or s["basis"].strip(),"缺少章节依据")
            s.update(verified=True,outlined=False,confirmed=False)
    with get_conn().transaction():
        state(pid,lid,data.revision,True)
        return save(b)


@router.get("/search")
def search(pid:UUID,lid:UUID,q:str="",group:str=""):
    lot,_=state(pid,lid)
    return run(pid,lid,"S3","search",dict(lid=lid,lot=lot,needle=q.strip()[:120],group=group),ai=False)


@router.put("/{cid}/evidence")
def evidence(pid:UUID,lid:UUID,cid:UUID,data:Evidence):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        s=section(b,cid)
        chosen=set(data.references)
        refs=sources(lid,b["lot"],selected=chosen) if chosen else []
        must(len(refs)==len(chosen),"引用资料已失效或不属于该标段，请重新选择")
        if data.confirm:
            must(refs or data.basis.strip(),"请选择编写依据或记录人工核验说明")
        s.update(refs=refs,basis=data.basis,todos=[t.model_dump() for t in data.todos],
                 verified=data.confirm,outlined=False,confirmed=False)
        return save(b)


@router.put("/cover")
def save_cover(pid:UUID,lid:UUID,data:Cover):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        must(not VARIABLE.search(data.text) and "待填" not in data.text,"请完成封面变量填写")
        b["cover"]=data.text.strip()
        return save(b)


@router.put("/{cid}/outline")
def outline(pid:UUID,lid:UUID,cid:UUID,data:Outline):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        s=section(b,cid)
        must(s["verified"],"请先核验章节依据")
        must(not data.confirm or data.text.strip(),"请填写编写思路")
        s.update(outline=data.text,outlined=data.confirm,confirmed=False)
        return save(b)


def record_version(lid,chapter,s):
    cid=chapter["id"]
    must(s["verified"] and s["outlined"] and s["outline"].strip(),"请先完成章节资料和思路")
    must(plain(s["body"]),"章节正文不能为空")
    s.update(confirmed=True,feedback="")
    n=query_one("SELECT COALESCE(max(number),0)+1 AS n FROM v2_snapshot WHERE lot_id=%s AND chapter_id=%s",
                (lid,cid))["n"]
    s["number"]=n
    execute("INSERT INTO v2_snapshot(lot_id,chapter_id,title,number,payload) VALUES (%s,%s,%s,%s,%s)",
            (lid,cid,chapter["title"],n,Jsonb(s)))


@router.post("/confirm-drafts")
def confirm_drafts(pid:UUID,lid:UUID,data:Change):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        must(stage(b)==4,"请在分章编写阶段确认全稿")
        for chapter in b["chapters"]:
            s=b["sections"][chapter["id"]]
            if not s["confirmed"]:
                record_version(lid,chapter,s)
        return save(b)


@router.post("/{cid}/images")
def upload_s4_image(pid:UUID,lid:UUID,cid:UUID,file:UploadFile):
    s=section(load(pid,lid),cid)
    must(s["outlined"] and s["verified"],"请先确认本章思路和资料")
    return {"url":save_image(file.file,image_folder(pid,lid,cid))}


@router.put("/{cid}/draft")
def draft(pid:UUID,lid:UUID,cid:UUID,data:Draft):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        s=section(b,cid)
        must(s["outlined"] and s["verified"],"请先确认本章思路和资料")
        body=clean(data.body,images=image_folder(pid,lid,cid))
        must(not data.confirm or plain(body),"章节正文不能为空")
        must(all(len(v)<=1000 for v in data.fills.values()),"变量值不得超过1000字")
        s.update(body=body,fills=data.fills,lesson=data.lesson,manual_checked=data.manual_checked,confirmed=data.confirm)
        if data.confirm:
            record_version(lid,next(c for c in b["chapters"] if c["id"]==str(cid)),s)
        return save(b)


@router.get("/versions/{vid}")
def snapshot(pid:UUID,lid:UUID,vid:UUID):
    state(pid,lid)
    return required(query_one("SELECT * FROM v2_snapshot WHERE lot_id=%s AND id=%s",(lid,vid)))


@router.post("/{cid}/restore/{vid}")
def restore(pid:UUID,lid:UUID,cid:UUID,vid:UUID,data:Change):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        s=section(b,cid)
        old=snapshot(pid,lid,vid)
        must(old["chapter_id"]==cid,"该版本不属于当前章节")
        s.update(body=old["payload"]["body"],fills=old["payload"].get("fills",{}),outline=old["payload"]["outline"],lesson=old["payload"]["lesson"],
                 outlined=False,confirmed=False,manual_checked=False)
        return save(b)


@router.post("/{cid}/generate")
def generate(pid:UUID,lid:UUID,cid:UUID,data:Generate):
    require_ai()
    b=load(pid,lid,data.revision)
    s=section(b,cid)
    must(s["verified"] and (data.action=="outline" or s["outlined"]),"请先核验资料并确认编写思路")
    must(data.action not in ("revise","lesson") or plain(s["body"]),"请先保存本章正文")
    chapter=next(c for c in b["chapters"] if c["id"]==str(cid))
    inputs=dict(bundle=b,chapter=chapter,section=s,action=data.action,instruction=data.instruction)
    protected=None
    if data.action=="revise" and "<img" in s["body"]:
        protected=FigureRevision(s["body"],data.instruction)
        inputs["revision_parts"]=protected.parts

    def stream():
        try:
            chunks=events(pid,lid,"S4",data.action,inputs,chapter["title"])
            if protected:
                reply="".join(chunks)
                try:
                    body=protected.apply(reply)
                    body=clean(body,images=image_folder(pid,lid,cid))
                except (ValueError,HTTPException) as exc:
                    detail=exc.detail if isinstance(exc,HTTPException) else str(exc)
                    yield "data: "+json.dumps({"error":detail},ensure_ascii=False)+"\n\n"
                    return
                yield "data: "+json.dumps({"done":True,"html":body},ensure_ascii=False)+"\n\n"
                return
            for text in chunks:
                yield "data: "+json.dumps({"text":text},ensure_ascii=False)+"\n\n"
            yield 'data: {"done":true}\n\n'
        except Exception:
            yield 'data: {"error":"生成中断，请检查模型连接后重试。"}\n\n'
    return StreamingResponse(stream(),media_type="text/event-stream")


@router.post("/review")
def review(pid:UUID,lid:UUID,data:Decision):
    with get_conn().transaction():
        b=load(pid,lid,data.revision,True)
        must(stage(b)>=5,"请先确认各章正文版本")
        history=b["review"].get("history",[])
        issues=run(pid,lid,"S5","check",dict(bundle=b),ai=False)
        if data.action in ("approve","pending"):
            must(b["review"].get("issues")==issues,"请先检查或复查最新版本")
        if data.action=="approve":
            must(not any(i["blocking"] for i in issues),"仍有未处理的必改问题")
            b["approved_at"]=datetime.now(timezone.utc)
        else:
            b["approved_at"]=None
        if data.action=="return":
            must(data.chapter and data.note.strip(),"请选择退回章节并填写意见")
            s=section(b,data.chapter)
            s.update(confirmed=False,feedback=data.note)
        history.append(dict(action=data.action,note=data.note,cid=str(data.chapter) if data.chapter else None,
                            time=datetime.now(timezone.utc).isoformat(),issues=issues))
        b["review"]={"history":history,"issues":issues}
        if data.action=="pending":
            must(any(i["blocking"] for i in issues),"当前没有阻断问题，请确认审查结果")
            b["review"]["pending_at"]=history[-1]["time"]
        return save(b,False)


@router.get("/export/{fmt}")
def export(pid:UUID,lid:UUID,fmt:Literal["docx","pdf"],revision:int,request:Request,layout:UUID|None=None):
    export_permission(request)
    b=load(pid,lid,revision)
    must(stage(b)==6,"请先确认当前版本的审查结果")
    pending=bool(b["review"].get("pending_at"))
    style=None
    if layout:
        style=required(query_one("""SELECT v.original,v.number,t.name FROM v2_template_version v
             JOIN v2_template t ON t.id=v.template_id WHERE v.id=%s AND v.published_at IS NOT NULL
             AND (t.scope_id IS NULL OR t.scope_id=%s) AND (t.active OR v.id=%s)""",
             (layout,pid,b["lot"]["version_id"])))
    result=run(pid,lid,"S6","export",dict(bundle=b,style=style,fmt=fmt),ai=False)
    manifest=dict(format=fmt,template=f'{style["name"]} V{style["number"]}' if style else "标准版",
                  layout=str(layout) if layout else None, chapters=[dict(title=c["title"],id=c["id"],
                  version=b["sections"][c["id"]]["number"]) for c in b["chapters"]])
    with get_conn().transaction():
        required(query_one("SELECT id FROM v2_project WHERE id=%s FOR SHARE",(pid,)))
        must(stage(load(pid,lid,revision))==6,"导出期间版本已变化，请刷新")
        manifest["pending"]=pending
        execute("INSERT INTO v2_output(lot_id,revision,manifest) VALUES (%s,%s,%s)",(lid,revision,Jsonb(manifest)))
    label="待完善内部稿" if pending else "内部初稿"
    filename=quote(f'{b["lot"]["project_name"]}-{b["lot"]["name"]}-{label}-R{revision}.{fmt}',safe="")
    return Response(result,media_type="application/pdf" if fmt=="pdf" else
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition":"attachment; filename*=UTF-8''"+filename})


class Advice(Change):
    stage: Literal["S3","S5","S6"]
    chapter: UUID | None=None
    layout: UUID | None=None


@router.post("/advice")
def advice(pid:UUID,lid:UUID,data:Advice,request:Request):
    require_ai()
    b=load(pid,lid,data.revision)
    must(stage(b)>=int(data.stage[1]),"当前阶段尚未开放")
    topic=""
    layout="标准版"
    if data.stage=="S6":
        export_permission(request)
        if data.layout:
            record=required(query_one("""SELECT t.name,v.number FROM v2_template_version v
                 JOIN v2_template t ON t.id=v.template_id WHERE v.id=%s AND v.published_at IS NOT NULL
                 AND (t.scope_id IS NULL OR t.scope_id=%s) AND (t.active OR v.id=%s)""",
                 (data.layout,pid,b["lot"]["version_id"])))
            layout=f'{record["name"]} V{record["number"]}'
        topic=layout
    else:
        section(b,data.chapter)
        topic=next(c["title"] for c in b["chapters"] if c["id"]==str(data.chapter))
    inputs=advice_input(b,str(data.chapter),data.stage,layout)
    action={"S3":"verify","S5":"review","S6":"preflight"}[data.stage]
    result=run(pid,lid,data.stage,action,inputs,topic)
    state(pid,lid,data.revision)
    return result
