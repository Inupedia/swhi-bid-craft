"""导出当前账号项目的已保存正文。"""
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Response

from app.core.database import query, query_one
from app.services.export_document import render

router = APIRouter(prefix="/api/projects", tags=["成果导出"])


@router.get("/{project_id}/export/{format}")
def export_project(project_id: int, format: Literal["docx", "pdf"]):
    """按章节树顺序导出 Word 或 PDF，包含未确认但已保存的正文。"""
    project = query_one("SELECT name FROM project WHERE id=%s", (project_id,))
    if not project:
        raise HTTPException(404, "项目不存在")
    rows = query(
        "SELECT n.id,n.parent_id,n.title,c.content FROM chapter_node n "
        "LEFT JOIN section_content c ON n.id=c.chapter_node_id WHERE n.project_id=%s "
        "ORDER BY n.sort_order,n.id", (project_id,))
    if not rows:
        raise HTTPException(409, "请先创建章节后再导出")
    name = project["name"] or "标书"
    data = render(name, rows, format)
    mime = ("application/pdf" if format == "pdf" else
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    filename = quote(name[:100] + "." + format, safe="")
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{filename}"})
