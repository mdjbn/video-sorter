"""完整备份：把视频库的「记忆」也一起带走。

为什么要单独一个模块：
  「设置 + 源文件夹 + 标签」只是骨架，恢复后扫一遍就能把视频清单重建出来。但视频库
  真正的知识——**每个视频打了什么标签、看到第几分钟、什么时候加进来的**，以及**整理
  历史**，都只存在 SQLite 里，重装或换机器就全没了。这个模块负责把它们导出成 JSON，
  并在恢复时保证两点：

  1. 不制造幽灵条目：恢复时不直接往 `videos` 插行（备份里的路径在目标机器上可能还
     不存在，甚至永远不存在——那是另一台机器的老库）。而是先写 `restore_pending`，
     等扫描真的把文件扫回来，再按 path 把标签/进度/加入时间贴上去。
  2. 不覆盖用户后来的选择：已经打过标签的视频保持原样，只补空的（`tag_id IS NULL`）；
     播放进度同理，本地已有记录就不动。

  调用顺序（见 `api/settings_routes.import_settings`）：
      merge_videos() → apply_pending()（先把库里已有的视频贴好，用户立刻能看到）
      → start_restore_scan()（扫一遍，扫完再 apply_pending，把新扫到的补上）
"""

from __future__ import annotations

from typing import Any

from .db import Database, now_iso
from .paths import is_under, norm_path

__all__ = [
    "FULL_VERSION",
    "RESTORED_NOTE",
    "export_videos",
    "export_history",
    "merge_videos",
    "merge_history",
    "apply_pending",
    "start_restore_scan",
]

# 完整备份的格式版本；1 是「只有设置」的旧格式（v1.3.5 起）
FULL_VERSION = 2

# 写进恢复回来的整理批次 note 里，撤销接口据此拒绝——那些路径来自另一台机器，
# 真去搬文件只会把本机的文件搬乱
RESTORED_NOTE = "（恢复自备份，无法撤销）"

# 导出的视频字段；thumb 不导出（文件名指向数据目录里的文件，换机器没意义）
VIDEO_FIELDS = (
    "path", "filename", "ext", "size", "duration", "width", "height",
    "vcodec", "acodec", "bitrate", "status", "direct_play", "added_at", "organized_at",
)


