"""从已审查的章节组装安全的 Word 初稿，以独立进程转换同版 PDF。"""
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, Cm
from fastapi import HTTPException
from PIL import Image

from app.core.config import PROJECT_ROOT
from app.services.export_document import body_blocks
from app.services.v2_delivery import as_html, replace_vars

office_lock=Lock()


def copy_layout(doc, source, values):
    """只复制可信的样式属性、页边距及页眉页脚文字和内嵌图，不保留外链、域指令和历史正文。"""
    original=Document(BytesIO(source))
    dest=doc.sections[0]
    section=original.sections[0]
    for name in ("orientation","page_width","page_height","top_margin","bottom_margin",
                 "left_margin","right_margin","header_distance","footer_distance"):
        val=getattr(section,name)
        if val is not None:
            setattr(dest,name,val)
    for name in ["Normal","Title"]+[f"Heading {n}" for n in range(1,10)]:
        if name not in original.styles:
            continue
        src=original.styles[name]
        dst=doc.styles[name]
        for attr in ("size","name","bold","italic"):
            if (value:=getattr(src.font,attr)) is not None:
                setattr(dst.font,attr,value)
        if src.font.color.rgb is not None:
            dst.font.color.rgb=src.font.color.rgb
        for attr in ("alignment","space_before","space_after","first_line_indent","line_spacing"):
            if (value:=getattr(src.paragraph_format,attr)) is not None:
                setattr(dst.paragraph_format,attr,value)
        for node in src.element.iter(qn("w:rFonts")):
            if (font:=node.get(qn("w:eastAsia"))):
                dst.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"),font)
    for src,dst in ((section.header,dest.header),(section.footer,dest.footer)):
        for n,p in enumerate(src.paragraphs):
            target=dst.add_paragraph() if n else dst.paragraphs[0]
            target.alignment=p.alignment
            for node in p._p.iter(qn("a:blip")):
                part=src.part.related_parts.get(node.get(qn("r:embed")))
                if part and part.content_type in ("image/png","image/jpeg"):
                    with Image.open(BytesIO(part.blob)) as image:
                        if image.width*image.height<=16000000:
                            data=BytesIO()
                            image.save(data,"PNG")
                            data.seek(0)
                            target.add_run().add_picture(data,height=Cm(1))
            target.add_run(replace_vars(p.text,values))


def field(p, code, default):
    def flag(name):
        node=OxmlElement("w:fldChar")
        node.set(qn("w:fldCharType"),name)
        p.add_run()._r.append(node)
    flag("begin")
    ins=OxmlElement("w:instrText")
    ins.set(qn("xml:space"),"preserve")
    ins.text=code
    p.add_run()._r.append(ins)
    flag("separate")
    p.add_run(default)
    flag("end")


def insert(doc,html):
    for kind,content in body_blocks({"body":html,"format":"html"}):
        if kind=="table":
            table=doc.add_table(rows=0,cols=len(content[0]))
            table.style="Table Grid"
            for n,row in enumerate(content):
                for cell,value in zip(table.add_row().cells,row):
                    r=cell.paragraphs[0].add_run(value)
                    r.bold=n==0
                    r.font.size=Pt(10)
        elif kind=="image":
            data,w,h=content
            doc.add_picture(data,width=Cm(min(15,20*w/h)))
        elif kind:
            doc.add_heading(content,level=min(9,kind))
        else:
            doc.add_paragraph(content)


def word_document(bundle,style):
    doc=Document()
    lot=bundle["lot"]
    page=doc.sections[0]
    page.page_width,page.page_height=Cm(21),Cm(29.7)
    for name in ["Normal","Title"]+[f"Heading {n}" for n in range(1,10)]:
        st=doc.styles[name]
        st.font.name="Times New Roman"
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"),"宋体" if name=="Normal" else "黑体")
    doc.styles["Normal"].font.size=Pt(12)
    doc.styles["Normal"].paragraph_format.line_spacing=1.5
    if style:
        copy_layout(doc,style["original"],bundle["facts"])
    footer=page.footer.add_paragraph()
    footer.alignment=1
    review=bundle.get("review",{})
    pending=bool(review.get("pending_at"))
    label="待完善内部稿 · 审查未通过" if pending else "内部初稿"
    footer.add_run(f'{label}   R{bundle["revision"]}    ·    ')
    field(footer," PAGE ","1")
    p=doc.add_heading(lot["project_name"],0)
    p.alignment=1
    p=doc.add_paragraph(lot["name"]+"　技术标（"+label+"）")
    p.alignment=1
    if bundle["cover"]:
        doc.add_paragraph(bundle["cover"])
    else:
        insert(doc,as_html(bundle["front"]))
    if pending:
        doc.add_page_break()
        doc.add_paragraph("待完善事项（审查未通过，仅供内部讨论）",style="Title")
        chapters={c["id"]:c["title"] for c in bundle["chapters"]}
        for item in review["issues"]:
            kind="必改" if item["blocking"] else "提示"
            title=chapters.get(item["cid"],"全文")
            doc.add_paragraph(f'【{kind}】{title} · {item["kind"]}　{item["detail"]}')
    doc.add_page_break()
    doc.add_paragraph("目　录",style="Title")
    field(doc.add_paragraph(),' TOC \\o "1-9" \\h \\z \\u ',"\n".join(c["title"] for c in bundle["chapters"]))
    update=OxmlElement("w:updateFields")
    update.set(qn("w:val"),"true")
    doc.settings.element.append(update)
    doc.add_page_break()
    for c in bundle["chapters"]:
        doc.add_heading(c["title"],level=c["level"])
        insert(doc,c["fixed"])
        insert(doc,bundle["sections"][c["id"]]["body"])
    out=BytesIO()
    doc.save(out)
    return out.getvalue()


def render_output(bundle,style,fmt):
    try:
        docx=word_document(bundle,style)
    except Exception as exc:
        raise HTTPException(422,"版式或正文无法排版，请检查模板、表格或选择标准版式") from exc
    if fmt=="docx":
        return docx
    try:
        with office_lock, TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            path=Path(tmp)/"draft.docx"
            path.write_bytes(docx)
            target=path.with_suffix(".pdf")
            if exe:=shutil.which("soffice"):
                cmd=[exe,"-env:UserInstallation="+(Path(tmp)/"office").as_uri(),"--headless","--convert-to",
                     "pdf","--outdir",tmp,str(path)]
            else:
                cmd=[sys.executable,str(PROJECT_ROOT/"scripts"/"v2_pdf.py"),str(path),str(target)]
            subprocess.run(cmd,check=True,timeout=100,capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0)
            pdf=target.read_bytes()
            if not pdf.startswith(b"%PDF"):
                raise ValueError("Invalid output")
            return pdf
    except Exception as exc:
        raise HTTPException(503,"未能完成同版 PDF 转换，请检查 WPS、Word 或 LibreOffice，可先导出 Word") from exc
