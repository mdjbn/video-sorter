"""备份 / 导入设置的接口测试。"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT = {"username": "admin", "password": "admin1234", "remember": True}


def norm(p: str) -> str:
    """路径比较统一成正斜杠：Windows 上导入回来的 root_dir 是反斜杠。"""
    return str(p).replace("\\", "/").rstrip("/")


def login(c):
    r = c.post("/api/auth/login", json=DEFAULT)
    assert r.status_code == 200, r.text


def test_export_settings_payload(env):
    c = env["client"]
    login(c)
    root = str(env["src"].parent / "videos")
    c.put("/api/settings", json={"root_dir": root, "thumb_position": 1.5})
    r = c.get("/api/settings/export")
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"]
    assert r.headers["content-type"].startswith("application/json")
    data = json.loads(r.text)
    assert data["app"] == "videosorter"
    assert data["format"] == "videosorter-settings"
    assert data["format_version"] == 1
    assert data["settings"]["root_dir"] == root
    assert data["settings"]["thumb_position"] == 1.5
    # 端口/监听地址只放在 server 段做参考
    assert "port" in data["server"] and "port" not in data["settings"]
    # 上传目录是内置源，不该出现在 sources 里
    assert all(s["kind"] != "upload" for s in data["sources"])
    names = [t["name"] for t in data["tags"]]
    assert "旅行" in names and "美食" in names


def test_import_merges_without_deleting(env):
    c = env["client"]
    login(c)
    base = str(env["src"].parent)
    payload = {
        "format": "videosorter-settings",
        "format_version": 1,
        "settings": {
            "root_dir": f"{base}/videos/整理",
            "thumb_position": 3,
            "transcode": False,
            "theme": "dark",
        },
        "sources": [
            {"path": f"{base}/videos/新加的目录", "enabled": 1},
            {"path": f"{base}/videos/新加的目录", "enabled": 1},  # 重复的应当只加一次
            {"path": "/etc/系统目录", "enabled": 1},  # 存储池外，必须被拒
        ],
        "tags": [
            {"name": "旅行", "color": "#123456", "dir_path": f"{base}/videos/旅行"},
            {"name": "宠物", "color": "#abcdef", "dir_path": f"{base}/videos/宠物", "sort_order": 9},
        ],
    }
    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    applied = r.json()["applied"]
    assert applied["sources_added"] == 1
    assert applied["tags_added"] == 1
    assert applied["tags_updated"] == 1
    assert set(applied["settings"]) >= {"root_dir", "thumb_position", "transcode", "theme"}
    # 存储池外的路径被拒并说明原因（导入不能当绕过文件接口限制的后门）
    rejected = r.json()["rejected"]
    assert any(x["kind"] == "source" and x["path"] == "/etc/系统目录" for x in rejected)
    assert all("存储池" in x["reason"] for x in rejected)

    settings = c.get("/api/settings").json()["settings"]
    assert norm(settings["root_dir"]) == norm(f"{base}/videos/整理")
    assert settings["transcode"] is False
    assert settings["theme"] == "dark"

    tags = {t["name"]: t for t in c.get("/api/tags").json()["tags"]}
    assert tags["旅行"]["color"] == "#123456"
    assert norm(tags["旅行"]["dir_path"]) == norm(f"{base}/videos/旅行")
    assert norm(tags["宠物"]["dir_path"]) == norm(f"{base}/videos/宠物")

    paths = [s["path"] for s in c.get("/api/sources").json()["sources"]]
    assert norm(f"{base}/videos/新加的目录") in {norm(p) for p in paths}
    assert "/etc/系统目录" not in paths
    # 再导一次：两条同路径的源目录都算「已存在」跳过、两个标签都只更新不新增
    r2 = c.post("/api/settings/import", json=payload)
    assert r2.status_code == 200
    again = r2.json()["applied"]
    assert again["sources_added"] == 0 and again["sources_skipped"] == 2
    assert again["tags_added"] == 0 and again["tags_updated"] == 2


def test_import_rejects_foreign_file(env):
    c = env["client"]
    login(c)
    r = c.post("/api/settings/import", json={"format": "something-else"})
    assert r.status_code == 400
    assert "视频整理" in r.json()["detail"]


def test_import_rejects_newer_format(env):
    c = env["client"]
    login(c)
    r = c.post("/api/settings/import", json={"format": "videosorter-settings", "format_version": 999})
    assert r.status_code == 400
    assert "升级" in r.json()["detail"]


def test_import_ignores_bad_values(env):
    c = env["client"]
    login(c)
    r = c.post(
        "/api/settings/import",
        json={
            "format": "videosorter-settings",
            "format_version": 1,
            "settings": {"theme": "紫色", "discovery_port": 999999, "port": 9999, "unknown_key": 1},
        },
    )
    assert r.status_code == 200, r.text
    applied = r.json()["applied"]
    assert applied["settings"] == []  # 主题非法、端口越界、port 不在白名单、未知键都丢弃
    settings = c.get("/api/settings").json()["settings"]
    assert settings["port"] == 8080


def test_export_requires_auth(env):
    assert env["client"].get("/api/settings/export").status_code == 401


def test_fs_roots_lists_dirs(env):
    """目录选择器的入口只在允许范围内：存储池 / 应用数据 / 已添加的目录。

    以前这里无条件把「根目录 /」和用户主目录摆出来（上架审核因此不通过），
    现在只列存储池内的目录；主目录不在允许范围时 `home` 返回空串。
    """
    c = env["client"]
    login(c)
    r = c.get("/api/fs/roots")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["roots"], "至少应当有应用数据目录"
    allowed = str(env["src"].parent)  # 测试里 VIDEOSORTER_ALLOWED_ROOTS 就是 tmp_path
    for x in body["roots"]:
        assert x["path"].startswith(allowed), x
    home = str(Path.home())
    if body["home"]:
        assert body["home"] == home
        assert any(x["path"] == home for x in body["roots"])
