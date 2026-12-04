"""按飞牛用户 UID 复核文件 ACL（trim.file.checkUserACL）。

上架审核意见：「登录后的文件接口未把路径限制在存储池内」→ 先做了路径守卫（fsguard）。
飞牛开放平台还有一条要求：**应用拥有文件访问权限，不代表当前登录用户有权限**——
列表/预览/下载要 `readable`，创建/修改要 `writable`，删除要 `deletable`。

这里覆盖三件事：
1. UID 只从网关注入的 `X-Trim-Userid` 取，且必须来自 Unix Socket 连接（防伪造）；
2. 没有 token / socket（非飞牛环境、直连端口）时不做 ACL 检查，保持原有行为；
3. 拿到明确结果后按结果判定，接口异常时先拒绝（fail closed），连续失败后短暂降级。
"""
from __future__ import annotations

import pytest

from videosorter import fnos_acl
from videosorter.fnos_acl import PathDenied


class _FakeRequest:
    """够用的假请求：只需要 headers 与 scope["client"]。"""

    def __init__(self, uid: str | None = None, client=None):
        self.headers = {} if uid is None else {"x-trim-userid": uid}
        self.scope = {"client": client}


def _reset() -> None:
    fnos_acl.forget()
    fnos_acl._fail_count = 0
    fnos_acl._degraded_until = 0.0


@pytest.fixture(autouse=True)
def _clean():
    _reset()
    yield
    _reset()


@pytest.fixture()
def fake_acl(monkeypatch):
    """把「飞牛可用」和「ACL 结果」都换成可控的假实现。"""
    monkeypatch.setattr(fnos_acl, "available", lambda: True)
    monkeypatch.setattr(fnos_acl, "_via_gateway", lambda request: True)

    def _set(mapping):
        monkeypatch.setattr(
            fnos_acl, "check_user_acl",
            lambda uid, paths, use_cache=True: {
                str(p): mapping.get(str(p), {"readable": False, "writable": False,
                                             "deletable": False})
                for p in paths})
    return _set


# ---------- UID 来源 ----------

def test_uid_ignored_without_gateway_connection(monkeypatch):
    """直连端口（TCP）时即使带了这个头也不采信——否则任何人都能冒充别的用户。"""
    monkeypatch.setattr(fnos_acl, "available", lambda: True)
    req = _FakeRequest("1000", client=("192.168.5.9", 51234))
    assert fnos_acl.gateway_uid(req) is None


def test_uid_read_from_header_when_via_unix_socket(monkeypatch):
    monkeypatch.setattr(fnos_acl, "available", lambda: True)
    # uvicorn 用 --uds 起服务时 scope["client"] 是 None
    assert fnos_acl.gateway_uid(_FakeRequest("1000", client=None)) == 1000


def test_uid_ignored_when_header_not_numeric(monkeypatch):
    monkeypatch.setattr(fnos_acl, "available", lambda: True)
    assert fnos_acl.gateway_uid(_FakeRequest("admin", client=None)) is None
    assert fnos_acl.gateway_uid(_FakeRequest(None, client=None)) is None


# ---------- 没有飞牛环境时保持原行为 ----------

def test_skips_when_no_token(monkeypatch):
    monkeypatch.delenv(fnos_acl.TOKEN_ENV, raising=False)
    assert fnos_acl.available() is False
    # 不抛异常就是通过
    fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/whatever", "readable")


# ---------- 按结果判定 ----------

def test_require_readable_denied(fake_acl):
    fake_acl({"/vol1/1000/videos": {"readable": False, "writable": True, "deletable": True}})
    with pytest.raises(PathDenied) as e:
        fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/1000/videos", "readable", "目录")
    assert "没有目录的读取权限" in str(e.value)


def test_require_writable_allowed(fake_acl):
    fake_acl({"/vol1/1000/videos": {"readable": True, "writable": True, "deletable": True}})
    fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/1000/videos", "writable", "目录")


def test_denied_paths_lists_only_blocked(fake_acl):
    fake_acl({
        "/vol1/ok": {"readable": True, "writable": True, "deletable": True},
        "/vol1/ro": {"readable": True, "writable": False, "deletable": False},
    })
    out = fnos_acl.denied_paths(_FakeRequest("1000", client=None), ["/vol1/ok", "/vol1/ro"], "writable")
    assert list(out) == ["/vol1/ro"]
    assert "写入权限" in out["/vol1/ro"]


