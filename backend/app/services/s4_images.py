"""S4 正文插图。只接受当前工作区、项目、标段和章节的本地图片。"""
from io import BytesIO
import re

from fastapi import HTTPException
from PIL import Image, ImageOps

from app.core.config import settings
from app.services.storage import LocalStorageService


MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000


def image_folder(pid, lid, cid):
    return f"s4/{pid}/{lid}/{cid}"


def save_image(file, folder):
    data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "图片不能超过 10 MB")
    # 解码后重新编码，避免保留原文件名、定位信息或附加文件内容。
    output = BytesIO()
    try:
        with Image.open(BytesIO(data), formats=("PNG", "JPEG", "WEBP")) as image:
            if image.width * image.height > MAX_PIXELS or getattr(image, "is_animated", False):
                raise HTTPException(422, "仅支持不超过 2500 万像素的静态图片")
            oriented = ImageOps.exif_transpose(image)
            mode = "RGBA" if "A" in oriented.getbands() or "transparency" in oriented.info else "RGB"
            pixels = oriented.convert(mode)
            pixels.info.clear()
            pixels.save(output, "PNG")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(422, "请使用有效的 PNG、JPEG 或 WebP 图片") from None
    saved = LocalStorageService().save(output.getvalue(), "image.png", subdir=folder)
    return "/uploads/" + saved["path"]


def image_attrs(tag, folder):
    src = tag.get("src", "")
    prefix = f"/uploads/{folder}/"
    if not src.startswith(prefix) or not re.fullmatch(r"[0-9]{6}/[a-f0-9]{32}_image\.png", src[len(prefix):]):
        raise HTTPException(422, "图片不属于本章，请通过本章工具栏重新插入")
    root = settings.uploads_dir.resolve()
    path = root / src.removeprefix("/uploads/")
    if path.resolve() != path or not path.is_file():
        raise HTTPException(422, "本章图片不存在，请重新插入后保存")
    return {"src": src, "alt": tag.get("alt", "")[:200]}
