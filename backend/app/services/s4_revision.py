"""含图改稿只替换原文中的文字节点。图片、图题和文档结构留在服务端。"""
import json
import re

from bs4 import BeautifulSoup, NavigableString


TASK = (
    '本章含图，按要求只修改原稿中带 id 的文字片段。相邻片段可能属于同一段的不同样式。'
    '只返回 JSON 数组，例如 [{"id":1,"text":"修改后该片段的完整纯文本"}]。'
    '只列变化项，未改片段不返回。不得修改只读项、图号、图片顺序或位置，'
    '不得新增图引、图片、换行、Markdown 或 HTML。无法按要求修改时返回 []。'
)
NUMBER = r"[一二三四五六七八九十百零〇\d]+"
LETTER = r"[A-Za-zＡ-Ｚａ-ｚ]"
LABEL = rf"(?:{LETTER}?{NUMBER}|{LETTER}(?!{LETTER}))(?:\s*[.．—–－\-、~～至]\s*{NUMBER})*"
BRACKETED = rf"(?:（\s*{LABEL}\s*）|\(\s*{LABEL}\s*\))"
FIGURE = re.compile(rf"(?:附图|图)\s*(?:第\s*)?(?:{BRACKETED}|{LABEL}(?:\s*{BRACKETED})?)")


def is_caption(block):
    text = block.get_text().strip()
    if block.name == "figcaption" or re.match(r"^图[题名]\s*[:：]", text):
        return True
    # “图 1 所示区域需复查。”是正文，不能仅凭段首有图号就锁定。
    label = FIGURE.match(text)
    if not label:
        return False
    rest = text[label.end():].lstrip()
    return not (rest.startswith(("所示", "表示", "显示", "中的", "为")) and
                text.endswith(("。", "；", "！", "？")))


class FigureRevision:
    def __init__(self, body, instruction=""):
        self.doc = BeautifulSoup(body, "html.parser")
        self.nodes = {}
        self.parts = []
        # 只保护有图题特征的段落。图片后也可能直接跟正文或表格。
        locked = set()
        for image in self.doc.find_all("img"):
            caption = image.find_next(string=lambda s: s.strip())
            if caption:
                block = self._block(caption)
                if block.get_text().strip().endswith(("示意图", "布置图", "流程图", "平面图")):
                    locked.add(id(block))
        # 仅对明确限定单段的指令收窄范围，跨段任务保持原有片段编号。
        scope = re.match(r"^(?:只|仅)(?:在|修改|改动|将|把|对)(首段|第一段|末段|最后一段)"
                         r"(?!\s*[和及与、到至])", instruction.strip())
        target = None
        if scope:
            paragraphs = [p for p in self.doc.find_all("p", recursive=False)
                          if p.get_text(strip=True) and id(p) not in locked and not is_caption(p)]
            if paragraphs:
                target = paragraphs[0 if scope[1] in ("首段", "第一段") else -1]
        for node in self.doc.descendants:
            if node.name == "img":
                self.parts.append({"只读": "插图"})
            elif type(node) is NavigableString and node.strip():
                block = self._block(node)
                if id(block) in locked or is_caption(block) or (target is not None and block is not target):
                    self.parts.append({"只读": str(node)})
                else:
                    key = len(self.nodes) + 1
                    self.nodes[key] = node
                    self.parts.append({"id": key, "text": str(node)})

    def _block(self, node):
        return node.find_parent(["p", "li", "th", "td", "figcaption", "h1", "h2", "h3", "h4", "h5", "h6"]) or node.parent

    def apply(self, reply):
        try:
            edits = json.loads(reply)
        except (ValueError, RecursionError):
            raise ValueError("改稿格式不完整，已保留原稿，请重试") from None
        if not isinstance(edits, list) or not edits:
            raise ValueError("没有可应用的文字改动，已保留原稿")
        seen = set()
        for edit in edits:
            if not isinstance(edit, dict) or set(edit) != {"id", "text"}:
                raise ValueError("改稿格式异常，已保留原稿")
            key, text = edit["id"], edit["text"]
            if type(key) is not int or key not in self.nodes or key in seen:
                raise ValueError("改稿位置无效或重复，已保留原稿")
            seen.add(key)
            if not isinstance(text, str) or not text.strip() or re.search(r"[\r\n\x00]|!\[|<[^>]+>", text):
                raise ValueError("含图章节仅支持定向替换文字，已保留原稿")
            if FIGURE.findall(text) != FIGURE.findall(self.nodes[key]):
                raise ValueError("改稿涉及图号变化，已保留原稿")
        if all(edit["text"].split() == self.nodes[edit["id"]].split() for edit in edits):
            raise ValueError("没有实际文字变化，已保留原稿")
        # 图号可能被加粗等行内标记拆开，再按完整段落核对。
        blocks = {id(block): block for block in (self._block(self.nodes[key]) for key in seen)}
        numbers = [FIGURE.findall(block.get_text()) for block in blocks.values()]
        for edit in edits:
            self.nodes[edit["id"]].replace_with(edit["text"])
        if numbers != [FIGURE.findall(block.get_text()) for block in blocks.values()]:
            raise ValueError("改稿涉及图号变化，已保留原稿")
        body = str(self.doc)
        if len(body) > 500000:
            raise ValueError("改稿超过正文长度限制，已保留原稿")
        return body
