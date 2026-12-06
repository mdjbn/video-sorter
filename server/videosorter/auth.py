"""单用户认证：PBKDF2 口令散列 + 服务端签发的随机令牌。

网页端用 HttpOnly Cookie，手机端用 Authorization: Bearer <token>，两者共用一张表。
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from typing import Any

from .db import Database, now_iso

ITERATIONS = 200_000
TOKEN_BYTES = 32

# 首装口令。上架审核（fnOS 应用中心自查第 2 条）对「装好就能用默认口令进」很敏感，
# 所以只要还停在这个口令上，就要求先改密码 —— 见 must_change_password()。
DEFAULT_PASSWORD = "admin1234"


def hash_password(password: str, *, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = hashed.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters)
        )
        return hmac.compare_digest(dk.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


class AuthService:
    def __init__(self, db: Database, username: str = "admin", password: str = DEFAULT_PASSWORD):
        self.db = db
        self._default_cache: bool | None = None
        self.ensure_user(username, password)

    def ensure_user(self, username: str, password: str) -> None:
        row = self.db.query_one("SELECT id FROM users LIMIT 1")
        if row is None:
            self.db.execute(
                "INSERT INTO users (username, pass_hash, created_at) VALUES (?,?,?)",
                (username, hash_password(password), now_iso()),
            )

    # ---------- 用户 ----------
    def user(self) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT id, username, created_at FROM users LIMIT 1")
        return dict(row) if row else None

    def check_credentials(self, username: str, password: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM users WHERE username=?", (username,))
        if row and verify_password(password, row["pass_hash"]):
            return {"id": row["id"], "username": row["username"]}
        return None

    def is_default_password(self) -> bool:
        """当前口令是否仍是首装默认口令。

        pbkdf2 一次要几十毫秒，而 require_user 每个请求都会问一次，所以结果缓存在进程里，
        改密码时清掉。老库不额外存标记 —— 直接验证哈希，升级后也能正确判断出
        「这个人早就改过密码了，别打扰他」。
        """
        if self._default_cache is None:
            row = self.db.query_one("SELECT pass_hash FROM users LIMIT 1")
            self._default_cache = bool(row) and verify_password(DEFAULT_PASSWORD, row["pass_hash"])
        return bool(self._default_cache)

    def must_change_password(self) -> bool:
        return self.is_default_password()

    def change_password(self, old_password: str, new_password: str) -> tuple[bool, str]:
        row = self.db.query_one("SELECT * FROM users LIMIT 1")
        if not row:
            return False, "账号不存在"
        if not verify_password(old_password, row["pass_hash"]):
            return False, "当前密码不正确"
        if len(new_password) < 6:
            return False, "新密码至少 6 位"
        self.db.execute("UPDATE users SET pass_hash=? WHERE id=?", (hash_password(new_password), row["id"]))
        self._default_cache = None
        self.revoke_all()
        return True, "密码已更新，请重新登录"

    def rename_user(self, new_name: str) -> tuple[bool, str]:
        new_name = new_name.strip()
        if len(new_name) < 2:
            return False, "用户名至少 2 个字符"
        row = self.db.query_one("SELECT id FROM users LIMIT 1")
        if not row:
            return False, "账号不存在"
        self.db.execute("UPDATE users SET username=? WHERE id=?", (new_name, row["id"]))
        return True, "用户名已更新"

    # ---------- 令牌 ----------
    def issue_token(self, user_id: int, user_agent: str = "") -> str:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        self.db.execute(
            "INSERT INTO tokens (token, user_id, created_at, last_used_at, user_agent)"
            " VALUES (?,?,?,?,?)",
            (token, user_id, now_iso(), now_iso(), (user_agent or "")[:200]),
        )
        return token

    def verify_token(self, token: str | None) -> bool:
        if not token:
            return False
        row = self.db.query_one("SELECT user_id FROM tokens WHERE token=?", (token,))
        if not row:
            return False
        self.db.execute("UPDATE tokens SET last_used_at=? WHERE token=?", (now_iso(), token))
        return True

    def revoke(self, token: str) -> None:
        self.db.execute("DELETE FROM tokens WHERE token=?", (token,))

    def revoke_all(self) -> None:
        self.db.execute("DELETE FROM tokens")

    def revoke_others(self, keep: str) -> int:
        """退出其它设备，保留当前这条会话。"""
        with self.db.tx() as c:
            cur = c.execute("DELETE FROM tokens WHERE token<>?", (keep,))
            return int(cur.rowcount or 0)

    def replace_same_browser(self, user_id: int, user_agent: str, keep: str) -> int:
        """同一浏览器（UA 相同）重新登录时，把它自己的旧令牌删掉。

        每次登录都会新发一条令牌；同一个浏览器反复登录就会堆出「同一台电脑」的一串记录，
        「已登录的设备」里全是噪音。这里只保留刚发的这条，其它设备（UA 不同）不受影响。
        """
        ua = (user_agent or "")[:200]
        if not ua:
            return 0
        with self.db.tx() as c:
            cur = c.execute(
                "DELETE FROM tokens WHERE user_id=? AND token<>? AND user_agent=?",
                (user_id, keep, ua),
            )
            return int(cur.rowcount or 0)

    def dedupe_browsers(self) -> int:
        """把同一用户、同一 UA 的历史旧令牌合并成一条（保留最新的那条）。

        历史版本每次登录都发新令牌且从不清理，库里可能已经堆了很多条；启动时跑一次，
        「已登录的设备」立刻变干净。注意老库里 user_agent 全是空串，会被合并成一条 ——
        升级后其它设备需要重新登录一次（一次性，之后不会再有）。
        """
        with self.db.tx() as c:
            cur = c.execute(
                "DELETE FROM tokens WHERE rowid NOT IN ("
                " SELECT MAX(rowid) FROM tokens GROUP BY user_id, user_agent)"
            )
            return int(cur.rowcount or 0)

    def prune_tokens(self, days: int = 30) -> int:
        """清掉长期没动过的令牌（换了设备、清了 Cookie 之后留下的孤儿记录）。

        用 SQLite 的 datetime() 比较：created_at / last_used_at 存的是带时区偏移的
        ISO 串（+08:00），直接字符串比较会错。
        """
        with self.db.tx() as c:
            cur = c.execute(
                "DELETE FROM tokens WHERE datetime(COALESCE(last_used_at, created_at))"
                " < datetime('now', ?)",
                (f"-{int(days)} days",),
            )
            return int(cur.rowcount or 0)

    def sessions(self, current: str | None = None) -> list[dict[str, Any]]:
        return [
            {"token": r["token"][:8] + "…", "created_at": r["created_at"],
             "last_used_at": r["last_used_at"],
             "user_agent": r["user_agent"] or "",
             "current": bool(current) and r["token"] == current}
            for r in self.db.query("SELECT * FROM tokens ORDER BY created_at DESC")
        ]
