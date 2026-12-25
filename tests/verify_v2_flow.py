"""在独立本地临时库验证首页2第二批读标与响应策划。"""
from io import BytesIO
from pathlib import Path
import secrets
import sys
from unittest.mock import patch

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_env import init_db
from app.core.config import settings
from app.core.database import query_one
from app.main import app
from app.services.llm import llm
from app.services.v2_read import parse_source, local_extract, chunks


def test_flow():
    assert settings.postgres_host in ("127.0.0.1","localhost")
    assert settings.postgres_database.startswith("bidcraft_test_")
    assert query_one("SELECT to_regnamespace('bidcraft_auth') AS n")["n"] is None
    init_db()
    with TestClient(app) as a, TestClient(app) as b:
        def call(method, path, status=200, client=a, **kw):
            r = client.request(method, "/api/v2/"+path, **kw)
            assert r.status_code == status,(path,r.status_code,r.text[:400])
            return r.json()

        for c,name in [(a,"alpha"),(b,"beta")]:
            assert c.post("/api/auth/register",json={"username":name,"password":secrets.token_urlsafe()}).is_success
        init_db()
        from zipfile import ZipFile
        center="skill-center"
        call("GET",center+"/skills",403,client=b)
        assert a.get("/api/v2/"+center).status_code==200
        package=BytesIO()
        with ZipFile(package,"w") as z:
            z.writestr("persona/SKILL.md","---\nname: 专家视角\ndescription: 核对响应\n---\n只参考样例中的方法")
            z.writestr("persona/references/casebook.md","案例索引示例")
            z.writestr("persona/references/voice.md","表达索引示例")
            z.writestr("persona/references/research/private.md","不可读入")
            z.writestr("persona/scripts/tool.py","不可读入")
        imported=call("POST",center+"/import",files={"file":("skill.zip",package.getvalue())})
        assert len(imported["refs"])==2 and "不可读入" not in str(imported)
        call("POST",center+"/import",422,files={"file":("bad.md",b"no yaml")})
        spec=dict(markdown=imported["markdown"],refs=imported["refs"],stages=["S1","S2","S3","S4","S5","S6"],
                  keywords=["水库"],actions=["outline"])
        created=call("POST",center+"/skills",json=spec)
        skill=center+"/skills/"+created["id"]
        def publish(old,new):
            call("PUT",skill+"/publish",json=dict(published=old,number=new))
        preview=center+"/preview?stage=S4&topic=水库"
        assert call("GET",preview)==[]
        publish(None,1)
        assert call("GET",preview)[0]["version"]==1
        assert call("GET",preview+"&action=write")==[]
        assert call("GET",center+"/preview?stage=S1&topic=灌区")==[]
        call("PUT",skill,409,json=spec)
        call("PUT",skill,json=dict(spec,latest=1,markdown=spec["markdown"]+"新版本"))
        assert call("GET",preview)[0]["version"]==1
        publish(1,2)
        assert call("GET",preview)[0]["version"]==2
        publish(2,1)
        def check_messages(messages):
            assert all(t in messages[0]["content"] for t in ("只参考样例中的方法","案例索引示例","表达索引示例"))
            assert "新版本" not in messages[0]["content"]
        p = call("POST","projects",json={"name":"水库","lots":["施工一标段","施工二标段"]})["id"]
        lots = call("GET","projects/"+p)["lots"]
        path, other = [f"projects/{p}/lots/{l['id']}" for l in lots]
        def flow():
            return call("GET",path+"/workflow")

        call("GET",path+"/workflow",404,client=b)
        assert flow()["revision"]==0
        call("POST",path+"/recommend",409,json={"revision":0})
        raw = BytesIO()
        pdf = Canvas(raw)
        pdf.drawString(100,300,"Test project")
        pdf.save()
        assert "Test project" in parse_source("a.pdf",raw.getvalue())[0][0]["text"]
        sections = [{"text":s} for s in ["施工二标段：","计划工期：365天","各标段通用","技术标目录如下：",
                        "第一章 工程概况","第二章 质量保证","施工一标段 工期：70天；施工二标段 工期：90天"]]
        actual = local_extract("source",sections,"施工一标段")
        assert [r["kind"] for r in actual]==["heading","heading","fact"]
        assert actual[-1]["value"]=="70天" and "365" not in str(chunks(sections,"施工一标段"))
        doc=Document()
        doc.add_paragraph("施工一标段 计划工期：180日历天")
        doc.add_paragraph("施工二标段 计划工期：365日历天")
        doc.add_paragraph("技术标目录：工程概况、施工部署、工期保证措施")
        doc.add_paragraph("投标人须提交进度计划")
        table=doc.add_table(2,2)
        table.cell(0,0).text="评分项"
        table.cell(0,1).text="分值"
        table.cell(1,0).text="施工部署"
        table.cell(1,1).text="15"
        buf=BytesIO()
        doc.save(buf)
        s=call("POST",path+"/sources",files={"file":("招标.docx",buf.getvalue())},data={"kind":"tender","revision":0})
        sid=s["id"]
        src="/sources/"+sid
        call("GET",other+src,404)
        call("GET",path+src,404,client=b)
        assert not call("GET",other+"/workflow")["items"]
        f=flow()
        assert f["documents"][0]["lots"]==["施工一标段","施工二标段"]
        assert not any("365" in i["value"] for i in f["items"])
        assert sum(i["kind"]=="heading" for i in f["items"])==3
        assert [i["points"] for i in f["items"] if i["kind"]=="score"]==[15]
        assert a.get("/api/v2/"+path+src+"/file").content==buf.getvalue()
        call("POST",path+"/sources",files={"file":("补遗.txt","计划工期：160日历天".encode())},data={"kind":"addendum","revision":1})
        f=flow()
        call("PUT",path+"/reading",422,json=dict(revision=2,items=f["items"],confirm=True))
        with patch.object(llm,"chat",return_value='{"items":[{"kind":"fact","line":99,"quote":"虚构","title":"假"},{"line":0,"kind":"fact","title":"标段名称","value":"施工一标段","quote":"施工一标段"}]}') as agent:
            info=call("POST",path+src+"/extract",json=dict(revision=2))
            check_messages(agent.call_args.kwargs["messages"])
            assert info["added"]==1 and info["rejected"]==1
        f=flow()
        for i in f["items"]:
            if "180" in i["value"]:
                i["accepted"]=False
        body=dict(revision=3,items=f["items"],confirm=True)
        call("PUT",other+"/reading",422,json=dict(body,revision=0))
        call("PUT",path+"/reading",json=body)
        call("PUT",path+"/reading",409,json=body)
        assert flow()["lot"]["stage"]==2
        temp=Document()
        temp.add_heading("仅企业模板有",level=1)
        buf=BytesIO()
        temp.save(buf)
        vid=call("POST","templates",files={"file":("模板.docx",buf.getvalue())},data=dict(name="企业模板",category="company"))["version_id"]
        blocks=call("GET","versions/"+vid)["blocks"]
        call("PUT","versions/"+vid,json=dict(revision=1,blocks=blocks,publish=True))
        call("PUT",path,json=dict(name="施工一标段",stage=6,version_id=vid))
        f=flow()
        assert f["read_at"] and f["lot"]["stage"]==2
        rev=f["revision"]
        plan=call("POST",path+"/recommend",json=dict(revision=rev))
        assert len(plan["chapters"])==3 and len(plan["differences"])==2
        with patch.object(llm,"chat",return_value='{"titles":["工程概况","施工部署","工期保证措施"],"mapping":[[2],[1]]}') as agent:
            assert len(call("POST",path+"/recommend?ai=true",json=dict(revision=rev))["mapping"])==2
            check_messages(agent.call_args.kwargs["messages"])
        # 使用尚未保存的目录顺序和标题，按请求中的条目编号返回建议，不直接落库。
        chapters = [dict(c) for c in reversed(plan["chapters"])]
        chapters[0]["title"] = "手工调整的进度计划"
        ids = list(reversed(plan["mapping"]))
        batch = dict(revision=rev, chapters=chapters, item_ids=ids)
        matrix = path+"/matrix"
        with patch.object(llm,"chat",return_value='{"mapping":{"2":[],"1":[1,3,1]}}') as agent:
            result=call("POST",matrix,json=batch)
            messages=agent.call_args.kwargs["messages"]
            check_messages(messages)
            assert "手工调整的进度计划" in messages[1]["content"]
            assert result["mapping"]=={ids[0]:[chapters[0]["id"],chapters[2]["id"]],ids[1]:[]}
            assert flow()["plan"]==f["plan"] and flow()["revision"]==rev
            call("POST",matrix,409,json=dict(batch,revision=rev-1))
            call("POST",matrix,422,json=dict(batch,item_ids=ids*2))
            call("POST",matrix,422,json=dict(batch,item_ids=[next(r["id"] for r in f["items"] if r["kind"]=="fact")]))
            call("POST",matrix,422,json=dict(batch,chapters=[dict(chapters[0],level=2)]))
            call("POST",matrix,422,json=dict(batch,chapters=chapters*2))
            call("POST",other+"/matrix",409,json=dict(batch,revision=0))
            assert agent.call_count==1
        for bad in ['{"mapping":{"1":[]}}','{"mapping":{"1":[4],"2":[]}}','{"mapping":{"1":[true],"2":[]}}']:
            with patch.object(llm,"chat",return_value=bad):
                call("POST",matrix,502,json=batch)
        plan.update(revision=rev,confirm=True,note="指定目录优先")
        call("PUT",path+"/plan",422,json=dict(plan,mapping={}))
        call("PUT",path+"/plan",422,json=dict(plan,note=""))
        call("PUT",path+"/plan",json=plan)
        f=flow()
        assert f["planned_at"] and f["lot"]["stage"]==3
        report=load_workbook(BytesIO(a.get("/api/v2/"+path+"/report").content))
        assert report["响应矩阵"].max_row==3
        assert report["事实表"]["C2"].value=="160日历天"
        assert "确认目录" in report.sheetnames
        url=path+"/delivery"
        call("GET",url,404,client=b)
        call("GET",other+"/delivery",409)
        def get():
            return call("GET",url)
        def post(route,status=200,method="PUT",**kw):
            return call(method,url+route,status,json=dict(revision=get()["revision"],**kw))

        info=get()
        ids=[r["id"] for r in info["chapters"]]
        def check_advice(stage):
            with patch.object(llm,"chat",return_value="技能建议") as agent:
                res=post("/advice",method="POST",stage=stage,chapter=ids[0])
                assert res["text"]=="技能建议" and res["matches"][0]["version"]==1
                check_messages(agent.call_args.kwargs["messages"])
        check_advice("S3")
        post("/advice",409,method="POST",stage="S6")
        refs=call("GET",url+"/search?q=工期")
        assert not any("365日历天" in r["text"] for r in refs)
        call("GET",url+"/export/docx?revision="+str(info["revision"]),409)
        post("/"+ids[0]+"/evidence",409,references=["doc/invalid/1"],confirm=True)
        for cid in ids:
            post("/"+cid+"/evidence",references=[refs[0]["id"]],basis="对照补遗",confirm=True)
        assert get()["stage"]==4
        first="/"+ids[0]
        with patch.object(llm,"chat_stream",return_value=iter(["核对","依据"])) as agent:
            resp=a.post("/api/v2/"+url+first+"/generate",json=dict(revision=get()["revision"],action="outline"))
            check_messages(agent.call_args.args[0])
            assert "核对" in resp.text and '"done":true' in resp.text
        for cid in ids:
            post("/"+cid+"/outline",text="描述工程、进度与总体安排",confirm=True)
            post("/"+cid+"/draft",body="<p>施工部署与进度计划，工期180日历天。</p>" if cid==ids[0] else
                 "<p>施工部署与进度计划，工期160日历天。</p>",confirm=True)
        assert get()["stage"]==5
        check_advice("S5")
        post("/review",method="POST",action="check")
        assert any(i["blocking"] for i in get()["review"]["issues"])
        post("/review",409,method="POST",action="approve",note="不能跳过硬错误")
        post("/review",method="POST",action="return",chapter=ids[0],note="工期不符")
        assert get()["stage"]==4
        old=next(r["id"] for r in get()["versions"] if r["chapter_id"]==ids[0])
        call("GET",url+"/versions/"+old,404,client=b)
        post(first+"/restore/"+old,method="POST")
        post(first+"/outline",text="复查后修改",confirm=True)
        post(first+"/draft",body="<p>按补遗计划工期160日历天。</p><table><tr><td>测试</td></tr></table>",confirm=True)
        post("/review",409,method="POST",action="approve",note="未复查")
        post("/review",method="POST",action="check")
        post("/review",method="POST",action="approve",note="已核对模板差异")
        info=get()
        assert info["stage"]==6 and len(info["versions"])==4
        check_advice("S6")
        logs=call("GET",center+"/runs")
        assert {r["stage"] for r in logs}==set(spec["stages"])
        assert sorted(r["status"] for r in logs if r["action"]=="matrix")==["failed"]*3+["success"]
        assert all(r["status"]=="success" for r in logs if r["action"]!="matrix")
        publish(1,None)
        with patch.object(llm,"chat") as agent:
            assert not post("/advice",method="POST",stage="S6")["matches"]
            agent.assert_not_called()
        print("Nuwa ZIP, lifecycle, LangGraph S1-S6 invocation, admin access and logs OK")
        suffix="?revision="+str(info["revision"])+"&layout="+vid
        result=a.get("/api/v2/"+url+"/export/docx"+suffix)
        assert result.status_code==200,result.text[:150]
        word=Document(BytesIO(result.content))
        assert len(word.tables)==1 and any("工期160" in p.text for p in word.paragraphs)
        import os
        if os.environ.get("VERIFY_OFFICE"):
            from pypdf import PdfReader
            pdf=a.get("/api/v2/"+url+"/export/pdf"+suffix)
            assert pdf.status_code==200,pdf.text[:100]
            pages=PdfReader(BytesIO(pdf.content)).pages
            assert "160" in "".join(page.extract_text() for page in pages)
            print("Office PDF",len(pages),"pages")
        assert get()["exports"]
        post(first+"/draft",body="<p>修改后需重新核对</p>")
        call("GET",url+"/export/docx"+suffix,409)
        print("S3-S6 references, streaming, snapshots, rejection, review and export OK")
        call("PUT",path,json=dict(name="施工一标段",stage=6,version_id=None))
        assert not flow()["planned_at"]
        call("DELETE",path+src+"?revision="+str(flow()["revision"]))
        assert not flow()["read_at"] and len(flow()["items"])==1
        new = call("POST",path+"/sources",files={"file":("二标.txt","施工二标段 计划工期：365日历天".encode())},
                   data={"kind":"tender","revision":flow()["revision"]})
        call("POST",path+"/sources/"+new["id"]+"/assign",json=dict(revision=flow()["revision"],name="施工二标段"))
        assert call("GET",other+"/workflow")["items"][0]["value"]=="365日历天"
        # 在独立标段中验证批次恢复、失败回退与自动完成。
        from uuid import uuid4
        call("POST",other+"/auto-plan",409,json=dict(revision=1))
        data=call("GET",other+"/workflow")
        source=data["items"][0]["source"]
        rows=[]
        for title in ["第二章 磋商须知 - 6 -","履约保证金"]+["质量管理"]*63:
            rows.append(dict(id=str(uuid4()),source=source,line=0,kind="requirement",title=title,value=title))
        call("PUT",other+"/reading",json=dict(revision=data["revision"],items=rows,confirm=True))
        rev=call("GET",other+"/workflow")["revision"]
        with patch.object(llm,"chat",return_value='{"mapping":{}}') as agent:
            for n in (32,64,65):
                step=call("POST",other+"/auto-plan",json=dict(revision=rev))
                assert step["processed"]==n and step["complete"]==(n==65)
                call("POST",other+"/auto-plan",409,json=dict(revision=rev))
                rev=step["revision"]
            assert agent.call_count==2
        data=call("GET",other+"/workflow")
        auto=data["plan"]["automation"]
        assert data["planned_at"] and data["lot"]["stage"]==3 and auto["local"]==63
        assert auto["scopes"]=={rows[0]["id"]:"目录索引",rows[1]["id"]:"全文核验"}
        assert call("POST",other+"/auto-plan",json=dict(revision=rev))["revision"]==rev
        assert len(call("GET",other+"/delivery")["whole_document"])==1
        sheet=load_workbook(BytesIO(a.get("/api/v2/"+other+"/report").content))["响应矩阵"]
        assert sheet["H2"].value=="目录索引" and sheet["H3"].value=="全文核验"
        call("PUT",other+"/reading",json=dict(revision=rev,items=rows[:3],confirm=True))
        with patch.object(llm,"chat",return_value='{"mapping":{"1":[1],"2":[2,3]}}'):
            step=call("POST",other+"/auto-plan",json=dict(revision=rev+1))
        assert step["complete"] and step["processed"]==3
        updated=call("GET",other+"/workflow")["plan"]
        assert updated["automation"]["ai"]==2 and updated["chapters"]==data["plan"]["chapters"]
        assert len(updated["mapping"][rows[2]["id"]])==2
        print("S2 auto planning, resume, fallback, reporting and S3 handoff OK")
        url=other+"/delivery"
        info=get()
        assert all(s["basis"] for s in info["sections"].values())
        assert any(s["refs"] for s in info["sections"].values())
        first="/"+info["chapters"][0]["id"]
        post(first+"/evidence",basis="手动保留的依据",references=[],confirm=False)
        post("/confirm-evidence",method="POST")
        assert get()["sections"][first[1:]]["basis"]=="手动保留的依据"
        assert get()["stage"]==4
        for i,c in enumerate(info["chapters"]):
            path_c="/"+c["id"]
            post(path_c+"/outline",text="核对要求并响应",confirm=True)
            if i==1:
                post("/confirm-drafts",409,method="POST")
                assert not get()["versions"]
            post(path_c+"/draft",body="<p>[待补充]</p>" if not i else "<p>质量管理。</p>")
        post("/confirm-drafts",method="POST")
        assert get()["stage"]==5 and len(get()["versions"])==len(info["chapters"])
        post("/review",409,method="POST",action="pending")
        post("/review",method="POST",action="check")
        post("/review",409,method="POST",action="approve")
        post("/review",method="POST",action="pending")
        result=get()
        assert not result["approved_at"] and result["stage"]==6
        pending_path="/api/v2/"+url+"/export/docx?revision="+str(result["revision"])
        pending_doc=Document(BytesIO(a.get(pending_path).content))
        assert any("审查未通过" in p.text for p in pending_doc.paragraphs)
        assert any("待填内容" in p.text for p in pending_doc.paragraphs)
        assert get()["exports"][0]["manifest"]["pending"]
        post(first+"/draft",body="<p>按要求落实履约保证金</p>")
        assert a.get(pending_path).status_code==409
        post("/confirm-drafts",method="POST")
        post("/review",method="POST",action="check")
        post("/review",method="POST",action="approve")
        assert get()["approved_at"] and len(get()["versions"])==len(info["chapters"])+1
        print("S3-S6 batch evidence, snapshot rollback, pending and approved exports OK")
        assert a.get("/api/projects").json()==[]
        print("S1/S2 source isolation, supplements, AI checks, priority, matrix, report OK")


if __name__ == "__main__":
    test_flow()
