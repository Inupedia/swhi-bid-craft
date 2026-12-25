"""PostgreSQL 同步访问，业务连接按线程复用，检查点使用独立连接。"""
import threading

import psycopg
from psycopg import sql
from app.core.workspace import workspace
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from app.core.config import settings

_local = threading.local()


def connect() -> psycopg.Connection:
    """新建连接，由调用者关闭。自动提交也支持显式的 transaction()。"""
    conn = psycopg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password,
        dbname=settings.postgres_database,
        connect_timeout=10,
        autocommit=True,
        row_factory=dict_row,
    )
    if schema := workspace.get():
        conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
    return conn


def get_conn() -> psycopg.Connection:
    """只在空闲时检测断线。事务中不切换连接，也不重放写操作。"""
    conn = getattr(_local, "conn", None)
    if conn is not None and getattr(_local, "schema", None) != workspace.get():
        close_thread_conn()
        conn = None
    if conn is not None and not conn.closed:
        if conn.info.transaction_status != TransactionStatus.IDLE:
            return conn
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
            return conn
        except (psycopg.OperationalError, psycopg.InterfaceError):
            close_thread_conn()
    _local.schema = workspace.get()
    _local.conn = connect()
    return _local.conn


def query(sql: str, params: tuple = ()) -> list[dict]:
    with get_conn().cursor() as cur:
        cur.execute(sql, params or None)
        return cur.fetchall()


def query_one(sql: str, params: tuple = ()) -> dict | None:
    with get_conn().cursor() as cur:
        cur.execute(sql, params or None)
        return cur.fetchone()


def execute(sql: str, params: tuple = ()) -> int:
    """INSERT ... RETURNING id 返回新主键，其余写操作返回影响行数。"""
    with get_conn().cursor() as cur:
        cur.execute(sql, params or None)
        if cur.description is not None:
            row = cur.fetchone()
            return row["id"] if row else 0
        return cur.rowcount


def check_connection() -> str:
    return query_one("SELECT version() AS version")["version"]


def close_thread_conn() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        _local.conn = None
        conn.close()
