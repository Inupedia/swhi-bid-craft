"""在独立临时 schema 中验证 PostgreSQL 读写和跨连接恢复，无需云端密钥。

从项目根目录运行 python tests/verify_postgres.py。测试用户需有 CREATE SCHEMA 权限。
"""
import os
import sys
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_env import init_db
from seed_demo import main as seed_demo
from app.agents import compile_graph, orchestrate_agent
from app.api import chat, knowledge, projects
from app.core.database import close_thread_conn, connect, execute, get_conn, query_one
from app.services import compile_service, lot_service, requirement_service, section_service


def verify():
    init_db()
    init_db()
    assert query_one("SELECT count(*) AS n FROM pg_tables WHERE schemaname=current_schema()")["n"] == 18

    conn = get_conn()
    assert get_conn() is conn
    conn.close()
    assert get_conn() is not conn

    for name in ["测试甲", "测试乙"]:
        pid = projects.create_project(projects.ProjectCreate(name=name))["id"]
        assert projects.get_project(pid)["name"] == name
    assert pid == 2
    before = projects.get_project(pid)["updated_at"]
    execute("UPDATE project SET project_type = %s WHERE id = %s", ("公路", pid))
    assert projects.get_project(pid)["updated_at"] > before
    sid = chat._get_or_create_session(pid, None)
    assert chat._get_or_create_session(pid, None) == sid

    lot_service.replace_lots(pid, [dict(lot_code="A", lot_name="甲", scope="桥梁")])
    lot = lot_service.list_lots(pid)["lots"][0]
    assert lot["scope"] == "桥梁"
    lot_service.select_lot(pid, lot["id"])
    req = dict(category="技术要求", title="工期", content="指标")
    requirement_service.replace_requirements(pid, "测试", [req, dict(req, title="造价")])
    rid = requirement_service.list_requirements(pid)[1]["id"]
    assert requirement_service.update_requirement(rid, {"weight": 8})
    assert requirement_service.set_status(rid, "confirmed")
    assert requirement_service.requirements_for_chapter(pid, "技术要求")[0]["id"] == rid

    node = section_service.add_node(pid, "桥梁")
    assert section_service.save_outline(pid, "桥梁", {"要点": ["桩基"]})
    assert section_service.get_tree(pid)[0]["outline"]["要点"] == ["桩基"]
    assert section_service.persist_one(pid, node, "原文")
    assert section_service.persist_chapters(pid, [{"title": "桥梁方案", "content": "正文"}]) == 1
    row = query_one("SELECT content FROM section_content WHERE chapter_node_id = %s", (node,))
    assert row["content"]["prev_content"] == "原文"

    tid = uuid4().hex
    compile_service._save(pid, thread_id=tid, stage="generating_toc", running=1)
    # 只替换模型调用，实际运行 LangGraph、业务 SQL、后台线程和 PostgreSQL 检查点。
    with patch.object(orchestrate_agent, "generate_toc_titles", return_value=[{"title": "概况"}]), \
         patch.object(orchestrate_agent, "generate_toc_children", return_value=[]), \
         patch.object(compile_graph, "generate_outline", return_value={"要点": ["基础"]}):
        result = compile_graph.new_compile(tid, pid, "测试", [])
    close_thread_conn()
    recovered = compile_graph.resume_interrupted(tid)
    assert result["state"] == recovered["state"]
    assert recovered["state"]["outlines"][0]["要点"] == ["基础"]
    assert section_service.get_tree(pid)[0]["status"] == "thought_ready"
    assert compile_service.get_status(pid)["partial"]["chapters"][0]["title"] == "概况"
    assert query_one("SELECT thread_id FROM compile_session WHERE project_id = %s", (pid,))["thread_id"] == tid

    seed_demo()
    seed_demo()
    assert sum(item["count"] for item in knowledge.chapter_types()) == 6


if __name__ == "__main__":
    schema = "bidcraft_test_" + uuid4().hex
    with connect() as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with patch.dict(os.environ, PGOPTIONS="-c search_path=" + schema):
                assert query_one("SELECT current_schema() AS name")["name"] == schema
                verify()
        finally:
            close_thread_conn()
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    print("PostgreSQL 验证通过，已清理临时 schema")
