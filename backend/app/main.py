"""四川水发 · 工程标书编制工作台 - FastAPI 后端入口。

启动：uvicorn app.main:app --reload --port 8000（在 backend/ 目录下）
"""
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api import accounts, chat, compile, experience, exports, facts, files, knowledge, projects, sections
from app.api import v2, v2_flow, v2_delivery, skill_admin
from app.core.access import authorize
from app.core.config import settings
from app.core.database import check_connection, query, close_thread_conn
from app.core.workspace import workspace, ai_allowed

app = FastAPI(title="四川水发 · 工程标书编制工作台", version="0.2.0", dependencies=[Depends(authorize)])
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])


@app.middleware("http")
async def private_responses(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.include_router(skill_admin.router)
app.include_router(v2.router)
app.include_router(v2_flow.router)
app.include_router(v2_delivery.router)
app.include_router(accounts.router)
app.include_router(accounts.admin)
app.include_router(exports.router)
app.include_router(projects.router)
app.include_router(files.router)
app.include_router(chat.router)
app.include_router(compile.router)
app.include_router(knowledge.router)
app.include_router(experience.router)
app.include_router(facts.router)
app.include_router(sections.router)
# 进度图表 / 质检 / 招标解析三个功能已按需求移除（2026-09-10）：
# - 前端入口与抽屉、qc/charts 的后端接口一并删除；
# - 招标要求（tender_requirement）数据仍保留 —— 正文与编写思路生成仍在引用它。

@app.get("/uploads/{path:path}", include_in_schema=False)
def upload_content(path: str):
    root = settings.uploads_dir.resolve()
    file = (root / path).resolve()
    if ":" in path or not file.is_relative_to(root) or not file.is_file():
        raise HTTPException(404, "文件不存在")
    inline = file.suffix.lower() in {".pdf", ".png", ".gif", ".jpg", ".jpeg", ".webp"}
    return FileResponse(file, filename=None if inline else file.name,
                        headers={"Content-Security-Policy": "sandbox"})


@app.on_event("startup")
def _startup():
    for row in query("SELECT workspace, enabled AND can_ai AS allowed FROM bidcraft_auth.users"):
        schema = workspace.set(row["workspace"])
        grant = ai_allowed.set(row["allowed"])
        try:
            _recover()
        finally:
            close_thread_conn()
            ai_allowed.reset(grant)
            workspace.reset(schema)


def _recover():
    """启动钩子：清理残留任务 + 配置开启时自动续跑中断的编制会话（方案 3.6 PostgreSQL 检查点）。"""
    from app.core.config import settings

    # task 表任务跑在线程池里，随进程死亡；重启后残留的 running 永远不会完成，标记失败
    from app.core.database import get_conn

    cur = get_conn().cursor()
    try:
        cur.execute(
            "UPDATE task SET status = 'failed', detail = '服务重启，任务中断，请重新发起', updated_at = NOW()"
            " WHERE status = 'running'"
        )
        n = cur.rowcount
        # 业务单据同步复位：线程随进程死亡，parsing 状态永远不会推进，不复位则无法重新发起
        cur.execute("UPDATE knowledge_doc SET status = 'failed' WHERE status = 'parsing'")
        cur.execute("UPDATE project_file SET status = 'failed' WHERE status = 'parsing'")
    finally:
        cur.close()
    if n:
        print(f"[启动] 清理 {n} 个残留的 running 任务（标记失败）")

    if settings.compile_auto_resume and ai_allowed.get():
        from app.services import compile_service

        cnt = compile_service.auto_resume()
        if cnt:
            print(f"[启动] 自动恢复 {cnt} 个中断的编制会话")
    else:
        # 未开启自动续跑：复位残留 running 的编制会话（进程重启后线程已死的僵尸），
        # 否则会被误判"进行中"永远卡住（start_compile 看到 running 会拒绝新发起）
        from app.core.database import get_conn

        cur2 = get_conn().cursor()
        try:
            cur2.execute(
                "UPDATE compile_session SET stage = 'failed', running = 0,"
                " error = '会话已复位（服务重启，线程中断），可重新发起' WHERE running = 1"
            )
            if cur2.rowcount:
                print(f"[启动] 复位 {cur2.rowcount} 个僵尸编制会话")
        finally:
            cur2.close()


@app.get("/health")
def health():
    """健康检查：验证 PostgreSQL 连通性。"""
    try:
        postgresql_version = check_connection()
        return {"status": "ok", "postgresql": postgresql_version}
    except Exception as e:  # noqa: BLE001
        return {"status": "degraded", "postgresql_error": str(e)}
