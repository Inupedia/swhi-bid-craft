"""在独立的本地临时库中验证首页2与原首页的数据边界。"""
import secrets
import sys
from io import BytesIO
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_env import init_db
from app.core.config import settings
from app.core.database import query_one
from app.main import app


def test_v2():
    assert settings.postgres_host in ("localhost", "127.0.0.1")
    assert settings.postgres_database.startswith("bidcraft_test_")
    assert query_one("SELECT to_regnamespace('bidcraft_auth') AS n")["n"] is None
    init_db()
    with TestClient(app) as a, TestClient(app) as b:
        def req(method, url, status=200, client=a, **kw):
            result = client.request(method, "/api/v2/" + url, **kw)
            assert result.status_code == status, (result.status_code, result.text[:220])
            return result.json()

        req("GET", "projects", 401)
        pwd = secrets.token_urlsafe(20)
        for client, name in [(a, "alpha"), (b, "beta")]:
            u = client.post("/api/auth/register", json=dict(username=name, password=pwd)).json()
            assert u["username"] == name
        init_db()
        old = a.post("/api/projects", json={"name":"同名"}).json()["id"]
        p = req("POST", "projects", json=dict(name="同名", lots=["一标", "二标"]))["id"]
        assert len(a.get("/api/projects").json()) == len(req("GET", "projects")) == 1
        assert req("GET", "projects", client=b) == []
        path = f"projects/{p}"
        req("GET", path, 404, client=b)
        req("GET", f"projects/{old}", 422)
        assert a.get(f"/api/projects/{p}").status_code in (404, 422)
        req("PUT", path, json=dict(name="改名"))
        req("POST", path+"/lots", json={"name":"三标"})
        req("POST", path+"/lots", 409, json={"name":"三标"})
        lots = req("GET", path)["lots"]
        assert len(lots) == 3
        doc = Document()
        doc.add_heading("第一章 空标题", level=1)
        doc.add_heading("1.1 施工方案", level=2)
        doc.add_paragraph("本工程位于【工程地点】")
        doc.add_table(1, 1).cell(0, 0).text = "机械设备"
        stream = BytesIO()
        doc.save(stream)
        files = {"file":("样例.docx", stream.getvalue())}
        fields = dict(name="施工组织", category="owner", scope_id=p)
        req("POST", "templates", 422, data=fields, files={"file":("bad.docx",b"abc")})
        assert req("GET", "templates") == []
        created = req("POST", "templates", data=fields, files=files)
        vid, tid = created["version_id"], created["id"]
        vp, tp = "versions/"+vid, "templates/"+tid
        req("GET", vp, 404, client=b)
        assert req("GET", vp+"/original", 404, client=b)
        assert req("GET", vp)["number"] == 1
        assert a.get("/api/v2/"+vp+"/original").content == stream.getvalue()
        draft = req("GET", vp)
        blocks = draft["blocks"]
        assert [r["level"] for r in blocks] == [1,2,0,0] and blocks[3]["table"]
        assert blocks[2]["mode"] == "variable"
        bind = dict(version_id=vid, stage=2, name="第一标段")
        lp = path+"/lots/"+lots[0]["id"]
        req("PUT", lp, 404, json=bind)
        blocks[3]["mode"] = "manual"
        data = dict(blocks=blocks, revision=1)
        req("PUT", vp, json=data)
        req("PUT", vp, 409, json=data)
        req("PUT", vp, json=dict(data, revision=2, publish=True))
        req("PUT", vp, 409, json=dict(data, revision=3))
        req("PUT", lp, json=bind)
        other = req("POST", "projects", json=dict(name="其他工程"))["id"]
        second = req("GET", "projects/"+other)["lots"][0]
        req("PUT", f"projects/{other}/lots/{second['id']}", 404, json=bind)
        req("PUT", f"projects/{other}/lots/{lots[0]['id']}", 404, json=bind)
        new = req("POST", tp+"/versions")["version_id"]
        req("PUT", "versions/"+new, json=dict(data, publish=True))
        req("DELETE", vp+"?revision=3", 409)
        temp = req("POST", tp+"/versions", files=files)["version_id"]
        req("DELETE", "versions/"+temp+"?revision=1")
        req("PATCH", tp, json={"active":False})
        req("PUT", lp, 404, json=dict(bind, version_id=new))
        rows = req("GET", path)["lots"]
        assert rows[0]["version_id"] == vid and rows[1]["version_id"] is None
        assert rows[0]["stage"] == 2
        url = "/api/admin/users/"+str(u["id"])
        assert a.patch(url, json=dict(role="viewer", enabled=True, can_ai=False, can_export=False)).is_success
        b.post("/api/auth/login", json=dict(username="beta", password=pwd))
        req("POST", "projects", 403, client=b, json=dict(name="只读"))
        req("POST", "templates", 403, client=b, files=files, data=fields)
        req("DELETE", path)
        assert req("GET", "templates") == []
        assert len(a.get("/api/projects").json()) == 1
        print("V2 isolation / DOCX / publishing / lot binding / viewer checks OK")


if __name__ == "__main__":
    test_v2()
