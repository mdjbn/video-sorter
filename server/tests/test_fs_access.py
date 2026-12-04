"""恢复备份后的「目录权限」探测：飞牛的文件授权按应用授予，卸载重装会被回收。

导入备份只把路径写回数据库，飞牛那边的 ACL 不在备份里，于是目录「在、但读不了」。
这里测 fsguard.probe_access 的四种结论，以及 /api/fs/access 与导入响应里的 access 清单。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from videosorter.fsguard import probe_access  # noqa: E402


def _login(c):
    r = c.post("/api/auth/login", json={"username": "admin", "password": "admin1234"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_probe_reports_ok_for_writable_dir(tmp_path: Path):
    items = probe_access([{"path": str(tmp_path), "kind": "source", "label": "源文件夹"}])
    assert len(items) == 1
    row = items[0]
    assert row["status"] == "ok"
    assert row["readable"] is True and row["writable"] is True
    assert row["exists"] is True
    assert row["kind"] == "source"


def test_probe_reports_missing_when_parent_writable(tmp_path: Path):
    """标签默认目录是整理时才创建的：不存在但上级可写 → missing（会自动创建），不是错误。"""
    items = probe_access([{"path": str(tmp_path / "还没建的目录"), "kind": "tag"}])
    assert items[0]["status"] == "missing"
    assert items[0]["exists"] is False
    assert "自动创建" in str(items[0]["reason"])


def test_probe_reports_blocked_when_parent_readonly(tmp_path: Path):
    if os.name == "nt":
        pytest.skip("Windows 上 chmod 不影响 os.access")
    parent = tmp_path / "只读上级"
    parent.mkdir()
    parent.chmod(0o555)
    try:
        items = probe_access([{"path": str(parent / "子目录"), "kind": "tag"}])
        assert items[0]["status"] == "blocked"
        assert items[0]["exists"] is False
    finally:
        parent.chmod(0o755)


def test_probe_reports_denied_for_unreadable_dir(tmp_path: Path):
    if os.name == "nt":
        pytest.skip("Windows 上 chmod 不影响 os.access")
    locked = tmp_path / "没授权"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        items = probe_access([{"path": str(locked), "kind": "source"}])
        assert items[0]["status"] == "denied"
        assert items[0]["readable"] is False
        assert "没有读取权限" in str(items[0]["reason"])
    finally:
        locked.chmod(0o755)


def test_probe_rejects_path_outside_pool(tmp_path: Path):
    if os.name == "nt":
        pytest.skip("Windows 没有 /etc")
    items = probe_access([{"path": "/etc", "kind": "source"}])
    assert items[0]["status"] == "invalid"
    assert items[0]["reason"]


def test_fs_access_endpoint(env):
    c = env["client"]
    h = _login(c)
    r = c.post("/api/fs/access", json={"paths": [
        {"path": str(env["src"]), "kind": "source", "label": "源文件夹"},
        str(env["src"]),
    ]}, headers=h)
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 2
    assert items[0]["status"] == "ok"
    assert items[1]["status"] == "ok"


def test_import_returns_access_list(env, tmp_path: Path):
    """导入备份要顺带给出逐目录权限结论：新增的源目录还没创建 → missing（可自动创建）。"""
    c = env["client"]
    h = _login(c)
    new_dir = tmp_path / "新导入的源"
    r = c.post("/api/settings/import", json={
        "format": "videosorter-settings",
        "format_version": 1,
        "settings": {},
        "sources": [{"path": str(new_dir), "enabled": True}],
        "tags": [{"name": "导入测试", "color": "#123456", "dir_path": str(new_dir / "导入测试")}],
    }, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"]["sources_added"] == 1
    access = body["access"]
    kinds = {item["kind"] for item in access}
    assert "source" in kinds and "tag" in kinds
    # 上传目录/整理根目录只有配置过才会有；夹具默认留空（整理目录落在数据目录下）
    assert {"upload_dir", "root_dir"} & set(body["settings"] or {}) or "setting" not in kinds
    by_path = {item["path"]: item for item in access}
    assert by_path[str(new_dir)]["status"] == "missing"
    assert by_path[str(new_dir / "导入测试")]["status"] == "missing"
    # 夹具的标签目录（<data>/organized/<标签名>）此时也不存在，同样判 missing
    assert any(item["status"] == "missing" for item in access)
