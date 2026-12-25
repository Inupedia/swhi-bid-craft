"""请求与后台线程共享当前用户的数据库 schema 和权限。"""
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar, copy_context
from threading import Thread

workspace = ContextVar("workspace", default=None)
ai_allowed = ContextVar("ai_allowed", default=True)


class WorkspacePool(ThreadPoolExecutor):
    def submit(self, fn, /, *args, **kwargs):
        return super().submit(copy_context().run, fn, *args, **kwargs)


def start_worker(fn):
    Thread(target=copy_context().run, args=(fn,), daemon=True).start()