def export_videos(db: Database) -> list[dict[str, Any]]:
    """导出视频库：每一行的元数据 + 所属标签名 + 播放进度。"""
    rows = db.query(
        "SELECT v.path, v.filename, v.ext, v.size, v.duration, v.width, v.height, v.vcodec, "
        "       v.acodec, v.bitrate, v.status, v.direct_play, v.added_at, v.organized_at, "
        "       t.name AS tag_name, h.position AS play_position, h.duration AS play_duration, "
        "       h.watched_at AS watched_at "
        "FROM videos v "
        "LEFT JOIN tags t ON t.id = v.tag_id "
        "LEFT JOIN play_history h ON h.video_id = v.id "
        "ORDER BY v.added_at, v.id"
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        item = {k: r[k] for k in VIDEO_FIELDS}
        item["tag"] = r["tag_name"] or ""
        item["position"] = float(r["play_position"] or 0.0)
        item["play_duration"] = float(r["play_duration"] or 0.0)
        item["watched_at"] = r["watched_at"] or ""
        out.append(item)
    return out


def export_history(db: Database) -> dict[str, Any]:
    """导出整理历史：批次 + 每个文件的搬运记录（带视频当时的路径便于恢复时对号）。"""
    batches = [
        {"id": r["id"], "created_at": r["created_at"], "undone": int(r["undone"] or 0),
         "note": r["note"] or ""}
        for r in db.query("SELECT id, created_at, undone, note FROM organize_batches ORDER BY created_at")
    ]
    logs = [
        {"batch_id": r["batch_id"], "video_path": r["video_path"] or "",
         "from_path": r["from_path"], "to_path": r["to_path"], "moved_at": r["moved_at"]}
        for r in db.query(
            "SELECT l.batch_id, l.from_path, l.to_path, l.moved_at, v.path AS video_path "
            "FROM organize_logs l LEFT JOIN videos v ON v.id = l.video_id ORDER BY l.id")
    ]
    return {"batches": batches, "logs": logs}


def _f(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def merge_videos(st: Any, items: list[Any] | None, skip_tags: set[str] | None = None) -> dict[str, int]:
    """把备份里的视频「记忆」排进 restore_pending（同路径重复导出以最后一次为准）。

    `skip_tags`：导入时判定为「同名不同路径、本机标签已在用」的那些标签名，它们的归属
    不贴（贴上去等于把视频算到一个指向别处的标签上），只保留播放进度这类无害信息。
    """
    db: Database = st.db
    skipped_tags = {x.strip() for x in (skip_tags or set()) if x and x.strip()}
    stored = 0
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        path = str(raw.get("path") or "").strip()
        if not path:
            continue
        tag_name = str(raw.get("tag") or "").strip()
        if tag_name in skipped_tags:
            tag_name = ""
        db.execute(
            "INSERT INTO restore_pending (path, tag_name, position, duration, watched_at, added_at, "
            "                             filename, created_at) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET tag_name=excluded.tag_name, position=excluded.position, "
            "  duration=excluded.duration, watched_at=excluded.watched_at, added_at=excluded.added_at, "
            "  filename=excluded.filename, created_at=excluded.created_at",
            (path, tag_name, _f(raw.get("position")),
             _f(raw.get("play_duration") or raw.get("duration")), str(raw.get("watched_at") or ""),
             str(raw.get("added_at") or ""), str(raw.get("filename") or ""), now_iso()),
        )
        stored += 1
    return {"pending": stored}


def merge_history(st: Any, payload: dict[str, Any] | None) -> dict[str, int]:
    """恢复整理历史：批次已存在（同 id）就跳过，日志只挂在恢复进来的批次上。"""
    db: Database = st.db
    data = payload or {}
    added_batches = 0
    for b in data.get("batches") or []:
        if not isinstance(b, dict):
            continue
        bid = str(b.get("id") or "").strip()
        if not bid or db.query_one("SELECT id FROM organize_batches WHERE id=?", (bid,)):
            continue
        note = str(b.get("note") or "")
        db.execute(
            "INSERT INTO organize_batches (id, created_at, undone, note) VALUES (?,?,?,?)",
            (bid, str(b.get("created_at") or now_iso()), 1 if b.get("undone") else 0,
             note + RESTORED_NOTE),
        )
        added_batches += 1

    added_logs = 0
    for lg in data.get("logs") or []:
        if not isinstance(lg, dict):
            continue
        bid = str(lg.get("batch_id") or "").strip()
        if not bid or not db.query_one("SELECT id FROM organize_batches WHERE id=?", (bid,)):
            continue
        video_id = 0
        hint = str(lg.get("video_path") or "").strip()
        if hint:
            row = db.query_one("SELECT id FROM videos WHERE path=?", (hint,))
            if row:
                video_id = int(row["id"])
        src = str(lg.get("from_path") or "")
        dst = str(lg.get("to_path") or "")
        # 同一个备份导第二遍不该再插一遍日志（否则「移动 N 个」会翻倍）
        if db.query_one(
                "SELECT id FROM organize_logs WHERE batch_id=? AND from_path=? AND to_path=?", (bid, src, dst)):
            continue
        db.execute(
            "INSERT INTO organize_logs (batch_id, video_id, tag_id, from_path, to_path, moved_at) "
            "VALUES (?,?,?,?,?,?)",
            (bid, video_id, None, src, dst, str(lg.get("moved_at") or now_iso())),
        )
        added_logs += 1
    return {"batches": added_batches, "logs": added_logs}


def apply_pending(db: Database) -> dict[str, int]:
    """把 restore_pending 里能对上的贴到 videos / play_history 上，贴完就删。

    对不上的（文件还没扫到）留在表里，下次扫描完再试；用户能看到还剩几条。
    """
    counts = {"matched": 0, "tagged": 0, "progress": 0, "added_at": 0, "unmatched": 0}
    for row in db.query("SELECT * FROM restore_pending ORDER BY created_at, path"):
        video = db.query_one("SELECT id, path, tag_id, added_at FROM videos WHERE path=?", (row["path"],))
        if not video:
            counts["unmatched"] += 1
            continue
        vid = int(video["id"])

        tag_name = str(row["tag_name"] or "").strip()
        if tag_name and video["tag_id"] is None:
            tag = db.query_one("SELECT id, dir_path FROM tags WHERE name=?", (tag_name,))
            if tag:
                # 已经在标签目标文件夹里的算 organized，还在源目录里的算 tagged
                inside = bool(str(tag["dir_path"] or "").strip()) and is_under(str(video["path"]), str(tag["dir_path"]))
                db.execute("UPDATE videos SET tag_id=?, status=? WHERE id=?",
                           (int(tag["id"]), "organized" if inside else "tagged", vid))
                counts["tagged"] += 1

        # 加入时间：留更早的那个，视频库「按加入时间」排序才和备份前一致
        added = str(row["added_at"] or "")
        if added and (not video["added_at"] or added < str(video["added_at"])):
            db.execute("UPDATE videos SET added_at=? WHERE id=?", (added, vid))
            counts["added_at"] += 1

        position = _f(row["position"])
        if position > 0 and not db.query_one("SELECT video_id FROM play_history WHERE video_id=?", (vid,)):
            db.execute(
                "INSERT INTO play_history (video_id, position, duration, watched_at, filename, deleted) "
                "VALUES (?,?,?,?,?,0)",
                (vid, position, _f(row["duration"]), str(row["watched_at"] or now_iso()),
                 str(row["filename"] or norm_path(video["path"]).rsplit("/", 1)[-1])),
            )
            counts["progress"] += 1

        db.execute("DELETE FROM restore_pending WHERE path=?", (row["path"],))
        counts["matched"] += 1
    return counts


def start_restore_scan(st: Any) -> dict[str, Any] | None:
    """恢复完立刻排一次全局扫描；扫完再 apply_pending，把扫回来的视频补上标签与进度。"""
    if st.scan_queue is None or not getattr(st.tools, "available", False):
        return None
    from . import organizer
    from .scanner import scan_sources

    def _run(task_id: str) -> Any:
        res = scan_sources(st.db, st.cfg, st.tools, st.tasks, task_id, None, False, None)
        applied = apply_pending(st.db)
        try:
            st.tasks.update(task_id, restored=applied)
        except Exception:  # noqa: BLE001 —— 任务已结束时补写字段失败不该影响扫描结果
            pass
        return res

    try:
        unwritable = organizer.check_roots_writable(st.db, st.cfg)
    except Exception:  # noqa: BLE001
        unwritable = []
    info = st.scan_queue.submit(label="恢复备份后扫描", fn=_run, unwritable=unwritable)
    return {"task_id": info["task_id"], "queued": bool(info.get("queued")),
            "position": info.get("position"), "merged": bool(info.get("merged"))}
