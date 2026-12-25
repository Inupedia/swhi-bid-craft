"""首页2的本地 DOCX 结构预览。保留空章节，不走历史施组或大模型。"""
from io import BytesIO
import re
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from fastapi import HTTPException

MAX_SIZE = 25 * 1024 * 1024
VARIABLE = re.compile(r"【([^【】\n]{1,48})】|\{\{([^{}\n]{1,48})\}\}|\$\{([^{}\n]{1,48})\}")


def heading_level(p, text):
    style = p.style
    name = style.name if style else ""
    match = re.match(r"^(?:Heading|标题)\s*([1-9])$", name, re.I)
    if match:
        return int(match[1])
    if name.lower().startswith(("toc", "目录")):
        return 0
    for el in (p._p, style.element if style else None):
        prop = el.find(qn("w:pPr")) if el is not None else None
        level = prop.find(qn("w:outlineLvl")) if prop is not None else None
        if level is not None:
            return min(int(level.get(qn("w:val"))) + 1, 9) if int(level.get(qn("w:val"))) < 9 else 0
    if len(text) < 90 and not re.search(r"[。；\t]", text):
        cn = re.match(r"第[一二三四五六七八九十百零〇\d]+([章节篇])", text)
        if cn:
            return 2 if cn[1] == "节" else 1
        num = re.match(r"^(\d{1,3}(?:\.\d{1,3})+)(?=\s|[\u4e00-\u9fff])", text)
        if num:
            return min(9, num[1].count(".") + 1)
    return 0


def parse_docx(data: bytes):
    if len(data) > MAX_SIZE:
        raise HTTPException(413, "Word 文件不能超过 25 MB")
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 3000 or sum(e.file_size for e in entries) > 96 * 1024 * 1024:
                raise HTTPException(413, "文档解压后过大，请拆分文件")
            if any(e.filename.lower().endswith("vbaproject.bin") for e in entries):
                raise HTTPException(422, "请移除文档宏")
        doc = Document(BytesIO(data))
        blocks = []
        size = 0
        for item in doc.iter_inner_content():
            table = isinstance(item, Table)
            if table:
                rows = []
                for row in item._tbl.tr_lst:
                    rows.append(" | ".join(" ".join(n.text or "" for n in cell.iter(qn("w:t")))
                                           for cell in row.tc_lst))
                text = "\n".join(rows).strip()
                level = 0
            else:
                text = item.text.strip()
                level = heading_level(item, text)
            if not text and not level:
                continue
            if not text:
                text = "未命名标题"
            size += len(text)
            if size > 2_000_000 or len(blocks) >= 10000 or len(text) > 100000:
                raise HTTPException(413, "内容过长，请拆分章节或表格后上传")
            mode = "variable" if VARIABLE.search(text) else "fixed"
            blocks.append(dict(text=text, level=level, table=table, mode=mode))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(422, "无法读取文档，请另存为未加密的 .docx 文件") from exc
    if not blocks:
        raise HTTPException(422, "未识别到正文、标题或表格，请检查 Word 内容")
    return blocks
