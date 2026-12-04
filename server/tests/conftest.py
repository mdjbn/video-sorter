"""测试夹具：临时数据目录 + 临时源目录 + 真实小视频（用 ffmpeg 生成）。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from videosorter.app import create_app  # noqa: E402
from videosorter.config import Config  # noqa: E402


def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def make_video(path: Path, kind: str = "mp4") -> Path:
    """kind: mp4(h264/aac 可直放) / mkv(h264/aac 需转 HLS copy) / avi(mpeg4 需转码)"""
    exe = _ffmpeg()
    if not exe:
        path.write_bytes(b"\x00" * 1024)
        return path
    args = [exe, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440", "-t", "2"]
    if kind == "avi":
        args += ["-c:v", "mpeg4", "-c:a", "mp3"]
    else:
        args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]
    args.append(str(path))
    subprocess.run(args, check=True, capture_output=True)
    return path


@pytest.fixture(autouse=True)
def _allow_tmp_roots(tmp_path: Path, monkeypatch):
    """把「允许访问的存储池」限定在本次测试的临时目录。

    文件接口的路径守卫（videosorter.fsguard）默认只放行存储池（/vol1 之类），
    测试里的源目录都在 tmp_path 下，所以显式声明允许范围。同时这也顺带保证了
    「不许访问 /etc、/tmp 其它位置」的行为在测试里同样是默认值。
    """
    monkeypatch.setenv("VIDEOSORTER_ALLOWED_ROOTS", str(tmp_path))
    # 飞牛注入的这几个变量在开发机上也有值（当前进程就是被 fnOS 拉起来的），
    # 不清掉的话测试里「允许范围」会混进宿主应用的目录，断言就不干净了。
    for key in ("TRIM_APPDEST", "TRIM_PKGVAR", "TRIM_DATA_SHARE_PATHS"):
        monkeypatch.delenv(key, raising=False)
    yield


# 生产环境（1.4.10 起）新装不预置任何标签，但绝大多数用例需要一个「已经配好标签」的世界，
# 所以测试夹具统一先造这 5 个标签。想验证「新装一个标签都没有」的用例自己建库（见
# tests/test_fresh_install.py）。
FIXTURE_TAGS = [
    ("旅行", "#f4a259"),
    ("美食", "#ef5b7b"),
    ("运动", "#4cc9f0"),
    ("学习", "#9b8cff"),
    ("待整理", "#8d98a8"),
]


def seed_fixture_tags(cfg: Config) -> None:
    from videosorter.db import Database, now_iso

    db = Database(cfg)
    base = cfg.data_dir / "organized"
    for i, (name, color) in enumerate(FIXTURE_TAGS):
        db.execute(
            "INSERT INTO tags (name, color, dir_path, sort_order, created_at) VALUES (?,?,?,?,?)",
            (name, color, str(base / name), i, now_iso()),
        )


@pytest.fixture()
def env(tmp_path: Path):
    data = tmp_path / "data"
    src = tmp_path / "videos"
    src.mkdir()
    make_video(src / "海边日落延时摄影.mp4", "mp4")
    make_video(src / "周末骑行.mkv", "mkv")
    make_video(src / "美食制作.avi", "avi")
    cfg = Config(data)
    seed_fixture_tags(cfg)
    app = create_app(cfg)
    from fastapi.testclient import TestClient
    with TestClient(app) as client:
        yield {"client": client, "cfg": cfg, "src": src, "data": data, "app": app}
