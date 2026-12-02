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

安装包都在 [Releases](https://github.com/mdjbn/video-sorter/releases) 里，按你的设备挑：

| 你要装的 | 下载文件 | 说明 |
| --- | --- | --- |
| fnOS / Linux 服务器 | `run.sh`（源码运行）、`videosorter-<版本>-x86.fpk` / `-arm.fpk`（fnOS 应用中心） | 一个后端给三端用；fpk 装完在应用中心点开即可 |
| Docker / NAS | `1045188196/videosorter:<版本>`（Docker Hub）或 `ghcr.io/mdjbn/video-sorter:<版本>` | 多架构镜像（amd64 / arm64），见下面「启动（Docker）」 |
| Windows 单机使用 | `VideoSorter-<版本>-x64-setup.exe`（NSIS）或 `VideoSorter-<版本>-x64.msi` | 内嵌 Python 服务与网页端，双击即用 |
| 安卓手机 | `videosorter-<版本>-arm64-v8a.apk` / `-armeabi-v7a.apk` | 统一签名的正式包，可直接覆盖升级（需允许「安装未知应用」） |

当前版本 **v1.4.5**（桌面图标改走飞牛统一网关，HTTPS 桌面里点开不再白屏；`.fpk` 带开发者签名；应用包名改为 `com.videosorter.app`）。

> **从 1.4.1 及更早版本升级到 1.4.5+**：应用包名从 `videosorter` 改成了 `com.videosorter.app`，**不能覆盖升级**。
> 请先在应用中心卸载旧版（卸载时选「保留数据」），再装新的 `.fpk`，向导里端口填原来那个，数据目录不受影响。

> 安卓包从 **1.3.4** 起改用固定证书签名，以后升级可直接覆盖安装。**已经装了 1.3.4 之前旧包的手机，需要卸载一次再装**（旧包是每次构建随机签名，装不上新包）。

> 手机端连接同一台服务器：打开 App →「扫描局域网」或手填 `http://<服务器IP>:8080` → 登录。
> 默认账号是 `admin` / `admin1234`，**但首次登录会先要求你设置自己的密码**（网页端和 App 一样），
> 改完才进主界面 —— 默认口令谁都知道，不让它一直挂在公网上。

## 功能

- **扫描**：多个源文件夹、递归扫描 20+ 种视频格式，自动用 ffmpeg 抽封面（默认取第一帧）、读时长/分辨率/编码，按 mtime+size 增量更新。
  **扫描任务是串行队列**（同参数自动合并、可取消），所以连着点几次「扫描」不会再把数据库顶出 `UNIQUE constraint failed`；
  每个源文件夹和每个标签目录都会记下「最后扫描时间 + 最近一次结果」，网页端页头有常驻的扫描面板（进度、排队、最近 8 次记录）。
- **目录规则**（保存时就会拦）：源文件夹之间不能互相包含；源不能放进标签目录、标签不能放进源目录；标签之间也不能重叠。
  标签的目的文件夹是**必填**，留空默认落到 `<数据目录>/organized/<标签名>`。
- **播放页（主页面）**：登录后直接进入；滚轮/上下滑切换视频，单击暂停，长按 2× 加速，长按左右拖动调速，进度条可拖，自动记录播放进度（下次接着看）。侧栏两个页签：**播放列表**（搜索/筛选/标签）+ **整理**（勾选标签，预览要移动的文件，一键整理）。
- **标签**：默认 5 个（旅行/美食/运动/学习/待整理），可增删改、改颜色、给每个标签指定绝对目的文件夹；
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

打开 `http://<服务器IP>:8080`，默认账号 **admin / admin1234**，首次登录会强制你先设置一个新密码，改完才进主界面。

### 启动（Windows）

```bat
run.bat
```

或者手动：

```bash
cd server
python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m videosorter --web-dir ..\web\dist
```

### 安装向导（fnOS）

安装 fpk 时向导会让你填写**服务端口**（默认 8610），装好后应用中心「打开」会自动使用该端口；卸载时可以选择**保留数据**（重装后继续用）或**删除所有数据**（只清应用自己的数据库与上传目录，不碰你的源文件夹）。详见 `docs/build.md` 第 9 节。

### 启动（Docker）

```bash
docker run -d --name videosorter \
  -p 8080:8080 \
  -v /你的/视频目录:/videos \
  -v /你的/数据目录:/data \
  1045188196/videosorter:latest
```

镜像由 CI 构建并同时推到 Docker Hub 与 GHCR（同一内容，每次发版出 `linux/amd64` + `linux/arm64` 两个架构，
也可以本地 `docker build -f packaging/docker/Dockerfile -t videosorter:dev .`）。
`/data` 放数据库、封面、HLS 缓存和手机上传，**必须持久化**；手机 App 的「扫描局域网」在 bridge 网络下
发现的是容器 IP，要用 `--network host` 或让手机手填 `http://<NAS IP>:8080`。
compose、环境变量、目录权限等完整说明见 [packaging/docker/README.md](packaging/docker/README.md)。

## 使用流程

1. 管理页 →「视频库」→ 添加源文件夹。
2. 管理页 →「标签管理」→ 新建标签。
3. 回到播放页，挑视频看，点底部标签分类。
4. 侧栏切到「整理」→ 取消不想动的标签 → 点「开始整理」。
5. 文件会移动到标签对应文件夹；要反悔就在「整理记录」里撤销。

## 装成 fnOS 应用（.fpk）

打包脚本会把后端、网页端和运行时依赖一起塞进 fnOS 应用包，装完在桌面上就是一个图标，
不用开终端、不用 Docker、不用手动建 venv。

```bash
bash packaging/fnos/build.sh
# 产物：dist/fnos/videosorter-<版本>-x86.fpk（约 30 MB）
# 想打 arm 包：VS_ARCH=arm bash packaging/fnos/build.sh
```

> 打 fpk 前请先清空 `dist/android/`：脚本会把那个目录里的 `videosorter-*.apk` 全部塞进包里，
> 留着旧版本会让包白白大一圈（也见过匹配不到时打出个 3.7 MB 的空包）。

> 提交飞牛应用中心要求 `.fpk` 带**开发者签名**（`fnpack` **1.3.3** 起支持，[下载](https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64)）。
> 证书一次性签发后放在 `packaging/fnos/signing/`（私钥已 gitignore），`build.sh` 检测到 `developer.key` + `developer.crt` 就自动带 `--key --cert`；
> 没有证书时退回不签名（只能本机手动装，过不了审核）。
> **CI 也签名**：把这两份文件 base64 存进仓库 secrets `FNOS_SIGN_KEY_BASE64` / `FNOS_SIGN_CERT_BASE64`，
> `fnos.yml` 打包前还原证书、打完校验 `META-INF/signature.json` 存在再清私钥。完整步骤见 [docs/build.md](docs/build.md) 第 8 节。

安装：fnOS「应用中心」→ 手动安装 → 选 `videosorter-<版本>-x86.fpk` → 向导里填服务端口（默认 `8610`）→ 等启动完成，
桌面会出现「视频整理」图标，也可以直接访问 `http://<NAS>:端口`。

安装后的位置与行为：

| 项目 | 位置 / 说明 |
| --- | --- |
| 程序 | `/var/apps/com.videosorter.app/target`（含 `videosorter/`、`vendor/`、`webdist/`、`videosorter.sock`） |
| 数据（数据库、缩略图、HLS 缓存） | `@appdata/com.videosorter.app`（从旧包名升级时把 `@appdata/videosorter` 的内容拷过去即可） |
| 手机上传落盘 | 共享目录 `com.videosorter.app/uploads`（文件管理器里可见） |
| 端口 | 安装向导里填的 `ui_port`（默认 `8610`），装完可在「应用设置」里重开向导改 |
| 桌面入口 | 走飞牛统一网关 `/app/com-videosorter-app`；同时仍监听自己的 TCP 端口，直连照旧可用 |
| 运行身份 | 专用应用用户（`config/privilege` 里 `run-as=package`），不是 root |
| ffmpeg | 用系统自带的；想用自带的版本就把 `ffmpeg`/`ffprobe` 放进 `.../target/tools/` |

> 视频文件访问：fnOS 应用默认只能访问用户授权的目录。第一次使用请在「应用设置 → 授权目录」
> 里把放视频的目录加进去，或在网页端「概览 → 添加源文件夹」里填该目录。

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

## 开发

```bash
# 后端
cd server && .venv/bin/python -m pytest -q          # 200 项测试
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

## 手机端 / Windows 端

- **Android**：`android/` 是 Kotlin + Compose + Media3 工程，竖向滑动切视频、打标签、整理、上传下载、多服务器切换；登录页可「扫描局域网」自动填服务器地址（靠后端的 UDP 发现）。
  不锁方向，手机和平板都跟随系统旋转：宽屏（≥600dp）下视频库自动变多列网格，设置页在主从分栏里展开二级菜单，整理页左右分栏；播放页右下角有全屏按钮，只有播放页会进横屏全屏。构建见 [docs/build.md](docs/build.md)（本机需 Android SDK；仓库里配了 GitHub Actions 出 APK）。
- **Windows**：`src-tauri/` 用 Tauri 2 把同一份 Python 后端打成 sidecar，装完即是「自带服务」的桌面应用，可整理本机磁盘。
  PyInstaller 不能交叉编译，所以安装包统一由 GitHub Actions 的 `windows-latest` 编译（发版时自动出 NSIS + MSI）；
  想在 Windows 上自己出绿色版就跑 `packaging\build-portable.bat`，得到 `dist\portable\videosorter-server\`，双击「启动.bat」即用。
- **Docker**：`packaging/docker/` 是镜像定义（多阶段构建：node 编网页端 → python + ffmpeg 运行时），
  发版时自动构建 `linux/amd64` + `linux/arm64`，同时推 Docker Hub 与 GHCR。
- **发版**：打 `v*` tag（或手动触发 `.github/workflows/release.yml`）会跑测试、出 APK / fpk / Windows 安装包，
  并挂到 GitHub Release；同一个 tag 也会触发 `.github/workflows/docker.yml` 推镜像。
  Windows 构建失败不会拦住其余产物。

## 界面预览

手机端真机（Xiaomi M2104K10AC / Android 13，连局域网里运行的服务实拍）：

| 播放页 | 视频库 |
| --- | --- |
| ![手机播放页](docs/screenshots/mobile-player-dark.png) | ![手机视频库](docs/screenshots/mobile-list-light.png) |

| 整理 | 设置 |
| --- | --- |
| ![手机整理](docs/screenshots/mobile-organize-light.png) | ![手机设置](docs/screenshots/mobile-settings-light.png) |

平板横屏（Samsung Galaxy Tab S7+ / Android 16，v1.4.0 起的适配）：

| 视频库（多列网格） | 设置（主从分栏） |
| --- | --- |
| ![平板视频库](docs/screenshots/v140-tablet-landscape-list.png) | ![平板设置](docs/screenshots/v140-tablet-settings-split.png) |

| 整理（左右两栏） | 上传下载（在设置右侧展开） |
| --- | --- |
| ![平板整理](docs/screenshots/v140-tablet-organize-columns.png) | ![平板上传下载](docs/screenshots/v140-tablet-settings-transfer.png) |

网页端（截图由无头浏览器对运行中的服务实拍，见 `docs/screenshots/`；片子是 Mixkit 的免费素材）：

| 播放页（深色） | 播放页（浅色） |
| --- | --- |
| ![播放页深色](docs/screenshots/player-dark.png) | ![播放页浅色](docs/screenshots/player-light.png) |

| 整理页签 | 管理页概览（浅色） |
| --- | --- |
| ![整理](docs/screenshots/player-org-dark.png) | ![概览](docs/screenshots/manage-overview-light.png) |

| 视频库 | 标签管理 |
| --- | --- |
| ![视频库](docs/screenshots/manage-library-light.png) | ![标签](docs/screenshots/manage-tags-dark.png) |

## 测试

```bash
# 后端：200 项测试（接口 + 打包目录探测，含 Range、HLS 转码、整理状态、目录规则、上传安全、网关前缀、局域网发现）
cd server && .venv/bin/python -m pytest -q

# 安卓：34 项纯 JVM 单元测试（地址归一化 / 主题循环 / 模型解析 / 局域网回包解析 / 扫描文案 / 整理摘要）
cd android && gradle testDebugUnitTest

# 网页端端到端（一条命令：自动生成样片 → 起服务 → 真实浏览器点一遍 → 关服务）
# 需要 puppeteer：npm i puppeteer@23（或用 VS_NODE_PATH 指到已装的 node_modules）
bash tools/e2e-web.sh
```

实测结果（v1.4.5）：后端 **200 passed**、安卓单测 **34 passed**、网页端 E2E **22 项**全绿
（CI 里也跑：`.github/workflows/backend.yml`、`e2e.yml`、`android.yml`）；
手机端与平板都已在真机上跑通「局域网发现 → 登录（含首次强制改密）→ 上传 → 播放（含 HLS 转码）→ 打标签 → 整理 → 下载」；
飞牛桌面窗口（HTTPS 域名 + 网关前缀）里也实测可用：页面正常显示，nginx 日志里 149 条网关请求全 200，视频分片播放（Range 206）正常。

## 在 fNOS 上开发的小提示

这台机器的卷子有点特别：新文件会以 mode 000 落盘，`git` / `gradle` 之类会读不了自己刚写的文件。
在项目根跑一次 `bash tools/fix-perms.sh` 即可；git 需要
`git config --global --add safe.directory "$(pwd)"`（父目录属主与当前用户不同）。
更详细的编译踩坑见 [docs/build.md](docs/build.md)。

## 安全说明

- 单人使用：一个账号 + PBKDF2 密码哈希，登录态是 HttpOnly Cookie（7 天），所有 `/api/*`（除登录/健康检查）都要求登录。
- **默认口令不能长期使用**：后端在登录/`me` 响应里带回 `must_change_password`，网页端把登录卡片切成「设置新密码」，
  手机端弹一个关不掉的对话框，改完才放行。判断方式是直接校验当前密码哈希是否还是默认口令，老库升级后同样有效。
- **路径都做了约束**：上传的文件名只取最后一段、挡掉 `../` 与控制字符（不可用时按时间戳命名），上传目录必须是绝对路径且不能含 `..`；
  视频只通过后端流式读取，不暴露任意路径。
- **产物都带签名**：fnOS 的 `.fpk` 用开发者证书签（包内 `META-INF/signature.json`），Android APK 用固定证书（`SHA-256: 476ee598…c225`）可直接覆盖升级。
- 走飞牛网关时应用额外开一个 unix socket（`target/videosorter.sock`，只由网关转发进来），自己的 TCP 端口仍在；鉴权还是自建的 Bearer/Cookie，没有任何 `/api/*` 被豁免。
- 默认监听 `0.0.0.0`，请只在可信局域网使用；公网部署请放到反向代理 + HTTPS 后面。
- 视频文件只通过后端流式读取，不暴露任意路径；目录选择器的 `/api/fs/list` 仅返回目录名。

## 许可证

[MIT](LICENSE) © 2026 mdjbn

选 MIT 的原因：这个项目是「自己 NAS 上用的工具」，MIT 最短、最容易理解，
别人想拿去改、二次分发、甚至塞进自己的商业产品都不需要额外沟通；
同时保留版权声明与免责条款，出问题时责任边界清楚。

> 如果你更在意「别人把它改成收费的托管服务但不回馈代码」，可以把 `LICENSE` 换成
> [AGPL-3.0](https://www.gnu.org/licenses/agpl-3.0.html)（自托管类项目常见选择）。
> 换协议只改这一个文件 + README 这一段即可，代码本身不用动。

## 致谢

- [FastAPI](https://fastapi.tiangolo.com/)、[uvicorn](https://www.uvicorn.org/)、[SQLite](https://sqlite.org/)
- [Vue 3](https://vuejs.org/)、[Vite](https://vitejs.dev/)、[hls.js](https://github.com/video-dev/hls.js)
- [Media3 / ExoPlayer](https://developer.android.com/media/media3)、[Jetpack Compose](https://developer.android.com/jetpack/compose)
- [Tauri](https://tauri.app/)、[PyInstaller](https://pyinstaller.org/)、[ffmpeg](https://ffmpeg.org/)
