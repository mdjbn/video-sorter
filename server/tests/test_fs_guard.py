"""文件接口的路径守卫（videosorter.fsguard）——上架审核整改的回归测试。

审核意见：「登录后的文件接口未把路径限制在存储池内，可以列出系统根目录、/etc、/tmp，
并把这些路径添加为视频源或上传目标。」这组用例逐条钉住：

- 系统目录（/etc、/tmp、/）不能列、不能加成源目录/标签目录/上传目录；
- `..` 穿越、`%2e%2e%2f` 编码、目录前缀伪装（share 与 share-other）、符号链接逃逸都要拦住；
- 存储池里的正常目录照旧可用，不要修成「什么都不让干」。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from videosorter import fsguard
from videosorter.fsguard import PathDenied


def _login(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "admin1234"})
    assert r.status_code == 200, r.text


@pytest.fixture()
def c(env):
    """登录后的客户端（文件接口都要鉴权）。"""
    client = env["client"]
    _login(client)
    return client


def _add_source(client, path: str):
    return client.post("/api/sources", json={"path": path})


def test_source_outside_pool_is_rejected(env, c):
    """系统目录不能添加为视频源。"""
    for bad in ("/etc", "/tmp", "/", "/usr/lib"):
        r = _add_source(c, bad)
        assert r.status_code == 400, bad
        assert "存储池" in r.json()["detail"], (bad, r.json())


def test_source_traversal_is_rejected(env, c):
    """`..` 穿越：原始路径有合法前缀，实际却指向卷外。"""
    inside = env["src"]
    r = _add_source(c, f"{inside}/../../etc")
    assert r.status_code == 400
    assert ".." in r.json()["detail"]


def test_source_encoded_traversal_is_rejected(env, c):
    """`%2e%2e%2f` 编码绕过一律拒绝。"""
    r = _add_source(c, f"{env['src']}/%2e%2e/%2e%2e/etc")
    assert r.status_code == 400
    assert "编码" in r.json()["detail"]


def test_source_relative_path_is_rejected(env, c):
    r = _add_source(c, "videos")
    assert r.status_code == 400
    assert "绝对路径" in r.json()["detail"]


def test_dir_prefix_spoof_is_rejected(env, monkeypatch, tmp_path: Path):
    """授权 /x/share 不能因此放行 /x/share-other（按目录边界判断，不用 startswith）。"""
    share = tmp_path / "share"
    share.mkdir()
    other = tmp_path / "share-other"
    other.mkdir()
    monkeypatch.setenv(fsguard.ENV_ROOTS, str(share))
    with pytest.raises(PathDenied):
        fsguard.check(str(other), must_exist=True)
    # 自己的子目录要放行
    sub = share / "sub"
    sub.mkdir()
    assert fsguard.check(str(sub), must_exist=True) == Path(os.path.realpath(sub))


def test_symlink_escape_is_rejected(env, tmp_path: Path):
    """软链指向卷外（/etc）时要按真实位置判断。"""
    link = tmp_path / "videos" / "link-to-etc"
    try:
        link.symlink_to("/etc", target_is_directory=True)
    except OSError:
        pytest.skip("这个文件系统不支持创建符号链接")
    with pytest.raises(PathDenied):
        fsguard.check(str(link), must_exist=True)


def test_fs_list_rejects_outside_and_hides_symlink(env, c, tmp_path: Path):
    """目录选择器：系统目录不能列；软链逃逸的子目录不列出来。"""
    for bad in ("/etc", "/tmp", "/"):
        r = c.get("/api/fs/list", params={"path": bad})
        assert r.status_code == 400, bad
        assert "存储池" in r.json()["detail"]

    src = env["src"]
    ok_dir = src / "普通子目录"
    ok_dir.mkdir()
    evil = src / "逃逸目录"
    try:
        evil.symlink_to("/etc", target_is_directory=True)
    except OSError:
        pytest.skip("这个文件系统不支持创建符号链接")
    r = c.get("/api/fs/list", params={"path": str(src)})
    assert r.status_code == 200
    names = {d["name"] for d in r.json()["dirs"]}
    assert "普通子目录" in names
    assert "逃逸目录" not in names


def test_fs_list_without_path_returns_pool_roots(env, c):
    """不带 path 时不要默认回家目录，给允许范围内的入口，且不含系统根。"""
    r = c.get("/api/fs/list")
    assert r.status_code == 200
    paths = {d["path"] for d in r.json()["dirs"]}
    assert "/" not in paths
    assert "/etc" not in paths
    # Windows 上路径是反斜杠，拿 "/" 去切会切不开（v1.5.0 的 Windows CI 就是这里红的）
    pool = str(env["data"]).replace("\\", "/").rsplit("/", 1)[0]
    assert all(p.replace("\\", "/").startswith(pool) for p in paths if p)


def test_fs_roots_never_expose_system_dirs(env, c):
    r = c.get("/api/fs/roots")
    assert r.status_code == 200
    paths = {x["path"] for x in r.json()["roots"]}
    assert "/" not in paths and "/etc" not in paths and "/tmp" not in paths
    assert r.json()["home"] == ""


def test_upload_dir_outside_pool_is_rejected(env, c):
    payload = {"dir": "/etc"}
    files = {"file": ("a.mp4", b"\x00" * 64, "video/mp4")}
    r = c.post("/api/upload", data=payload, files=files)
    assert r.status_code == 400
    assert "存储池" in r.json()["detail"] or "不合法" in r.json()["detail"]


def test_tag_dir_outside_pool_is_rejected(env, c):
    r = env["client"].post("/api/tags", json={"name": "坏标签", "dir_path": "/etc/坏标签"})
    assert r.status_code == 400
    assert "存储池" in r.json()["detail"]


def test_settings_upload_dir_outside_pool_is_rejected(env, c):
    r = env["client"].put("/api/settings", json={"upload_dir": "/tmp/上传"})
    assert r.status_code == 400
    assert "存储池" in r.json()["detail"]


def test_source_inside_pool_still_works(env, c, tmp_path: Path):
    """正常路径不能被守卫误伤：存储池里的新目录照样能加、能建。"""
    target = tmp_path / "新视频目录"
    target.mkdir()
    r = c.post("/api/sources", json={"path": str(target)})
    assert r.status_code == 200, r.json()
    assert Path(r.json()["source"]["path"]) == Path(os.path.realpath(target))


def test_check_rejects_nul_and_too_long(env):
    with pytest.raises(PathDenied):
        fsguard.check("/vol1/a\x00b", must_exist=False)
    with pytest.raises(PathDenied):
        fsguard.check("/vol1/" + "a" * 5000, must_exist=False)


def test_fs_list_volume_root_can_go_up(env, c):
    """存储池根目录的「上一级」必须能回到入口列表，而不是被置灰。

    用户反馈：进到存储空间里之后，左上角「上一级」是灰的，回不去。
    原因是 /vol1 的 parent 被算成 /（不在允许范围内）→ 前端 parent 为空 → 按钮禁用。
    """
    root = str(env["src"].parent)  # 测试里 VIDEOSORTER_ALLOWED_ROOTS 就是 tmp_path
    r = c.get("/api/fs/list", params={"path": root})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["path"] == root
    assert body["parent"] == "", "存储池根目录的上一级应当回到入口列表（空字符串）"


def test_fs_list_denied_dir_returns_empty_not_error(env, c, monkeypatch):
    """卷根目录常常是 d---------，读不了时要给空列表 + denied，而不是 403 整页报错。"""
    import videosorter.api.sources_routes as sr

    def boom(self):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(sr.Path, "iterdir", boom, raising=True)
    r = c.get("/api/fs/list", params={"path": str(env["src"])})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dirs"] == []
    assert body.get("denied") is True
