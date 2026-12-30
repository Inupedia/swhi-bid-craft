"""S4 插图本机回归。只用内存合成图片和临时目录，不连接数据库。"""
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from bs4 import BeautifulSoup
from fastapi import HTTPException
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.core.config import settings
from app.services.s4_images import image_folder, save_image
from app.services.s4_revision import FigureRevision
from app.services.v2_delivery import clean


class ChapterImages(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = patch.object(settings, "upload_root", Path(temp.name) / "uploads")
        root.start()
        self.addCleanup(root.stop)
        self.folder = image_folder(uuid4(), uuid4(), uuid4())

    def upload(self, fmt="PNG"):
        data = BytesIO()
        Image.new("RGB", (48, 24), "blue").save(data, fmt)
        data.seek(0)
        return save_image(data, self.folder)

    def test_round_trip(self):
        for fmt in ("PNG", "JPEG", "WEBP"):
            with self.subTest(fmt=fmt):
                src = self.upload(fmt)
                raw = f'<p>见图 1</p><img src="{src}" alt="示意" onerror="x"><p>图 1</p>'
                body = clean(raw, images=self.folder)
                self.assertEqual(clean(body, images=self.folder), body)
                soup = BeautifulSoup(body, "html.parser")
                self.assertEqual(soup.img.attrs, {"src": src, "alt": "示意"})
                self.assertEqual(soup.img.previous_sibling.text, "见图 1")
                self.assertEqual(soup.img.next_sibling.text, "图 1")
                self.assertNotIn("<img", clean(raw))

    def test_reject_invalid_images(self):
        with self.assertRaises(HTTPException):
            save_image(BytesIO(b"invalid"), self.folder)
        src = self.upload()
        other = image_folder(uuid4(), uuid4(), uuid4())
        for url in (src, "https://invalid.example/test.png", "data:image/png;base64,AA=="):
            with self.assertRaises(HTTPException):
                clean(f'<img src="{url}">', images=other)
        (settings.uploads_dir / src.removeprefix("/uploads/")).unlink()
        with self.assertRaises(HTTPException):
            clean(f'<img src="{src}">', images=self.folder)


class FigureEditing(unittest.TestCase):
    body = ('<p>见图 1。</p><img src="/uploads/a.png"/><p>图 1　<strong>甲</strong></p>'
            '<p>见图 2-1。</p><img src="/uploads/b.png"/><p>图 2-1　乙</p>'
            '<table><tr><td>说明</td></tr></table>')

    def test_only_target_changes(self):
        revision = FigureRevision(self.body)
        self.assertNotIn("/uploads/", str(revision.parts))
        self.assertEqual([p["text"] for p in revision.parts if "id" in p], ["见图 1。", "见图 2-1。", "说明"])
        reply = '[{"id":2,"text":"详见图 2-1。"}]'
        self.assertEqual(revision.apply(reply), self.body.replace("见图 2-1。", "详见图 2-1。"))

    def test_invalid_edits_rejected(self):
        for reply in ('[]', '正文', '[{"id":1,"text":"见图 2。"}]', '[{"id":99,"text":"未知"}]',
                      '[{"id":1,"text":"见图 1。"},{"id":1,"text":"见图 1。"}]',
                      '[{"id":3,"text":"<img src=x>"}]'):
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                FigureRevision(self.body).apply(reply)

    def test_split_reference(self):
        with self.assertRaises(ValueError):
            FigureRevision('<p>见图 <b>1</b>。</p><img src="a"/><p>图 1　甲</p>').apply(
                '[{"id":2,"text":"9"}]')

    def test_special_labels_and_captions(self):
        for label in ("图（1）", "图(2)", "图 A", "图Ｂ", "附图 A-1", "图 2-1（a）", "图三"):
            with self.subTest(label=label):
                body = f'<p>见{label}。</p><img src="a"/><p><b>{label}</b>　示意</p>'
                rev = FigureRevision(body)
                self.assertEqual(list(rev.nodes.values()), [f"见{label}。"])
                with self.assertRaisesRegex(ValueError, "图号"):
                    rev.apply('[{"id":1,"text":"见图 99。"}]')
        with self.assertRaisesRegex(ValueError, "图号"):
            FigureRevision('<p>见图（<b>1</b>）。</p><img src="a"/>').apply(
                '[{"id":2,"text":"2"}]')

    def test_image_without_caption(self):
        body = '<img src="a"/><p>由记录员复核水位。</p><p>图 1 所示区域需复查。</p>'
        rev = FigureRevision(body)
        self.assertEqual(len(rev.nodes), 2)
        self.assertEqual(rev.apply('[{"id":1,"text":"由检查员复核水位。"}]'),
                         body.replace("记录员", "检查员"))
        for caption in ("图题：范围", "测线布置图", "图 1　测区范围。"):
            self.assertFalse(FigureRevision(f'<img src="a"/><p>{caption}</p>').nodes)

    def test_no_effective_edit(self):
        for text in ("说明", " 说明 "):
            with self.assertRaisesRegex(ValueError, "没有实际文字变化"):
                FigureRevision(self.body).apply('[{"id":3,"text":"' + text + '"}]')

    def test_explicit_paragraph_scope(self):
        body = '<p>首句。</p><p></p><img src="a"/><p>图 1　标题</p><p>末句。</p>'
        first = FigureRevision(body, "只在首段末尾追加一句。")
        self.assertEqual(list(first.nodes.values()), ["首句。"])
        with self.assertRaises(ValueError):
            first.apply('[{"id":2,"text":"末句。追加。"}]')
        last = FigureRevision(body, "仅修改最后一段。")
        self.assertEqual(list(last.nodes.values()), ["末句。"])
        self.assertEqual(len(FigureRevision(body, "只在首段和末段追加。").nodes), 2)


if __name__ == "__main__":
    unittest.main()
