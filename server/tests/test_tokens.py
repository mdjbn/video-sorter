"""登录记录不该越堆越多：同一个浏览器重复登录只留一条。

历史版本每次登录都 INSERT 一条、只有「退出登录」才删，于是「已登录的设备」里
同一个浏览器会刷出一长串一模一样的记录。现在按 User-Agent 认「同一台设备」。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from videosorter.state import get_state  # noqa: E402


def _login(c, ua: str) -> str:
    r = c.post("/api/auth/login", json={"username": "admin", "password": "admin1234"},
               headers={"User-Agent": ua})
    assert r.status_code == 200
    return r.json()["token"]


def _count(env, ua: str) -> int:
    row = get_state().db.query_one("SELECT COUNT(*) AS n FROM tokens WHERE user_agent=?", (ua,))
    return int(row["n"])


def test_same_browser_relogin_keeps_one_row(env) -> None:
    c = env["client"]
    tokens = [_login(c, "SameBrowser/1.0") for _ in range(3)]
    assert _count(env, "SameBrowser/1.0") == 1
    # 留下的是最后发的那条：前两条已经被替换掉，不能再用来访问
    h_old = {"Authorization": f"Bearer {tokens[0]}"}
    assert c.get("/api/auth/me", headers=h_old).status_code == 401
    h_new = {"Authorization": f"Bearer {tokens[-1]}"}
    assert c.get("/api/auth/me", headers=h_new).status_code == 200


def test_different_browsers_keep_separate_rows(env) -> None:
    c = env["client"]
    a = _login(c, "Device-A/1.0")
    b = _login(c, "Device-B/1.0")
    assert _count(env, "Device-A/1.0") == 1
    assert _count(env, "Device-B/1.0") == 1
    # 两台设备互不影响，都还能用
    for t in (a, b):
        assert c.get("/api/auth/me", headers={"Authorization": f"Bearer {t}"}).status_code == 200


def test_dedupe_browsers_merges_history(env) -> None:
    st = get_state()
    # 模拟老版本留下的历史记录：同 UA 三条（绕开登录时的替换逻辑直接插）
    for i in range(3):
        st.auth.issue_token(1, "Legacy/1.0")
    assert _count(env, "Legacy/1.0") == 3
    merged = st.auth.dedupe_browsers()
    assert merged == 2
    assert _count(env, "Legacy/1.0") == 1


def test_prune_tokens_drops_stale_rows(env) -> None:
    st = get_state()
    stale = st.auth.issue_token(1, "Old/1.0")
    fresh = st.auth.issue_token(1, "New/1.0")
    st.db.execute("UPDATE tokens SET last_used_at=? WHERE token=?",
                  ("2020-01-01T00:00:00+08:00", stale))
    assert st.auth.prune_tokens(30) == 1
    left = {r["token"] for r in st.db.query("SELECT token FROM tokens")}
    assert fresh in left and stale not in left


def test_revoke_others_keeps_current(env) -> None:
    c = env["client"]
    keep = _login(c, "Mine/1.0")
    other = _login(c, "Other/1.0")
    r = c.post("/api/auth/revoke-others", headers={"Authorization": f"Bearer {keep}"})
    assert r.status_code == 200
    assert r.json()["revoked"] == 1
    assert c.get("/api/auth/me", headers={"Authorization": f"Bearer {keep}"}).status_code == 200
    assert c.get("/api/auth/me", headers={"Authorization": f"Bearer {other}"}).status_code == 401
