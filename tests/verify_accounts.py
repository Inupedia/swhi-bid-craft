"""仅在专用空测试库中运行，需设置 POSTGRES_DATABASE=bidcraft_test_...。"""
import time
from unittest.mock import patch
import secrets
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_env import init_db
from app.core.config import settings
from app.core.database import close_thread_conn, query_one
from app.main import app
from app.agents import compile_graph, orchestrate_agent
from app.services.llm import llm


def test_accounts():
    assert settings.postgres_database.startswith("bidcraft_test_")
    assert query_one("SELECT to_regnamespace('bidcraft_auth') AS n")["n"] is None
    init_db()
    with TestClient(app) as a, TestClient(app) as b:
        def call(client, method, url, expected=200, **kwargs):
            res = client.request(method, "/api/" + url, **kwargs)
            assert res.status_code == expected, (url, res.status_code, res.text[:250])
            return res

        pwd = secrets.token_urlsafe(20)
        alice = dict(username="alice", password=pwd)
        bob = dict(username="bob", password=pwd)
        call(a, "GET", "projects", 401)
        assert call(a, "POST", "auth/register", 201, json=alice).json()["role"] == "admin"
        call(a, "POST", "auth/register", 409, json=alice)
        user = call(b, "POST", "auth/register", 201, json=bob).json()
        assert user["role"] == "editor"
        call(b, "GET", "admin/users", 403)
        call(b, "POST", "chat/stream", 403, json={"message":"test"})
        assert "api_key" not in call(a, "GET", "admin/model").json()
        with TemporaryDirectory() as conf, patch("app.api.accounts.PROJECT_ROOT", Path(conf)):
            original = settings.text_model
            call(a, "PUT", "admin/model", json={"model":"deepseek-v4-pro"})
            assert llm.model == "deepseek-v4-pro"
            call(a, "PUT", "admin/model", json={"model":original})
            assert Path(conf, ".env").is_file()
        for client, other in [(a,b), (b,a)]:
            pid = call(client, "POST", "projects", json={"name":"水利工程"}).json()["id"]
            call(other, "GET", f"projects/{pid}", 404)
            call(other, "DELETE", f"projects/{pid}", 404)
            nid = call(client, "POST", f"sections/{pid}/nodes", json={"title":"施工组织"}).json()["id"]
            call(other, "GET", f"sections/content/{nid}", 404)
            call(other, "PUT", f"sections/content/{nid}", 404, json={"body":"test"})
            url = call(client,"POST",f"projects/{pid}/files/image",
                       files={"file":("demo.png",b"demo","image/png")}).json()["url"]
            assert client.get(url).content == b"demo"
            assert other.get(url).status_code == 404
            body = "<p>控制工期</p><table><tr><td>工期</td><td>365天</td></tr></table>"
            call(client, "PUT", f"sections/content/{nid}", json={"body":body})
            path = f"projects/{pid}/export/"
            call(other, "GET", path+"pdf", 404)
            word = Document(BytesIO(call(client, "GET", path+"docx").content))
            assert word.tables[0].cell(0,1).text == "365天"
            pdf = PdfReader(BytesIO(call(client, "GET", path+"pdf").content))
            assert "控制工期" in pdf.pages[0].extract_text()
            assert len(call(client, "GET", "projects").json()) == 1
        init_db()
        grants = dict(role="viewer", enabled=True, can_ai=False, can_export=False)
        url = "admin/users/" + str(user["id"])
        call(a, "PATCH", url, json=dict(grants, role="editor", can_ai=True, can_export=True))
        call(b, "POST", "auth/login", json=bob)
        with patch.object(orchestrate_agent, "generate_toc_titles", return_value=[{"title": "独立目录"}]), \
             patch.object(orchestrate_agent, "generate_toc_children", return_value=[]), \
             patch.object(compile_graph, "generate_outline", return_value={"要点":["测试"]}):
            call(b, "POST", "compile/start", json={"project_id":pid})
            for _ in range(100):
                state = call(b, "GET", f"compile/status/{pid}").json()
                if state["stage"] in ("outlines_ready","failed"):
                    break
                time.sleep(.1)
            assert state["stage"] == "outlines_ready", state.get("error")
            assert call(b, "GET", f"sections/{pid}/tree").json()[0]["title"] == "独立目录"
            assert query_one("SELECT count(*) AS n FROM compile_session")["n"] == 0
        call(a, "PATCH", url, json=grants)
        call(b, "GET", "projects", 401)
        call(b, "POST", "auth/login", json=bob)
        call(b, "GET", "projects")
        call(b, "GET", path+"pdf", 403)
        call(b, "POST", "projects", 403, json={"name":"拒绝"})
        call(a, "PATCH", url, json=dict(grants, enabled=False))
        call(b, "POST", "auth/login", 403, json=bob)
        new_password = secrets.token_urlsafe(20)
        call(a, "POST", "auth/password", 400, json={"current":"wrong","replacement":new_password})
        call(a, "POST", "auth/password", json={"current":pwd,"replacement":new_password})
        call(a, "GET", "auth/me")
        call(a, "POST", "auth/logout")
        call(a, "POST", "auth/login", 401, json=alice)
        call(a, "POST", "auth/login", json=dict(alice, password=new_password))
        call(a, "POST", "auth/logout")
        call(a, "GET", "projects", 401)
        print("登录、角色变更、账号隔离、文件与 Word/PDF 导出测试通过")


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        settings.upload_root = Path(tmp) / "uploads"
        test_accounts()
    close_thread_conn()
