"""新装开箱状态：一个预置标签都没有（1.4.10 起）。"""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from videosorter.app import create_app
from videosorter.config import Config
from videosorter.db import Database


def _login(c: TestClient) -> dict[str, str]:
    r = c.post("/api/auth/login", json={"username": "admin", "password": "admin1234", "remember": False})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_new_install_has_no_tags(tmp_path: Path):
    cfg = Config(tmp_path / "data")
    # 建库这一步就会跑迁移：以前这里会顺手播种 5 个标签，现在必须一个都不建
    Database(cfg)
    with TestClient(create_app(cfg)) as c:
        h = _login(c)
        tags = c.get("/api/tags", headers=h).json()["tags"]
        assert tags == [], f"新装不该有预置标签，实际：{[t['name'] for t in tags]}"


def test_new_install_creates_no_tag_dirs(tmp_path: Path):
    cfg = Config(tmp_path / "data")
    Database(cfg)
    organized = cfg.data_dir / "organized"
    assert not organized.exists() or not any(organized.iterdir())