def test_unknown_path_treated_as_denied(fake_acl):
    """接口没返回的路径按全 false 处理（官方要求的保守规则）。"""
    fake_acl({})
    with pytest.raises(PathDenied):
        fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/x", "readable")


def test_api_error_fails_closed(fake_acl, monkeypatch):
    def boom(uid, paths, use_cache=True):
        raise fnos_acl.AclError("socket 不见了")

    monkeypatch.setattr(fnos_acl, "check_user_acl", boom)
    with pytest.raises(PathDenied) as e:
        fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/x", "readable")
    assert "暂时无法确认" in str(e.value)


def test_repeated_errors_degrade_temporarily(fake_acl, monkeypatch):
    """连续失败到阈值后短暂降级，避免老系统上把应用锁死。"""
    calls = {"n": 0}

    def boom(uid, paths, use_cache=True):
        calls["n"] += 1
        raise fnos_acl.AclError("no such req")

    monkeypatch.setattr(fnos_acl, "check_user_acl", boom)
    for _ in range(fnos_acl.FAIL_LIMIT):
        with pytest.raises(PathDenied):
            fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/x", "readable")
    # 降级后不再调用接口，也不再拒绝
    fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/x", "readable")
    assert calls["n"] == fnos_acl.FAIL_LIMIT


def test_cache_reuses_result(monkeypatch):
    """同一个目录在一次请求里会被查多次，20 秒内只调一次网关。"""
    monkeypatch.setattr(fnos_acl, "available", lambda: True)
    monkeypatch.setattr(fnos_acl, "_via_gateway", lambda request: True)
    calls = {"n": 0}

    def fake_call(req, data, timeout=5.0):
        calls["n"] += 1
        assert req == "trim.file.checkUserACL"
        return [{"path": p, "readable": True, "writable": True, "deletable": True}
                for p in data["path"]]

    monkeypatch.setattr(fnos_acl, "call", fake_call)
    fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/a", "readable")
    fnos_acl.require_acl(_FakeRequest("1000", client=None), "/vol1/a", "writable")
    assert calls["n"] == 1


# ---------- 接口层 ----------

def _login(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "admin1234"})
    assert r.status_code == 200, r.text


@pytest.fixture()
def client(env):
    _login(env["client"])
    return env["client"]


def test_fs_list_denied_by_user_acl(env, client, fake_acl):
    src = str(env["src"])
    fake_acl({src: {"readable": False, "writable": False, "deletable": False}})
    r = client.get("/api/fs/list", params={"path": src}, headers={"X-Trim-Userid": "1000"})
    assert r.status_code == 400, r.text
    assert "没有目录的读取权限" in r.json()["detail"]


def test_fs_list_allowed_by_user_acl(env, client, fake_acl):
    src = str(env["src"])
    fake_acl({src: {"readable": True, "writable": False, "deletable": False}})
    r = client.get("/api/fs/list", params={"path": src}, headers={"X-Trim-Userid": "1000"})
    assert r.status_code == 200, r.text


def test_fs_list_untouched_without_gateway_header(env, client, fake_acl):
    """直连端口（没有网关头）时不受 ACL 影响，保持原来的可用性。"""
    src = str(env["src"])
    fake_acl({src: {"readable": False, "writable": False, "deletable": False}})
    r = client.get("/api/fs/list", params={"path": src})
    assert r.status_code == 200, r.text


def test_add_source_denied_by_user_acl(env, client, fake_acl):
    src = str(env["src"])
    fake_acl({src: {"readable": False, "writable": False, "deletable": False}})
    r = client.post("/api/sources", json={"path": src}, headers={"X-Trim-Userid": "1000"})
    assert r.status_code == 400, r.text
    assert "读取权限" in r.json()["detail"]


def test_add_source_allowed_by_user_acl(env, client, fake_acl):
    src = str(env["src"])
    fake_acl({src: {"readable": True, "writable": True, "deletable": True}})
    r = client.post("/api/sources", json={"path": src}, headers={"X-Trim-Userid": "1000"})
    assert r.status_code == 200, r.text


def test_upload_dir_denied_by_user_acl(env, client, fake_acl, tmp_path):
    """上传要「写」权限：ACL 说不能写就 400。"""
    target = tmp_path / "up"
    target.mkdir()
    fake_acl({str(target): {"readable": True, "writable": False, "deletable": False}})
    r = client.post(
        "/api/upload",
        files={"file": ("a.mp4", b"not really a video", "video/mp4")},
        data={"dir": str(target)},
        headers={"X-Trim-Userid": "1000"})
    assert r.status_code == 400, r.text
    assert "写入权限" in r.json()["detail"]
