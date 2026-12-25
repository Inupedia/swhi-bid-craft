"""环境自检脚本：验证配置项 / PostgreSQL / 大模型端点 / MinerU token / Python 依赖。

用法：
    python scripts/check_env.py            # 只自检，不改动数据库
    python scripts/check_env.py --init-db   # 自检 + 建表 + 结构迁移
"""
import argparse
import base64
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

# 每一项配置缺失时的可操作提示（自检失败时打印，避免用户面对裸报错不知所措）
HINTS = {
    "LLM_API_KEY": "去 https://platform.deepseek.com 创建密钥，填入 .env 的 LLM_API_KEY",
    "MINERU_API_TOKEN": "去 https://mineru.net → API 管理 → 创建 Token，填入 .env 的 MINERU_API_TOKEN",
}


class MissingCredential(Exception):
    """第三方服务尚未配置，不影响启动。"""


def check_env_file() -> str:
    """确认 .env 存在且有必填项，缺失时给出可操作提示。"""
    from app.core.config import settings

    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        raise RuntimeError(
            "项目根目录没有 .env 文件。\n"
            "        → 执行：cp .env.example .env\n"
            "        → 然后按 .env.example 里的注释填写 PostgreSQL 连接参数"
        )

    if not all(v.strip() for v in (settings.postgres_host, settings.postgres_user, settings.postgres_database)):
        raise RuntimeError("请配置 POSTGRES_HOST、POSTGRES_USER 和 POSTGRES_DATABASE")
    return f".env 已加载（PostgreSQL={settings.postgres_host}:{settings.postgres_port}/{settings.postgres_database}）"


def check_postgres() -> str:
    from app.core.database import check_connection

    ver = check_connection()
    return f"PostgreSQL 连接成功（{ver}）"


def init_db() -> str:
    """完整执行含函数体和增量迁移的 SQL，任一语句失败则整体回滚。"""
    from app.core.database import connect

    raw = (PROJECT_ROOT / "scripts" / "init_db.sql").read_text(encoding="utf-8")
    with connect() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute(raw)
        if cur.execute("SELECT current_schema() AS s").fetchone()["s"] == "public":
            from app.core.accounts import setup_accounts
            setup_accounts(conn, raw)
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema() ORDER BY tablename")
        tables = [r["tablename"] for r in cur.fetchall()]
    return f"建表和结构迁移完成，共 {len(tables)} 张表: {', '.join(tables)}"


def check_llm() -> str:
    import httpx
    from app.core.config import settings

    if not settings.llm_api_key.strip():
        raise MissingCredential(HINTS["LLM_API_KEY"])
    if not settings.llm_base_url.strip():
        raise RuntimeError("LLM_BASE_URL 为空 —— 填写你的 OpenAI 兼容端点地址（见 .env.example）")
    try:
        r = httpx.get(
            f"{settings.llm_base_url.rstrip('/')}/models",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            timeout=15, trust_env=False,
        )
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"无法连接 {settings.llm_base_url} —— 检查网络或地址是否正确（{e}）") from e
    if r.status_code in (401, 403):
        raise RuntimeError(f"鉴权失败（HTTP {r.status_code}）—— {HINTS['LLM_API_KEY']}")
    r.raise_for_status()
    ids = [m.get("id", "") for m in r.json().get("data", [])]
    if not ids:
        raise RuntimeError("端点连通但没返回任何模型 —— 确认该地址是 OpenAI 兼容的 /v1 端点")
    model_ok = settings.text_model in ids
    return (
        f"大模型端点连通（可用模型 {len(ids)} 个，"
        f"{'已包含' if model_ok else '未直接列出'} TEXT_MODEL={settings.text_model}）"
    )


def check_mineru() -> str:
    """离线检查 MinerU 凭据，仅 JWT 可读取有效期。"""
    from app.core.config import settings

    token = settings.mineru_api_token.strip()
    if not token:
        raise MissingCredential(HINTS["MINERU_API_TOKEN"])
    if token.startswith("sk-") and token[3:].isascii() and token[3:].isalnum():
        return "MinerU API Token 已配置（离线检查，未验证鉴权与有效期）"
    if token.count(".") != 2:
        raise RuntimeError(f"MinerU Token 格式不对（支持 sk- 开头的令牌或 JWT）—— {HINTS['MINERU_API_TOKEN']}")
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    try:
        exp = json.loads(base64.urlsafe_b64decode(payload))["exp"]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"无法解析 MinerU Token —— {HINTS['MINERU_API_TOKEN']}") from e
    from datetime import datetime

    exp_dt = datetime.fromtimestamp(exp)
    days = (exp_dt - datetime.now()).days
    if days < 0:
        raise RuntimeError(
            f"MinerU Token 已于 {exp_dt:%Y-%m-%d %H:%M} 过期 —— {HINTS['MINERU_API_TOKEN']}"
        )
    warn = "  ⚠ 即将到期，请提前续期！" if days < 7 else ""
    return f"MinerU token 有效期至 {exp_dt:%Y-%m-%d %H:%M}（剩 {days} 天）{warn}"


def check_packages() -> str:
    import importlib.util

    names = ["fastapi", "uvicorn", "psycopg", "langgraph.checkpoint.postgres", "httpx", "langgraph", "docx"]
    missing = [n for n in names if importlib.util.find_spec(n.replace("-", "_")) is None]
    if missing:
        raise RuntimeError(
            f"缺少依赖 {missing} —— 执行：pip install -r backend/requirements.txt"
        )
    return "依赖齐全"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="四川水发 环境自检 / 建表")
    parser.add_argument("--init-db", action="store_true", help="执行建表 SQL 与结构迁移")
    args = parser.parse_args()

    print("=== 四川水发 · 环境自检 ===\n")

    checks = [
        ("Python 依赖", check_packages),
        ("配置文件", check_env_file),
        ("PostgreSQL", check_postgres),
    ]
    if args.init_db:
        checks.append(("建表", init_db))
    checks.extend([("大模型端点", check_llm), ("MinerU", check_mineru)])
    failed = 0
    for name, fn in checks:
        try:
            print(f"[OK]   {name}: {fn()}")
        except MissingCredential as e:
            print(f"[SKIP] {name} 未配置，相关功能不可用。{e}")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print(f"[FAIL] {name}: {e}")

    print()
    if failed:
        print(f"=== 自检结束：{failed} 项需要处理（对照上方提示逐项修复后重跑）===")
        sys.exit(1)
    print("=== 已检查的项目通过，可以启动了 ===")
    print("    一键启动：scripts/start_dev.bat（Windows） 或 bash scripts/start_dev.sh（macOS/Linux）")
