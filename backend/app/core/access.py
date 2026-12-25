"""FastAPI 的统一身份校验和项目访问检查。"""
from urllib.parse import urlsplit

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from app.core.accounts import COOKIE, authenticate
from app.core.database import query_one
from app.core.workspace import ai_allowed, workspace

AI_ACTIONS = {
    "upload_file", "reparse_file", "reparse_project_file", "upload_doc", "reprocess_doc",
    "extract_lots", "rebuild_lot_profile", "start_lot_relabel", "reextract_facts",
    "regenerate_outline", "toc_preview", "generate_content", "start_generate_outlines",
}


async def authorize(request: Request):
    endpoint = request.scope["endpoint"]
    module = endpoint.__module__.split(".")[-1]
    action = endpoint.__name__
    write = request.method not in ("GET", "HEAD")
    if write:
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "请使用同源页面操作")
    if (module == "accounts" and action in {"login", "register", "logout"}) or action == "health":
        yield
        return
    token = request.cookies.get(COOKIE)
    user = await run_in_threadpool(authenticate, token) if token else None
    if not user:
        raise HTTPException(401, "请先登录")
    request.state.user = user
    if module == "accounts" and action not in {"me", "change_password"} and user["role"] != "admin":
        raise HTTPException(403, "需要管理员权限")
    if write and user["role"] == "viewer" and action != "change_password":
        raise HTTPException(403, "只读账号无法修改数据")
    if module == "exports" and not user["can_export"]:
        raise HTTPException(403, "未授权导出")
    needs_ai = action in AI_ACTIONS or (module in ("compile", "chat") and request.method == "POST")
    if needs_ai and not user["can_ai"]:
        raise HTTPException(403, "请联系管理员开通 AI 与解析权限")
    schema = workspace.set(user.pop("workspace"))
    grant = ai_allowed.set(user["can_ai"])
    try:
        project = request.path_params.get("project_id", request.query_params.get("project_id"))
        if write and (module in ("compile", "chat") or action in {"generate_content", "confirm_all", "confirm_all_requirements"}):
            body = await request.json()
            if isinstance(body, dict):
                project = body.get("project_id")
        if project is not None:
            try:
                pid = int(project)
            except (ValueError, TypeError):
                raise HTTPException(422, "项目编号无效") from None
            if not await run_in_threadpool(query_one, "SELECT id FROM project WHERE id=%s", (pid,)):
                raise HTTPException(404, "项目不存在")
        yield
    finally:
        workspace.reset(schema)
        ai_allowed.reset(grant)
