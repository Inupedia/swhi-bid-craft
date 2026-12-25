"""系统账号与用户业务模式。仅由服务器生成模式名。"""
from hashlib import sha256
from uuid import uuid4

from psycopg import sql

from app.core.config import PROJECT_ROOT
from app.core.database import query_one

COOKIE = "bidcraft_session"
SCRIPTS = PROJECT_ROOT / "scripts"
FIELDS = "id, username, role, enabled, can_ai, can_export, created_at"


def setup_accounts(conn, ddl):
    conn.execute((SCRIPTS / "init_auth.sql").read_text("utf8"))
    for row in conn.execute("SELECT workspace FROM bidcraft_auth.users WHERE workspace <> 'public'").fetchall():
        provision(conn, row["workspace"], ddl)
    conn.execute("SET LOCAL search_path TO public")


def provision(conn, name, ddl=None):
    schema = sql.Identifier(name)
    conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
    conn.execute(sql.SQL("SET LOCAL search_path TO {}").format(schema))
    conn.execute(ddl or (SCRIPTS / "init_db.sql").read_text("utf8"))
    # 共享编号序列，保证 URL、后台取消标记等在不同账号之间也不重号。
    tables = conn.execute("""
        SELECT table_name FROM information_schema.columns
        WHERE table_schema = current_schema() AND column_name='id' AND is_identity='YES'
    """).fetchall()
    for row in tables:
        table = row["table_name"]
        conn.execute(sql.SQL("ALTER TABLE {} ALTER COLUMN id DROP IDENTITY").format(sql.Identifier(table)))
        conn.execute(sql.SQL("ALTER TABLE {} ALTER COLUMN id SET DEFAULT nextval({}::regclass)").format(
            sql.Identifier(table), sql.Literal(f"public.{table}_id_seq")))


def register(conn, username, password_hash):
    conn.execute("LOCK TABLE bidcraft_auth.users IN SHARE ROW EXCLUSIVE MODE")
    first = not conn.execute("SELECT 1 FROM bidcraft_auth.users LIMIT 1").fetchone()
    name = "public" if first else "user_" + uuid4().hex
    user = conn.execute(
        f"INSERT INTO bidcraft_auth.users (username,password_hash,role,can_ai,workspace) "
        f"VALUES (%s,%s,%s,%s,%s) RETURNING {FIELDS}",
        (username, password_hash, "admin" if first else "editor", first, name),
    ).fetchone()
    if not first:
        provision(conn, name)
    return user


def digest(token):
    return sha256(token.encode()).hexdigest()


def authenticate(token):
    return query_one(
        f"SELECT {FIELDS},workspace FROM bidcraft_auth.users WHERE enabled AND id = "
        "(SELECT user_id FROM bidcraft_auth.sessions WHERE digest=%s AND expires_at>now())",
        (digest(token),),
    )
