# 视频整理 · VideoSorter

[![backend](https://github.com/mdjbn/video-sorter/actions/workflows/backend.yml/badge.svg)](https://github.com/mdjbn/video-sorter/actions/workflows/backend.yml)
[![E2E](https://github.com/mdjbn/video-sorter/actions/workflows/e2e.yml/badge.svg)](https://github.com/mdjbn/video-sorter/actions/workflows/e2e.yml)
[![android](https://github.com/mdjbn/video-sorter/actions/workflows/android.yml/badge.svg)](https://github.com/mdjbn/video-sorter/actions/workflows/android.yml)
[![docker](https://github.com/mdjbn/video-sorter/actions/workflows/docker.yml/badge.svg)](https://github.com/mdjbn/video-sorter/actions/workflows/docker.yml)
[![release](https://img.shields.io/github/v/release/mdjbn/video-sorter)](https://github.com/mdjbn/video-sorter/releases)
[![license](https://img.shields.io/github/license/mdjbn/video-sorter)](LICENSE)

自托管的「扫描 → 观看打标签 → 按标签自动归档」视频整理工具。
一套 Python 后端同时给网页端、手机端、Windows 桌面端用；数据全部在本地，不依赖任何云服务。

```
源文件夹里的视频  →  播放页边看边打标签  →  点「整理」 →  文件移动到「标签文件夹」
```

<a href="docs/screenshots/player-dark.png"><img src="docs/screenshots/player-dark.png" alt="网页播放页：左边看视频，右边播放列表 / 整理两个页签，底部打标签" width="900"></a>

> 手机端是原生 Kotlin + Compose App（上下滑切视频，交互照抖音那种感觉）；
> 交互与视觉稿在 [`design/mobile/app.html`](design/mobile/app.html)（可直接用浏览器打开看）。

## 下载 / 安装

[Releases](https://github.com/mdjbn/video-sorter/releases)

> **fnOS 包从 1.4.1 及更早版本升级到 1.4.5+**：应用包名从 `videosorter` 改成了 `com.videosorter.app`，**不能覆盖升级**。
> 请先在应用中心卸载旧版（卸载时选「保留数据」），再装新的 `.fpk`，向导里端口填原来那个，数据目录不受影响。

> 安卓包从 **1.3.4** 起改用固定证书签名，以后升级可直接覆盖安装。**已经装了 1.3.4 之前旧包的手机，需要卸载一次再装**（旧包是每次构建随机签名，装不上新包）。

> 手机端连接同一台服务器：打开 App →「扫描局域网」或手填 `http://<服务器IP>:端口` → 登录。
> 默认账号是 `admin` / `admin1234`，**但首次登录会先要求你设置自己的密码**。

## 功能

- **扫描**：多个源文件夹、递归扫描 20+ 种视频格式，自动用 ffmpeg 抽封面（默认取第一帧）、读时长/分辨率/编码，按 mtime+size 增量更新。
  **扫描任务是串行队列**（同参数自动合并、可取消），所以连着点几次「扫描」不会再把数据库顶出 `UNIQUE constraint failed`；
  每个源文件夹和每个标签目录都会记下「最后扫描时间 + 最近一次结果」，网页端页头有常驻的扫描面板（进度、排队、最近 8 次记录）。
- **目录规则**（保存时就会拦）：源文件夹之间不能互相包含；源不能放进标签目录、标签不能放进源目录；标签之间也不能重叠。
  标签的目的文件夹是**必填**，留空默认落到 `<数据目录>/organized/<标签名>`。
- **播放页（主页面）**：登录后直接进入；滚轮/上下滑切换视频，单击暂停，长按 2× 加速，长按左右拖动调速，进度条可拖，自动记录播放进度（下次接着看）。侧栏两个页签：**播放列表**（搜索/筛选/标签）+ **整理**（勾选标签，预览要移动的文件，一键整理）。
- **标签**：自己建（新装不再预置任何标签），可增删改、改颜色、给每个标签指定绝对目的文件夹；
  排序可拖（网页端按住行、手机端长按行），顺序会存到后端，三端一致。
- **整理**：按标签移动到对应文件夹；重名自动加 ` (1)`；跨盘自动「复制→校验→删除」；整批记录可**撤销**；单文件失败不中断整批。
  - **整理前先查可写性**：目标目录不存在或服务用户没有写权限，会在视频库顶部和整理页亮一条黄色提示条（写明哪个目录、什么原因），执行时自动跳过这些项并在结果里说明。
  - **失败会如实报错**：如果一个都没搬成，任务状态直接是失败并写明原因（「N 个视频全部整理失败：…」），可以展开看每个文件的失败原因，不再假装「已完成」。
- **缓存有上限**：转码产生的 HLS 分片默认超过 **4 GB** 或 **7 天**没看就自动清理（设置页可改上限/过期时间，也能一键清理）。安卓端本机播放缓存也是可选的 256 MB / 512 MB / 1 GB / 2 GB / 4 GB，超了淘汰最久没看的。
- **管理页**（8 个子视图）：概览（统计/源文件夹/扫描/标签分布/最近整理）、视频库（筛选/搜索/排序/批量打标签）、标签管理、整理（预览+执行+记录+撤销）、播放历史、设置（转码与缓存上限）、登录管理（改用户名/密码、登录会话）、关于项目。
- **三档主题**：深色 / 浅色 / 跟随系统，网页端和手机端共用同一份偏好键 `vs-theme`。
- **播放兼容**：MP4/MOV/WebM（H.264 + AAC）直接 `<video>` 播放并支持 Range 拖拽；其它（MKV/AVI/HEVC…）自动用 ffmpeg 切成 HLS 边转边播。
  有显卡时优先 GPU 硬解/硬转码（NVENC / QSV / AMF / VideoToolbox），转码并发默认限 2 路，卡死有看门狗。
- **飞牛桌面不再白屏**：应用除了自己的 TCP 端口，还额外监听 `target/videosorter.sock` 并接入飞牛统一网关（`/app/com-videosorter-app`），
  从 HTTPS 域名打开飞牛桌面时窗口里能正常显示（以前是 HTTPS 页面里嵌 `http://IP:端口` 的 iframe，被浏览器当混合内容拦掉）。
  手机 App、Windows 桌面端、`http://IP:端口` 直连的用法完全不变。
- **文件接口只认存储池**：目录选择器、添加源文件夹/标签目标文件夹、上传目录、设置导入，一律只接受存储池（`/vol1`…）里的绝对路径。
  `..` 穿越、`%2e%2e` 编码绕过、目录前缀伪装（`/vol1/share` 不放行 `/vol1/share-other`）、指向池外的符号链接都会被拒；
  系统根目录、`/etc`、`/tmp` 既列不出来也加不进去。升级前已经在用的目录照旧可用（老配置不会被判非法）。
- **适配平板**：手机端不再锁竖屏，跟随设备旋转；横屏时视频库变多列网格、设置页变「左边设置项 / 右边展开二级菜单」的主从分栏、
  整理页变左右两栏（左边选标签组、右边看这次要动哪些文件），播放页右下角有全屏按钮（只有播放页进横屏全屏）。

## 快速开始

### 环境要求

| 组件 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.10+ | 后端，仅标准库 + fastapi/uvicorn |
| Node.js | 18+ | 只在构建网页端时需要 |
| ffmpeg / ffprobe | 4.0+ | 抽封面 + 转码 + 时长探测（也可放进 `server/tools/`） |

### 启动（Linux / macOS / fnOS）

```bash
chmod +x run.sh          # 拷贝到服务器后常见 Permission denied，先给执行权限
./run.sh                 # 首次会自动建 venv、装依赖、构建网页端
./run.sh --port 8080     # 自定义端口
```

打开 `http://<服务器IP>:8080`，默认账号 **admin / admin1234**。

### 启动（Windows）

```bat
run.bat
```

### 启动（Docker）

```bash
docker run -d --name videosorter \
  -p 8080:8080 \
  -v /你的/视频目录:/videos \
  -v /你的/数据目录:/data \
  1045188196/videosorter:latest
```

compose、环境变量、目录权限等完整说明见 [packaging/docker/README.md](packaging/docker/README.md)。

## 使用流程

第一次打开应用会弹一次这个流程；设置页右上角「使用流程」可以再看。

1. 管理页 →「视频库」→ 添加源文件夹。
2. 管理页 →「标签管理」→ 新建标签。
3. 回到播放页，挑视频看，点底部标签分类。
4. 侧栏切到「整理」→ 取消不想动的标签 → 点「开始整理」。
5. 文件会移动到标签对应文件夹；要反悔就在「整理记录」里撤销。

## fnOS 应用（.fpk）

```bash
bash packaging/fnos/build.sh
# 产物：dist/fnos/videosorter-<版本>-x86.fpk（约 30 MB）
# 打 arm 包：VS_ARCH=arm bash packaging/fnos/build.sh
```

> 打 fpk 前请先清空 `dist/android/`：脚本会把那个目录里的 `videosorter-*.apk` 全部塞进包里，留着旧版本会让包白白大一圈。
>
> 提交飞牛应用中心要求 `.fpk` 带**开发者签名**。没有证书时退回不签名（只能本机手动装，过不了审核）。

构建依赖：`python3`（fnOS 自带 3.11）、`npm`（首次构建网页端）、
[fnpack](https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64)（脚本按 `~/.cache/fnpack/fnpack` → `/tmp/fnpk/fnpack133` → `/tmp/fnpk/fnpack` 顺序找，也可用 `FNPACK=` 指过去；要签名必须 1.3.3+）。

## 目录结构

```
server/                 Python 后端（FastAPI + SQLite）
  videosorter/
    config.py           配置读写（跨平台数据目录）
    paths.py            目录规则（规范路径 / 包含 / 重叠判断）
    db.py               SQLite schema 与访问层（WAL）
    auth.py             PBKDF2 密码 + 令牌
    media.py            ffmpeg/ffprobe 封装、缩略图、HLS 转码
    scanner.py          递归扫描 + 增量更新
    organizer.py        整理计划、可写性预检、移动文件（原子/跨盘）、撤销
    cache.py            HLS 转码缓存的按容量/按时间清理（后台每小时一次）
    tasks.py            后台任务注册表（扫描/整理/转码进度）
    api/                各路由：auth/settings/tags/sources/scan/videos/stream/organize/upload/cache
    app.py              FastAPI 装配 + 静态托管网页端
    __main__.py         CLI 入口（python -m videosorter）
  tests/                pytest 接口测试（200 项，含 Range、HLS、整理状态、目录规则、上传安全、网关前缀）
web/                    网页端（Vue 3 + Vite + TypeScript）
  src/views/Player.vue  播放页（主页面）
  src/views/Manage.vue  管理页（8 个子视图：概览/视频库/标签管理/整理/播放历史/设置/登录管理/关于项目）
  src/base.ts           子路径前缀自适应（网关下的 /app/<包名> 前缀、API 与媒体地址）
  src/styles/           设计令牌 + 播放页/管理页样式
android/                手机端（Kotlin + Compose + Media3）
src-tauri/              Windows 桌面端（Tauri 2，内嵌后端 sidecar）
design/                 早期 UI 原型（纯 HTML，可用浏览器直接打开）
packaging/              fpk / docker / Windows 打包定义（fnOS 签名证书放 packaging/fnos/signing/，不入库）
tools/                  本机脚本：preflight.sh（发版前自检）、e2e-web.sh、build-apks.sh、fix-perms.sh
docs/                   架构与部署文档、截图
```

## 配置

配置文件在数据目录下（Linux 默认 `~/.config/video-sorter/config.json`，Windows 为 `%APPDATA%\VideoSorter\config.json`，也常用 `--data-dir` 指定）。

```json
{
  "port": 8080,
  "host": "0.0.0.0",
  "root_dir": "",
  "allow_lan": true,
  "theme": "auto",
  "transcode": true,
  "transcode_encoder": "auto",
  "transcode_preset": "veryfast",
  "transcode_jobs": 2,
  "hls_cache_limit_mb": 4096,
  "hls_cache_max_age_hours": 168,
  "thumb_position": 0.0,
  "scan_workers": 3,
  "upload_dir": "",
  "discovery": true,
  "discovery_port": 38080
}
```

- `root_dir`：整理根目录。留空时，标签没写绝对路径就落到「源文件所在目录/标签名」。
- `transcode`：关闭后，不能直接播放的格式会提示「无法直接播放」而不是转码。
- `transcode_encoder`：`auto` 表示有显卡就用硬编（NVENC / QSV / AMF / VideoToolbox），也可写死 `libx264`。
- `transcode_jobs`：同时转码的路数上限，默认 2。不限的话拖几下进度条就会同时起好几个 ffmpeg，NAS 直接卡死。
- `hls_cache_limit_mb` / `hls_cache_max_age_hours`：转码缓存上限与保留时长，超限按「最久没看」从旧到新删；设 `0` 表示该项不清理。
- `thumb_position`：封面取第几帧（0~1），默认 `0.0` 取第一帧。
- `upload_dir`：手机上传文件的落盘目录；留空则用「整理根目录/手机上传」（再退到第一个源目录/手机上传）。
- `discovery` / `discovery_port`：局域网发现（UDP 38080）。开着时手机 App 点「扫描局域网」就能找到服务器，不用手输 IP。
- 命令行参数：`--host --port --data-dir --web-dir --open --reload --log-level`；
  网关相关两个：`--uds <socket 路径>`、`--url-prefix "/app/com-videosorter-app,/app/com.videosorter.app"`（逗号分隔可写多个前缀）。
- 每一项也能用环境变量 `VIDEOSORTER_<KEY>`（大写）临时覆盖，只影响本次进程、不会写回 `config.json`。
- `VIDEOSORTER_ALLOWED_ROOTS`：文件接口允许访问的目录白名单（用 `os.pathsep` 分隔，Linux/macOS 是 `:`，Windows 是 `;`）。
  不设时自动放行「存储池（`/vol*`、macOS `/Volumes/*`、Windows 各盘符）+ 应用自己的数据目录 + 已经配置过的目录」；
  设了它就**只认它**。Docker 镜像里已经设成 `/videos:/data`（容器里没有 `/vol*`），想多挂一个目录就把它追加进这个变量。

## 开发

```bash
# 后端
cd server && .venv/bin/python -m pytest -q          # 214 项测试
.venv/bin/python -m videosorter --port 8080 --web-dir ../web/dist

# 网页端热更新（/api 自动代理到 8080）
cd web && npm install && npm run dev

# 浏览器端到端（真浏览器，22 项）
bash tools/e2e-web.sh

# 安卓安装包（安卓源码没改动时自动跳过编译）
tools/build-apks.sh

# 发版前自检：版本号九处 / 类型检查 / 后端全量 / fpk 打包冒烟 / E2E
tools/preflight.sh
```

## 界面预览

手机端：

| 播放页 | 视频库 |
| --- | --- |
| ![手机播放页](docs/screenshots/mobile-player-dark.png) | ![手机视频库](docs/screenshots/mobile-list-light.png) |

| 整理 | 设置 |
| --- | --- |
| ![手机整理](docs/screenshots/mobile-organize-light.png) | ![手机设置](docs/screenshots/mobile-settings-light.png) |

平板横屏：

| 视频库（多列网格） | 设置（主从分栏） |
| --- | --- |
| ![平板视频库](docs/screenshots/v140-tablet-landscape-list.png) | ![平板设置](docs/screenshots/v140-tablet-settings-split.png) |

| 整理（左右两栏） | 上传下载（在设置右侧展开） |
| --- | --- |
| ![平板整理](docs/screenshots/v140-tablet-organize-columns.png) | ![平板上传下载](docs/screenshots/v140-tablet-settings-transfer.png) |

网页端：

| 播放页（深色） | 播放页（浅色） |
| --- | --- |
| ![播放页深色](docs/screenshots/player-dark.png) | ![播放页浅色](docs/screenshots/player-light.png) |

| 整理页签 | 管理页概览（浅色） |
| --- | --- |
| ![整理](docs/screenshots/player-org-dark.png) | ![概览](docs/screenshots/manage-overview-light.png) |

| 视频库 | 标签管理 |
| --- | --- |
| ![视频库](docs/screenshots/manage-library-light.png) | ![标签](docs/screenshots/manage-tags-dark.png) |

## 许可证

[MIT](LICENSE) © 2026 mdjbn

## 致谢

- [FastAPI](https://fastapi.tiangolo.com/)、[uvicorn](https://www.uvicorn.org/)、[SQLite](https://sqlite.org/)
- [Vue 3](https://vuejs.org/)、[Vite](https://vitejs.dev/)、[hls.js](https://github.com/video-dev/hls.js)
- [Media3 / ExoPlayer](https://developer.android.com/media/media3)、[Jetpack Compose](https://developer.android.com/jetpack/compose)
- [Tauri](https://tauri.app/)、[PyInstaller](https://pyinstaller.org/)、[ffmpeg](https://ffmpeg.org/)
