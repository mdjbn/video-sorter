"""完整备份（v2 格式）与恢复的接口测试。

覆盖：导出带视频库/播放进度/整理历史；恢复时「只补空的、不盖已有标签」；同名不同路径
的标签在「本机已在用」时报冲突而不动、在「本机没用过」时采用备份路径；整理历史恢复后
不可撤销；恢复完自动排队一次全局扫描。
"""
from __future__ import annotations

import json
import time

DEFAULT = {"username": "admin", "password": "admin1234", "remember": True}


def login(c):
    r = c.post("/api/auth/login", json=DEFAULT)
    assert r.status_code == 200, r.text


def wait_task(c, task_id, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        t = c.get(f"/api/tasks/{task_id}").json()
        if t["status"] in {"done", "error", "cancelled"}:
            return t
        time.sleep(0.1)
    raise AssertionError("任务超时")


def _scan_videos(env):
    """加源目录 → 扫描 → 返回视频列表（按文件名索引）。"""
    c, src = env["client"], env["src"]
    login(c)
    c.post("/api/sources", json={"path": str(src)})
    wait_task(c, c.post("/api/scan", json={}).json()["task_id"])
    items = c.get("/api/videos?limit=0").json()["items"]
    return {v["filename"]: v for v in items}


def _tag_row(c, name):
    return {t["name"]: t for t in c.get("/api/tags").json()["tags"]}[name]


def _tag_id(c, name):
    return _tag_row(c, name)["id"]


def _export(c, full=True):
    r = c.get("/api/settings/export" + ("?full=1" if full else ""))
    assert r.status_code == 200, r.text
    return json.loads(r.text), r.headers.get("content-disposition", "")


def test_export_full_contains_library(env):
    c = env["client"]
    videos = _scan_videos(env)
    first = videos["海边日落延时摄影.mp4"]
    c.post(f"/api/videos/{first['id']}/tag", json={"tag_id": _tag_id(c, "旅行")})
    c.post(f"/api/videos/{first['id']}/history", json={"position": 12.5, "duration": 30})

    data, disposition = _export(c, full=True)
    assert data["format_version"] == 2
    assert data["kind"] == "full"
    assert "videosorter-backup-" in disposition
    assert len(data["videos"]) == 3
    item = next(v for v in data["videos"] if v["path"] == first["path"])
    assert item["tag"] == "旅行"
    assert item["position"] == 12.5
    assert item["added_at"]
    assert data["counts"]["videos"] == 3
    assert data["history"]["batches"] == []

    # 老格式（默认）依旧只有设置，format_version 保持 1
    plain, disposition2 = _export(c, full=False)
    assert plain["format_version"] == 1
    assert plain["kind"] == "settings"
    assert "videos" not in plain
    assert "videosorter-settings-" in disposition2


def test_restore_fills_empty_tag_and_progress(env):
    c = env["client"]
    videos = _scan_videos(env)
    keep = videos["海边日落延时摄影.mp4"]
    c.post(f"/api/videos/{keep['id']}/tag", json={"tag_id": _tag_id(c, "旅行")})
    c.post(f"/api/videos/{keep['id']}/history", json={"position": 9.0, "duration": 30})
    payload, _ = _export(c, full=True)

    # 模拟「重装后视频库被清空但文件还在」：删掉视频行，再重新扫描（标签与进度都没了）
    from videosorter.state import get_state
    db = get_state().db
    db.execute("DELETE FROM videos")
    db.execute("DELETE FROM play_history")
    wait_task(c, c.post("/api/scan", json={}).json()["task_id"])
    after = {v["filename"]: v for v in c.get("/api/videos?limit=0").json()["items"]}
    assert after["海边日落延时摄影.mp4"]["tag_name"] is None

    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["full"] is True
    restored = body["restored"]
    assert restored["pending"]["pending"] == 3
    # 库里已有同名视频（刚扫回来的）→ 立刻贴上，不用等扫描
    assert restored["applied_now"]["matched"] == 3
    assert restored["applied_now"]["tagged"] == 1
    assert restored["applied_now"]["progress"] == 1
    assert body["scan"]["task_id"]
    wait_task(c, body["scan"]["task_id"])

    again = {v["filename"]: v for v in c.get("/api/videos?limit=0").json()["items"]}
    got = again["海边日落延时摄影.mp4"]
    assert got["tag_name"] == "旅行"
    assert got["position"] == 9.0


def test_restore_does_not_overwrite_existing_tag(env):
    c = env["client"]
    videos = _scan_videos(env)
    first = videos["海边日落延时摄影.mp4"]
    c.post(f"/api/videos/{first['id']}/tag", json={"tag_id": _tag_id(c, "旅行")})
    payload, _ = _export(c, full=True)

    # 用户后来改成了「美食」：恢复不能把它盖回旅行
    c.post(f"/api/videos/{first['id']}/tag", json={"tag_id": _tag_id(c, "美食")})
    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["restored"]["applied_now"]["tagged"] == 0
    got = next(v for v in c.get("/api/videos?limit=0").json()["items"] if v["id"] == first["id"])
    assert got["tag_name"] == "美食"


def test_tag_conflict_when_local_tag_in_use(env):
    c = env["client"]
    videos = _scan_videos(env)
    first = videos["海边日落延时摄影.mp4"]
    c.post(f"/api/videos/{first['id']}/tag", json={"tag_id": _tag_id(c, "旅行")})
    local_dir = _tag_row(c, "旅行")["dir_path"]

    payload = {
        "format": "videosorter-settings",
        "format_version": 1,
        "tags": [{"name": "旅行", "color": "#000000", "dir_path": str(env["src"].parent / "别处" / "旅行")}],
    }
    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"]["tags_updated"] == 0
    assert len(body["tag_conflicts"]) == 1
    assert body["tag_conflicts"][0]["name"] == "旅行"
    assert body["tag_conflicts"][0]["local"] == local_dir
    assert "标签名重复" in body["tag_conflicts"][0]["reason"]
    assert _tag_row(c, "旅行")["dir_path"] == local_dir


def test_tag_adopts_backup_path_when_unused(env):
    c = env["client"]
    login(c)
    target = str(env["src"].parent / "新位置" / "待整理")
    payload = {
        "format": "videosorter-settings",
        "format_version": 1,
        # 「待整理」本机一个视频都没有 → 同名不同路径不算冲突，采用备份里的目录
        "tags": [{"name": "待整理", "color": "#111111", "dir_path": target}],
    }
    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["applied"]["tags_updated"] == 1
    assert body["tag_conflicts"] == []
    assert body["tag_adopted"] and body["tag_adopted"][0]["name"] == "待整理"
    assert _tag_row(c, "待整理")["dir_path"] == target


def test_history_restored_but_not_undoable(env):
    c = env["client"]
    login(c)
    payload = {
        "format": "videosorter-settings",
        "format_version": 2,
        "history": {
            "batches": [{"id": "b-restored-1", "created_at": "2026-01-02T03:04:05+08:00",
                         "undone": 0, "note": "老机器上的一次整理"}],
            "logs": [{"batch_id": "b-restored-1", "video_path": "/old/机器/a.mp4",
                      "from_path": "/old/机器/a.mp4", "to_path": "/old/机器/旅行/a.mp4",
                      "moved_at": "2026-01-02T03:04:05+08:00"}],
        },
    }
    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["restored"]["history"] == {"batches": 1, "logs": 1}

    records = c.get("/api/organize/records").json()["items"]
    assert any(x["id"] == "b-restored-1" for x in records)
    batch = next(x for x in records if x["id"] == "b-restored-1")
    assert "恢复自备份" in batch["note"]

    r2 = c.post("/api/organize/undo/b-restored-1")
    assert r2.status_code in (400, 409), r2.text
    assert "备份恢复" in r2.json()["detail"]


def test_settings_only_import_does_not_scan(env):
    c = env["client"]
    login(c)
    payload = {"format": "videosorter-settings", "format_version": 1, "settings": {"theme": "dark"}}
    r = c.post("/api/settings/import", json=payload)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["full"] is False
    assert body["scan"] is None
    assert body["restored"] == {}


def test_second_import_does_not_duplicate_history_logs(env):
    """同一个备份导两遍：批次和日志都不该翻倍（「移动 N 个」会算错）。"""
    c = env["client"]
    login(c)
    payload = {
        "format": "videosorter-settings",
        "format_version": 2,
        "history": {
            "batches": [{"id": "b-twice", "created_at": "2026-01-02T03:04:05+08:00",
                         "undone": 0, "note": "老机器上的一次整理"}],
            "logs": [{"batch_id": "b-twice", "video_path": "/old/机器/a.mp4",
                      "from_path": "/old/机器/a.mp4", "to_path": "/old/机器/旅行/a.mp4",
                      "moved_at": "2026-01-02T03:04:05+08:00"}],
        },
    }
    first = c.post("/api/settings/import", json=payload).json()["restored"]["history"]
    assert first == {"batches": 1, "logs": 1}
    second = c.post("/api/settings/import", json=payload).json()["restored"]["history"]
    assert second == {"batches": 0, "logs": 0}

    batch = next(x for x in c.get("/api/organize/records").json()["items"] if x["id"] == "b-twice")
    assert batch["files"] == 1
