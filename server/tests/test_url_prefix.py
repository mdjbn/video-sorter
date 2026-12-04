"""网关前缀剥离：走 fnOS 统一网关时 `/app/<包名>/…` 要能被正确剥掉。

飞牛网关给的前缀有两种写法：带点的包名（`/app/com.videosorter.app`）和把点换成
横线的 fnDomain（`/app/com-videosorter-app`）。两个都配进去，哪种宿主都能用。
"""
from __future__ import annotations

import pathlib

import pytest
from fastapi.testclient import TestClient

from videosorter.app import create_app
from videosorter.config import Config

DASHED = "/app/com-videosorter-app"
DOTTED = "/app/com.videosorter.app"


def _web_dir(tmp_path) -> pathlib.Path:
    """造一个最小可用的网页端目录。

    CI 上不会先构建 web/dist，`create_app` 找不到 index.html 就不会挂 SPA 兜底，
    相关断言（HTML 类型、<base> 注入）会全部落空——所以这里自己给一份。
    """
    d = tmp_path / "web"
    d.mkdir(exist_ok=True)
    (d / "index.html").write_text(
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>t</title></head>"
        "<body><div id=app></div><script src=\"./assets/index-AAA.js\"></script></body></html>",
        encoding="utf-8",
    )
    return d


def _client(tmp_path, **kw) -> TestClient:
    kw.setdefault("web_dir", _web_dir(tmp_path))
    return TestClient(create_app(Config(tmp_path / "data"), **kw))


def test_direct_access_without_prefix(tmp_path):
    """不带前缀（直连 IP+端口）行为不变。"""
    with _client(tmp_path) as c:
        assert c.get("/api/health").status_code == 200


def test_single_prefix_is_stripped(tmp_path):
    with _client(tmp_path, url_prefix=DASHED) as c:
        r = c.get(f"{DASHED}/api/health")
        assert r.status_code == 200
        assert r.json()["app"]


def test_multiple_prefixes_both_work(tmp_path):
    """逗号分隔多个前缀：带点与横线两种写法都能命中。"""
    with _client(tmp_path, url_prefix=f"{DASHED},{DOTTED}") as c:
        assert c.get(f"{DASHED}/api/health").status_code == 200
        assert c.get(f"{DOTTED}/api/health").status_code == 200
        # 裸路径仍然可用
        assert c.get("/api/health").status_code == 200


def test_list_form_of_prefixes(tmp_path):
    with _client(tmp_path, url_prefix=[DASHED, DOTTED]) as c:
        assert c.get(f"{DOTTED}/api/health").status_code == 200


def test_prefix_must_match_whole_segment(tmp_path):
    """`/app/com-videosorter-appx` 不能被当成前缀剥掉，否则会把别人的路由吃掉。

    没剥前缀时这个路径落到 SPA 兜底（返回 index.html），不会命中 /api/health 的 JSON。
    """
    with _client(tmp_path, url_prefix=DASHED) as c:
        r = c.get(f"{DASHED}x/api/health")
        assert "text/html" in r.headers.get("content-type", "")
        assert "ok" not in r.text[:200]


def test_forwarded_prefix_header_is_honored(tmp_path):
    """宿主用 X-Forwarded-Prefix 告知前缀时也认（换了前缀写法不用重打包）。"""
    with _client(tmp_path, url_prefix=DASHED) as c:
        r = c.get("/app/some-new-prefix/api/health",
                  headers={"X-Forwarded-Prefix": "/app/some-new-prefix"})
        assert r.status_code == 200


def test_prefixed_index_injects_base_href(tmp_path):
    """走网关时 index.html 要注入 <base href="前缀/">，否则相对资源与前端路由都算错。"""
    with _client(tmp_path, url_prefix=DASHED) as c:
        r = c.get(f"{DASHED}/")
        assert r.status_code == 200
        assert f'<base href="{DASHED}/">' in r.text
        # 不带结尾斜杠的入口（桌面图标的 iframe 地址）同样要能拿到页面
        r2 = c.get(DASHED)
        assert r2.status_code == 200
        assert f'<base href="{DASHED}/">' in r2.text


def test_direct_index_has_no_base_href(tmp_path):
    """直连端口时不注入 <base>，行为与以前完全一致。"""
    with _client(tmp_path) as c:
        r = c.get("/")
        assert r.status_code == 200
        assert '<base href="/app/' not in r.text

def test_index_cache_follows_rebuild(tmp_path):
    """重新构建网页端（index.html 换了资源哈希）后必须立刻返回新内容。

    以前把注入过 <base> 的 HTML 永久缓存在内存里，热更新后浏览器会去要
    已经不存在的 assets，整页空白 + 一堆 404。
    """
    web = _web_dir(tmp_path)
    with TestClient(create_app(Config(tmp_path / "data"), web_dir=web, url_prefix=DASHED)) as c:
        first = c.get(f"{DASHED}/")
        assert "index-AAA.js" in first.text
        (web / "index.html").write_text(
            '<!doctype html><html><head><title>t</title></head>'
            '<body><script src="./assets/index-BBB.js"></script></body></html>',
            encoding="utf-8",
        )
        second = c.get(f"{DASHED}/")
        assert "index-BBB.js" in second.text
        assert "index-AAA.js" not in second.text
        assert f'<base href="{DASHED}/">' in second.text

