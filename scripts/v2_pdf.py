"""仅转换程序生成的独立 DOCX，保留已打开的 Office 文档。"""
import sys
from win32com.client import DispatchEx


def convert(source, target):
    try:
        app = DispatchEx("KWPS.Application")
    except Exception:
        app = DispatchEx("Word.Application")
    document = None
    owned = False
    try:
        owned = not app.Visible and app.Documents.Count == 0
        if owned:
            app.DisplayAlerts = 0
        document = app.Documents.Open(source, False, True, False)
        for i in range(document.TablesOfContents.Count):
            document.TablesOfContents.Item(i+1).Update()
        document.ExportAsFixedFormat(target, 17)
    finally:
        if document is not None:
            document.Close(0)
        if owned and app.Documents.Count == 0:
            app.Quit(0)


if __name__ == "__main__":
    convert(*sys.argv[1:])
