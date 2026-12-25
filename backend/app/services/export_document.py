"""将同一份章节、段落、表格与插图依次排版为 A4 版式。"""
from collections import defaultdict
from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlsplit
from xml.sax.saxutils import escape

from bs4 import BeautifulSoup, NavigableString
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from markdown import markdown
from PIL import Image as PILImage
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Image, LongTable, Paragraph, SimpleDocTemplate, Spacer

from app.core.config import settings


def local_image(src):
    url = urlsplit(src)
    if url.netloc or url.scheme or not url.path.startswith("/uploads/"):
        return None
    root = settings.uploads_dir.resolve()
    rel = unquote(url.path[len("/uploads/"):])
    if ":" in rel:
        return None
    try:
        path = (root / rel).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
        with PILImage.open(path) as img:
            if img.width * img.height > 25000000:
                return None
            data = BytesIO()
            img.convert("RGB").save(data, "PNG")
            data.seek(0)
            return data, img.width, img.height
    except (OSError, ValueError, PILImage.DecompressionBombError):
        return None


def body_blocks(content):
    body = content.get("body") or ""
    if content.get("format") == "md":
        body = markdown(body, extensions=["tables", "fenced_code", "nl2br"])
    soup = BeautifulSoup(body, "html.parser")
    for item in soup.select("script,style,iframe,object"):
        item.decompose()
    for diagram in soup.select("[data-code]"):
        diagram.replace_with(soup.new_tag("pre", string=diagram.get("data-code", "")))
    for br in soup.find_all("br"):
        br.replace_with("\n")
    # 嵌在段落中的图片单独排版。
    def walk(node, prefix="", level=0):
        text = prefix
        for part in node.children:
            if isinstance(part, NavigableString):
                text += str(part)
            elif part.name in ("p","div","section","ul","ol","li","blockquote","pre","table","img",
                               "h1","h2","h3","h4","h5","h6") or part.find("img"):
                if text.strip() and text != prefix:
                    yield level, text.strip()
                    text = ""
                if part.name == "img":
                    image = local_image(part.get("src", ""))
                    yield ("image", image) if image else (0, part.get("alt") or "【图片不可用】")
                elif part.name == "table":
                    rows = [[c.get_text(" ", strip=True) for c in r.find_all(["td","th"])]
                            for r in part.find_all("tr")]
                    rows = [r for r in rows if r]
                    if rows:
                        width = max(map(len, rows))
                        yield "table", [r + [""] * (width-len(r)) for r in rows]
                else:
                    bullet = ""
                    if part.name == "li":
                        bullet = (str(len(part.find_previous_siblings("li"))+1)+". "
                                  if node.name == "ol" else "• ")
                    sublevel = int(part.name[1])+1 if part.name.startswith("h") and part.name[1:].isdigit() else 0
                    yield from walk(part, text + bullet, sublevel)
                    text = ""
            else:
                text += part.get_text()
        if text.strip() and text != prefix:
            yield level, text.strip()
    yield from walk(soup)


def blocks(name, rows):
    yield "title", name
    children = defaultdict(list)
    ids = {row["id"] for row in rows}
    for row in rows:
        parent = row["parent_id"]
        children[parent if parent in ids else None].append(row)
    seen = set()
    def visit(row, depth):
        if row["id"] in seen:
            return
        seen.add(row["id"])
        yield depth, row["title"]
        yield from body_blocks(row["content"] or {})
        for child in children[row["id"]]:
            yield from visit(child, depth+1)
    for row in children[None] + rows:
        yield from visit(row, 1)


def word(out, items):
    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(2.5)
    footer = page.footer.paragraphs[0]
    footer.alignment = 1
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)

    def add(p, text, size, bold=False):
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        run.font.name = "Times New Roman"
        run.font.color.rgb = RGBColor.from_string("183153" if bold else "202937")
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体" if bold else "宋体")

    for kind, data in items:
        if kind == "image":
            stream, w, h = data
            doc.add_picture(stream, width=Cm(min(16, 21*w/h, w/37.8)))
            doc.paragraphs[-1].alignment = 1
        elif kind == "table":
            table = doc.add_table(rows=0, cols=len(data[0]))
            table.style = "Table Grid"
            for i, row in enumerate(data):
                cells = table.add_row().cells
                for cell, value in zip(cells, row):
                    add(cell.paragraphs[0], value, 10, i == 0)
        elif kind == "title":
            p = doc.add_paragraph()
            p.alignment = 1
            add(p, data, 23, True)
        elif kind:
            add(doc.add_heading(level=min(kind, 9)), data, max(12, 19-kind*2), True)
        else:
            p = doc.add_paragraph()
            p.paragraph_format.line_spacing = 1.5
            add(p, data, 12)
    doc.save(out)


_font_lock = Lock()


def pdf_font():
    with _font_lock:
        if "BidSong" in pdfmetrics.getRegisteredFontNames():
            return "BidSong"
        for path in ("C:/Windows/Fonts/simsun.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"):
            if Path(path).is_file():
                pdfmetrics.registerFont(TTFont("BidSong", path, subfontIndex=0))
                return "BidSong"
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        return "STSong-Light"


def pdf(out, items):
    font = pdf_font()
    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=64, rightMargin=64, topMargin=65, bottomMargin=62)
    story = []

    def para(text, size, heading=False, center=False):
        style = ParagraphStyle("body", fontName=font, fontSize=size, wordWrap="CJK",
                               leading=size*1.65, spaceBefore=10 if heading else 0,
                               spaceAfter=6, alignment=1 if center else 0, keepWithNext=heading,
                               textColor=colors.HexColor("#183153" if heading else "#202937"))
        return Paragraph(escape(text).replace("\n", "<br/>"), style)

    for kind, data in items:
        if kind == "table":
            rows = [[para(value, 10) for value in row] for row in data]
            story.append(LongTable(rows, colWidths=(doc.width-14)/len(rows[0]), repeatRows=1,
                                   splitInRow=1, style=[
                                       ("GRID", (0,0), (-1,-1), .4, colors.HexColor("#9aabbe")),
                                       ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#e9eff8")),
                                       ("VALIGN", (0,0), (-1,-1), "MIDDLE")]))
            story.append(Spacer(1, 8))
        elif kind == "image":
            stream, w, h = data
            scale = min(.75, (doc.width-14)/w, 580/h)
            story.append(Image(stream, w*scale, h*scale))
        elif kind == "title":
            doc.title = data
            story.append(para(data, 22, True, True))
        else:
            story.append(para(data, max(12, 19-kind*2) if kind else 12, bool(kind)))

    def footer(canvas, document):
        canvas.setFont(font, 10)
        canvas.drawCentredString(A4[0]/2, 32, str(document.page))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


def render(name, rows, format):
    out = BytesIO()
    (word if format == "docx" else pdf)(out, blocks(name, rows))
    return out.getvalue()
