"""FastAPI 应用装配：API 路由 + 网页端静态托管（同一端口、无 CORS）。"""
from __future__ import annotations

import logging
import platform
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import APP_NAME, __version__
from .api import (
    auth_routes, cache_routes, organize_routes, scan_routes, settings_routes,
    sources_routes, stream_routes, tags_routes, upload_routes, videos_routes, app_routes)
from .config import Config
from .discovery import DISCOVERY_PORT, DiscoveryService
from .state import get_state, init

log = logging.getLogger("videosorter")

API_ROUTERS = [auth_routes, settings_routes, tags_routes, sources_routes, scan_routes,
               videos_routes, stream_routes, organize_routes, upload_routes, cache_routes,
               app_routes]

PLACEHOLDER = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>VideoSorter</title>
<style>body{{background:#0b0e13;color:#e8edf3;font-family:system-ui,sans-serif;
display:grid;place-items:center;height:100vh;margin:0}}div{{max-width:560px;padding:28px;
background:#12161d;border:1px solid #232932;border-radius:14px}}code{{color:#35d18a}}</style>
<div><h2>视频整理服务已启动</h2>
<p>网页端还没构建。先执行：</p>
<p><code>cd web &amp;&amp; npm install &amp;&amp; npm run build</code></p>
<p>然后刷新本页。API 文档在 <a style="color:#35d18a" href="/docs">/docs</a>。</p></div></html>"""


def default_web_dir() -> Path | None:
    """按优先级找一个可用的网页端构建产物目录。"""
    here = Path(__file__).resolve()
    candidates = [
        # PyInstaller onedir：可执行文件旁边 / _internal 里
        Path(sys.executable).parent / "webdist",
        Path(getattr(sys, "_MEIPASS", here.parent)) / "webdist",
        here.parent.parent / "webdist",
        # 开发时：server/web/dist、仓库根/web/dist
        here.parent.parent / "web" / "dist",
        here.parent.parent.parent / "web" / "dist",
        here.parent / "webdist",
    ]
    for c in candidates:
        if (c / "index.html").exists():
            return c
    return None


def create_app(cfg: Config | None = None, web_dir: Path | str | None = None,
               url_prefix: str | list[str] = "") -> FastAPI:
    """建应用。

    url_prefix：走 fnOS 统一网关时，宿主会把 `/app/<包名>/…` 原样转发过来（不去前缀），
    这里在 ASGI 层把它剥掉，后面所有路由、静态资源、SPA 兜底都不需要知道前缀的存在。
    可以传多个（逗号分隔或列表）：飞牛网关给的前缀有「带点包名」和「点换横线的 fnDomain」
    两种写法，两个都配上就不会因为宿主版本不同而 404。
    直连端口访问时该参数为空，行为与以前完全一致。
    """
    cfg = cfg or Config()
    wd = Path(web_dir) if web_dir else default_web_dir()
    st = init(cfg, wd)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # 上传目录也当作一个内置源目录：启动时登记/同步，扫描才覆盖它
        from .api.sources_routes import ensure_upload_source
        try:
            ensure_upload_source(st)
        except Exception as e:  # noqa: BLE001 - 目录不可写不应阻止服务启动
            print(f"[warn] 上传目录登记失败：{e}")
        # 合并历史遗留的同浏览器登录记录（老版本每次登录都发新令牌且不清理），
        # 再清掉 30 天没动过的令牌；失败不该影响启动
        try:
            merged = st.auth.dedupe_browsers()
            if merged:
                print(f"[info] 合并了 {merged} 条同浏览器的旧登录记录")
            st.auth.prune_tokens(30)
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 清理登录记录失败：{e}")
        # 封面规则从「视频 15% 处截帧」改成「第一帧」：清掉旧封面，由 /thumb 首次访问时按新规则重建
        try:
            if st.db.get_setting("thumb_spec") != "first_frame":
                import shutil
                shutil.rmtree(st.cfg.thumb_dir, ignore_errors=True)
                st.cfg.thumb_dir.mkdir(parents=True, exist_ok=True)
                st.db.execute("UPDATE videos SET thumb=''")
                st.db.set_setting("thumb_spec", "first_frame")
        except Exception as e:  # noqa: BLE001
            print(f"[warn] 封面规则迁移失败：{e}")
        # 局域网发现：手机 App 广播 VS_DISCOVER，这里回包告诉它端口/名称
        if cfg.get("discovery", True) and st.discovery is None:
            st.discovery = DiscoveryService(
                int(cfg.get("discovery_port", DISCOVERY_PORT)),
                int(cfg.get("port") or 8080),
            )
        if st.discovery is not None:
            st.discovery.start()
        # 转码缓存自动清理：启动后延迟跑第一次（避开启动时的封面迁移/目录登记抢 IO），
        # 之后每小时一轮；HlsSweeper.stop() 用 Event 唤醒，退出时立刻返回、不会卡住进程
        try:
            from .cache import SWEEP_INTERVAL, SWEEP_START_DELAY, HlsSweeper
            st.sweeper = HlsSweeper(cfg, st.hls,
                                    start_delay=SWEEP_START_DELAY,
                                    interval=SWEEP_INTERVAL)
            st.sweeper.start()
        except Exception as e:  # noqa: BLE001 - 清理线程起不来不该影响服务
            print(f"[warn] 转码缓存自动清理启动失败：{e}")
        try:
            yield
        finally:
            # 先把转码的 ffmpeg 收干净：不做的话应用停用后它们会被 init 收养继续占满 CPU
            try:
                st.hls.stop_all()
            except Exception as e:  # noqa: BLE001 - 退出路径上不能因为清理失败而卡住
                print(f"[warn] 停止转码任务失败：{e}")
            sweeper = getattr(st, "sweeper", None)
            if sweeper is not None:
                try:
                    sweeper.stop()
                except Exception as e:  # noqa: BLE001
                    print(f"[warn] 停止缓存清理线程失败：{e}")
                st.sweeper = None
            if st.discovery is not None:
                st.discovery.stop()

    app = FastAPI(title=APP_NAME, version=__version__,
                  description="本地视频分类整理服务（扫描 / 打标签 / 按标签移动）",
                  lifespan=lifespan)
    app.state.cfg = cfg
    app.state.web_dir = wd
    app.state.url_prefix = url_prefix

    if isinstance(url_prefix, str):
        _raw_prefixes = url_prefix.split(",")
    else:
        _raw_prefixes = list(url_prefix or [])
    # 长的排前面：/app/com-videosorter-app 先于 /app/com 匹配，避免剥半截
    _prefixes = sorted({p.strip().rstrip("/") for p in _raw_prefixes if p and p.strip()},
                       key=len, reverse=True)
    if _prefixes:
        # fnOS 网关把 /app/<包名>/xxx 原样转进来，这里统一剥掉前缀；
        # 只认「恰好等于前缀」或「前缀 + /」，避免 /app/xxxfoo 被误剥。
        # 同时认 X-Forwarded-Prefix：不同版本的飞牛网关给的前缀写法不一样
        # （带点的包名 / 把点换成横线的 fnDomain），两个都配进 _prefixes 即可。
        @app.middleware("http")
        async def _strip_url_prefix(request, call_next):
            path = request.scope.get("path", "")
            cands = list(_prefixes)
            fwd = (request.headers.get("x-forwarded-prefix") or "").strip().rstrip("/")
            if fwd:
                cands.insert(0, fwd)
            for p in cands:
                if p and (path == p or path.startswith(p + "/")):
                    new_path = path[len(p):] or "/"
                    request.scope["path"] = new_path
                    # 记下命中的前缀：SPA 兜底要按它注入 <base href>，否则相对资源会算错
                    request.scope["vs_prefix"] = p
                    raw = request.scope.get("raw_path")
                    if isinstance(raw, (bytes, bytearray)):
                        request.scope["raw_path"] = new_path.encode("utf-8")
                    break
            return await call_next(request)

    for mod in API_ROUTERS:
        app.include_router(mod.router)
    app.include_router(stream_routes.status_router)

    @app.get("/api/health")
    def health() -> dict:
        st = get_state()
        return {
            "ok": True, "app": APP_NAME, "version": __version__,
            "media_ready": st.tools.available,
            "ffmpeg": st.tools.ffmpeg or "", "ffprobe": st.tools.ffprobe or "",
            "platform": platform.platform(), "python": sys.version.split()[0],
            "web": bool(wd), "data_dir": str(cfg.data_dir),
            "discovery": bool(st.discovery is not None and st.discovery.running),
        }

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return JSONResponse({"detail": exc.detail, "status": exc.status_code},
                            status_code=exc.status_code)

    if wd and (wd / "index.html").exists():
        # 走 fnOS 网关时页面挂在 /app/<前缀>/ 下，而构建产物用的是相对路径（vite base './'）。
        # 注入 <base href="前缀/"> 后，相对资源与 vue-router 的 history 基准都会跟着前缀走，
        # 宿主给的地址带不带结尾斜杠都能正常加载 —— 飞牛自家应用也是这么做的。
        #
        # 缓存按 index.html 的 mtime_ns 失效：热更新/重新构建网页端后资源哈希会变，
        # 缓存住旧内容会让浏览器去要已经不存在的 assets（表现为整页空白 + 一堆 404）。
        _index_path = wd / "index.html"
        _index_cache: dict[str, tuple[int, str]] = {}

        def _index_for(prefix: str) -> str:
            try:
                stamp = _index_path.stat().st_mtime_ns
                html = _index_path.read_text(encoding="utf-8")
            except OSError:
                return ""
            cached = _index_cache.get(prefix)
            if cached is not None and cached[0] == stamp:
                return cached[1]
            if prefix:
                tag = f'<base href="{prefix}/">'
                out = (html.replace("<head>", "<head>" + tag, 1)
                       if "<head>" in html else tag + html)
            else:
                out = html
            _index_cache[prefix] = (stamp, out)
            return out

        assets = wd / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(full_path: str, request: Request):
            if full_path.startswith("api/"):
                raise HTTPException(404, "接口不存在")
            # HTML 一律不缓存：重装/升级后浏览器必须拿到新的 index.html 与新的资源哈希，
            # 否则用户会看到旧界面（"主题切换没生效"就是这种缓存造成的错觉）。
            no_cache = {"Cache-Control": "no-store, must-revalidate"}
            target = (wd / full_path).resolve()
            if full_path and target.is_file() and str(target).startswith(str(wd.resolve())):
                headers = no_cache if target.suffix.lower() in {".html", ".m3u8"} else None
                return FileResponse(target, headers=headers)
            prefix = str(request.scope.get("vs_prefix", "") or "")
            return HTMLResponse(_index_for(prefix), headers=no_cache)
    else:
        @app.get("/", include_in_schema=False)
        def placeholder():
            return HTMLResponse(PLACEHOLDER.format())

    return app
