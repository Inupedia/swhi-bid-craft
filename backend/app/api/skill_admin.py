"""仅管理员可访问的后端技能中心。"""
from io import BytesIO
from pathlib import Path
from uuid import UUID
from zipfile import ZipFile, ZIP_DEFLATED

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from app.core.database import execute, query, query_one, get_conn
from app.api.v2 import required
from app.services.skill_registry import Skill, unpack, compile_skills, ACTIONS


def admin(request:Request):
    if request.state.user["role"]!="admin":
        raise HTTPException(403,"需要管理员权限")


router=APIRouter(prefix="/api/v2/skill-center",dependencies=[Depends(admin)],tags=["后台技能中心"])


@router.get("",response_class=HTMLResponse,include_in_schema=False)
def center():
    return HTMLResponse(Path(__file__).with_name("skill_center.html").read_text("utf8"),
                        headers={"Content-Security-Policy":"default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"})


@router.post("/import")
def upload(file:UploadFile):
    return unpack(file.filename or "",file.file.read(5000001))


@router.get("/skills")
def listing():
    return query("""SELECT s.id,s.latest,s.published,v.spec->>'name' AS name,v.spec->'stages' AS stages,
                 p.spec->>'name' AS active_name,p.spec->'stages' AS active_stages
                 FROM bidcraft_auth.skills s JOIN bidcraft_auth.skill_versions v ON v.skill=s.id AND v.number=s.latest
                 LEFT JOIN bidcraft_auth.skill_versions p ON p.skill=s.id AND p.number=s.published
                 ORDER BY v.created_at DESC""")


@router.get("/skills/{sid}/versions")
def history(sid:UUID):
    return query("""SELECT number,created_at,author FROM bidcraft_auth.skill_versions
                    WHERE skill=%s ORDER BY number DESC""",(sid,))


@router.get("/skills/{sid}/versions/{number}")
def version(sid:UUID,number:int):
    return required(query_one("SELECT spec FROM bidcraft_auth.skill_versions WHERE skill=%s AND number=%s",
                              (sid,number)))["spec"]


@router.get("/skills/{sid}/versions/{number}/package")
def package(sid:UUID,number:int):
    spec=version(sid,number)
    out=BytesIO()
    with ZipFile(out,"w",compression=ZIP_DEFLATED) as z:
        z.writestr("SKILL.md",spec["markdown"])
        for k,v in spec["refs"].items():
            z.writestr(k,v)
    return Response(out.getvalue(),media_type="application/zip",
                    headers={"Content-Disposition":f'attachment; filename="skill-{sid}-v{number}.zip"'})


@router.post("/skills")
def create(request:Request,body:Skill):
    with get_conn().transaction():
        sid=execute("INSERT INTO bidcraft_auth.skills DEFAULT VALUES RETURNING id")
        return edit(request,sid,body)


@router.put("/skills/{sid}")
def edit(request:Request,sid:UUID,body:Skill):
    with get_conn().transaction():
        if not execute("UPDATE bidcraft_auth.skills SET latest=latest+1 WHERE id=%s AND latest=%s",(sid,body.latest)):
            raise HTTPException(409,"版本已变化，请刷新后重新编辑")
        execute("""INSERT INTO bidcraft_auth.skill_versions(skill,number,spec,author) VALUES (%s,%s,%s,%s)""",
                (sid,body.latest+1,Jsonb(body.spec()),request.state.user["id"]))
    return {"id":sid,"number":body.latest+1}


class Activate(BaseModel):
    published:int|None
    number:int|None


@router.put("/skills/{sid}/publish")
def publish(sid:UUID,body:Activate):
    if body.number is not None:
        version(sid,body.number)
    if not execute("""UPDATE bidcraft_auth.skills SET published=%s WHERE id=%s
                   AND published IS NOT DISTINCT FROM %s""",(body.number,sid,body.published)):
        raise HTTPException(409,"发布状态已变化，请刷新")
    return {"published":body.number}


@router.get("/preview")
def preview(stage:str,action:str="",project:str="",topic:str=""):
    if stage not in ACTIONS or action and action not in ACTIONS[stage]:
        raise HTTPException(422,"阶段或动作无效")
    _,log=compile_skills(stage,action or ACTIONS[stage][0],project,topic[:500])
    return log


@router.get("/runs")
def runs():
    return query("""SELECT stage,action,status,matches,created_at FROM bidcraft_auth.skill_runs
                    ORDER BY created_at DESC LIMIT 100""")
