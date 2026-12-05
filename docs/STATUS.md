# 交付状态与验证矩阵

> 当前版本 **v1.5.0**（已发布，tag `v1.5.0` @ `9f6cceb`，Release 六附件齐全）。
> ⚠️ **线上 18610 目前是「已卸载」状态**：2026-12-05 按要求卸载重装，卸载成功但应用中心的安装接口整体异常
> （`install/task`、`install/cancel` 都回 `{"code":10030,"msg":""}`，包本身 `--dry-run` 全绿），需重启应用中心/NAS 后
> 装 `/vol1/@appshare/Harness/vs-150/videosorter-1.5.0-x86.fpk`，详见 HANDOFF §8.63 ③。
> 三条里程碑（M1 服务端+网页端、M2 安卓端、M3 Windows 桌面端/发版）的代码都已落地。
> 下表区分「本机已验证」与「只能在 CI / 真机上验证」，避免把没跑过的当成跑过了。

## 一、能直接跑起来的（服务器 / 网页端）

```bash
git clone <repo> && cd video-sorter
chmod +x run.sh
./run.sh                 # 首次会自动建 venv、装依赖、构建网页端
# 打开 http://<服务器IP>:8080  （默认账号 admin / admin1234，首次登录会强制你改密码）
```

- 数据默认在 `~/.config/video-sorter/`（Linux）/ `%APPDATA%\VideoSorter`（Windows），可用 `--data-dir` 指定。
- systemd 常驻模板：`packaging/videosorter.service`。

## 二、验证矩阵

| 模块 | 项目 | 状态 | 证据 |
| --- | --- | --- | --- |
| 后端 | 接口/扫描/播放/整理/撤销/上传/发现/完整备份 | ✅ 本机通过 | `cd server && .venv/bin/python -m pytest -q` → **251 passed**（Windows 上跳过 9 个只读目录用例，见下）|
| 后端 | Range 播放 + 按需 HLS 转码 | ✅ 本机通过 | pytest 内 mkv→HLS 用例（`index.m3u8` + `seg00000.ts`）|
| 网页端 | 类型检查 + 生产构建 | ✅ 本机通过 | `cd web && npx vue-tsc --noEmit && npm run build:only` |
| 网页端 | 端到端（登录/播放/打标签/主题/整理/撤销/管理页） | ✅ 本机通过（1.5.0 起 23 项） | `bash tools/e2e-web.sh` → **23/23 PASS**（CI：`.github/workflows/e2e.yml`；含「默认口令登录后要求先设新密码」）|
| 网页端 | 完整备份（视频库 + 播放进度 + 整理历史）+ 恢复后自动扫描（v1.5.0 已发布） | ✅ 本机通过 | 两个本地实例端到端：A 建库导出 `format_version 2 / videos 6 / batches 1`，B 空库导入 → `pending 6` → 自动扫描 `matched 6 / tagged 2 / progress 2 / added_at 6`，标签/进度/整理历史全部对上；同一备份导两遍幂等（`files` 不翻倍）；冲突标签（同名不同路径且在用）报「标签名重复」且不改本机路径；puppeteer 截图 `v1417-backup-card.png`、`v1417-conflict.png` |
| 网页端 | 扫描队列面板 + 逐目录 toast（未发版） | ✅ 本机通过 | 18942 + puppeteer：按钮在主题按钮左侧、面板进度/排队/历史、逐目录 6 条 toast 全播；截图 `v139-scan-panel-*.png` |
| 网页端 | 设置页卡片重排（未发版，**§8.36 已作废**） | ❌ 用户否决（说更乱） | 两列 grid 按行排，卡片高度不同就必然留空；光挪顺序躲不掉，见 §8.37 |
| 网页端 | 设置页改两列瀑布流（未发版） | ✅ 本机通过 | 两个 `.set-col` 独立堆叠，行内零空白（卡片高 280/524/156 与 352/385/287 各不相同）；列高 988/1052；1100/820/560px 单列无横向滚动；顺手修好 GPU 开启时编码器下拉空白（`auto` 被过滤）；e2e 21/21；截图 `v139-settings-masonry*.png` |
| 网页端 | 上次扫描结果落库并显示（未发版） | ✅ 本机通过 | 18942：源文件夹 `97 个视频 · 上次扫描 今天 16:25 · 新增 1`；标签 `扫于 今天 16:25 · 无变化`，悬停看完整明细；截图 `v139-last-scan-result-*.png` |
| 发布 | v1.5.0（完整备份 + e2e 修复）tag `v1.5.0` @ `9f6cceb` | ✅ 已发布 | CI Release 五 job 全绿，六附件（arm/x86 fpk、arm64/armeabi apk、x64 setup.exe/msi）；顺手修了 Windows 上两条把路径当正斜杠比较的用例（`test_fs_guard.py:122`、`test_settings_backup.py:74/80/81/84`）；后端 251 passed、网页端 build 通过、e2e 23/23；HANDOFF §8.63 |
| 发布 | v1.3.9 九处版本号 + 两处 changelog 同步，四产物构建通过 | ✅ 已发布 | 后端 180 passed、安卓 34/34、e2e 21/21；APK `10309/1.3.9` 签名 `476ee598…c225`；fpk 31.6 MB 解包核对通过；真机装 release 包正常；CI run `41642972157` 五 job 全绿，Release 六附件 |
| 修复 | `norm_path` 在 Windows 上把盘根 `D:\` 截成 `D:`（CI windows job 两次红） | ✅ 已修 | 改用 `_is_root_text()`（平台原生 `Path.parent == Path` + 跨平台形状判断）；测试改成 `Path.cwd().anchor` 并新增盘根用例；HANDOFF §8.39 |
| 安卓 | 跟上扫描改动：排队态不算完成 / 建标签必填目录 + 422 可读 / 按目录显示上次扫描 / 逐目录结果 toast（未发版，§8.38） | ✅ 真机通过 | M2104K10AC + 18942：标签页 5 行显示「扫于 今天 19:55 · 没有变化 / 没有视频 / 未扫描」，点单个标签 ⟳ 弹「标签「运动」：没有视频」，源文件夹页两行各带上次扫描；单测 34/34；截图 `v139-android-*.png` |
| 安卓 | 修「标签列表整页空掉」：`last_scan_at` 后端返回 null、模型写成非空 String → 整个列表反序列化失败（未发版） | ✅ 真机通过 | `Tag.lastScanAt`/`Source.lastScanAt` 改可空 + Json 加 `coerceInputValues`；改前 0 个标签、改后 5 个正常 |
| 网页端 | 整理失败明细 / 不可写提示条 / 缓存设置（1.3.6） | ✅ 本机通过 | 18941 实例 + puppeteer 逐场景截图，见 `docs/screenshots/v136*.png`、`v136b-*.png` |
| 安卓 | 四条体验改进（1.3.7：滚动位置 / 去水波 / 排序按钮 / 横屏全屏） | ✅ 真机通过 | 见下方「安卓真机实测（1.3.7）」，截图 `v136c-*.png`、`v136g-*.png`、`v137-*.png` |
| 安卓 | 视频库去分组 + 排序（1.3.8） | ✅ 真机通过 | 37 个视频连成一条列表；四个字段与升降序切换逐一验证，截图 `v138-*.png` |
| 文档 | README 更新到 v1.4.1（提交 `bbb63d1`） | ✅ 已推送 | 287→332 行：修正 fpk 体积/测试数字/thumb_position/配置示例，补扫描队列、目录规则、缓存上限、平板适配、强制改密与路径校验，新增平板截图四张 |
| 上架自查 | 路径安全 + 首装默认口令（v1.4.1 已发布） | ✅ 本机+真机通过 | 上传文件名/目录参数校验（8 个新用例）；默认口令登录后强制设新密码（网页卡片切换 + 安卓不可关闭弹窗，4 个新用例）；后端 192 passed、安卓 34/34、网页 e2e 22/22 |
| 网关 | 桌面图标改走飞牛统一网关（v1.4.5，已发布） | ✅ 真机通过 | HTTPS 桌面里不再白屏；`/app/com-videosorter-app` 前缀剥离 + `<base href>` 注入；nginx 日志 149 条网关请求全 200，播放（range 206）/上传/下载 App 均通过；后端 200 passed；签名 fpk `dist/fnos/videosorter-1.4.5-x86.fpk` |
| 后端 | 文件接口按飞牛用户 UID 复核 ACL（v1.4.14，未发版） | ✅ 本机通过 | `test_fnos_acl.py` 17 项；全量 **236 passed**；socket 不可达时降级放行（只记日志） |
| 打包 | 装包后全部 500 修复（v1.4.15） | ✅ NAS 实测 | 依赖九个包 `==` 钉死 + 打包期冒烟自检；NAS `/api/health` 200，18 项功能测试全过；HANDOFF §8.60 |
| 网页端 | 恢复备份后向飞牛申请目录权限（v1.4.16，未发版） | ✅ NAS 实测（授权一步用 CLI 模拟） | `fs/access` denied→ok；导入弹「有 1 个目录需要授权」；「请求权限」打开 `/app-auth/authorize-user-file` 路由（302 登录页而非 404）；回跳页 postMessage + 自动关窗；补授权后扫描 `found 2 / added 2`；全量 **243 passed**；截图 `v1416-need-auth.png`、`v1416-auth-route.png` |
| 上架整改 | 文件接口路径限制（未发版，§8.53） | ✅ 本机验证通过 | 新增 `server/videosorter/fsguard.py`：只放行存储池 `/vol*` + 应用数据目录 + 已配置目录；`..`/`%2e%2e`/前缀伪装/软链逃逸全拒。接入 sources（增改+列目录）、tags、settings（含导入 `rejected`）、upload；`/api/fs/roots` 不再摆出根目录与主目录。测试 214 passed（+14）、e2e 22/22、`vue-tsc`+build 通过；18946 实例 curl 实测 `/etc`、`/tmp`、`/` 全 400，池内目录照常 |
| 发布 | v1.4.5（网关 + 包名变更） | ✅ 已发布（**CI 重编**：五 job 全绿，Release 六附件齐全） | 版本 1.4.5 / versionCode 10405；包名改 `com.videosorter.app`（从 1.4.1 升级需先卸载旧版、选保留数据）；**附件里的 fpk 由 CI 用开发者证书签名，`distributor/maintainer = mdjbn`**（tag 已移到 `49a95ee`，Release id 466876442）；后端 200 passed、e2e 22/22、安卓 34/34、vue-tsc 通过；真机（飞牛桌面窗口）实测播放/上传/下载 App 正常 |
| 发布 | v1.4.1（上架自查加固） | ✅ 已发布（CI 五 job 全绿，Release 六附件齐全） | 版本 1.4.1 / versionCode 10401；签名未变可覆盖升级；线上 18610 与 18942 开发实例都是 1.4.1（18942 于 2026-12-02 已停、`/tmp` 被清，需要时按 §3 重起） |
| 发布 | v1.4.0（平板适配） | ✅ 已发布（CI 五 job 全绿，Release 六附件齐全） | 版本号九处 + 两处 changelog 已改；后端 180 passed、安卓单测 34/34、网页 e2e 21/21、vue-tsc 通过；APK `10400 / 1.4.0` 签名 `476ee598…c225`；fpk 31,746,772 B 解包核对 1.4.0；平板已装 1.4.0 |
| 安卓 | 整理页单列（竖屏）组卡也能展开全部视频名（未发版） | ✅ 真机通过（Samsung SM-X810 竖屏+横屏） | 单列组卡默认 3 个 + 「展开全部（还有 N 个）」/「收起」，点击不影响勾选状态；横屏左栏仍不列文件名；单测 34/34；截图 `v140-tablet-organize-portrait-expand.png` |
| 安卓 | 整理页右栏默认只列前 5 个 + 展开全部、CTA 收窄到右栏（未发版） | ✅ 真机通过（Samsung SM-X810 横屏） | 组卡超过 5 个视频时出现「展开全部（还有 N 个）」/「收起」，展开状态按标签 id 记忆；底部 CTA 起边与右栏对齐，不再压住左栏标签组；竖屏不变；单测 34/34 |
| 安卓 | 上传下载并入设置分栏 + 整理页改左右两栏（未发版） | ✅ 真机通过（Samsung SM-X810 横屏） | 上传下载在设置右侧直接展开（分段/路径/历史/＋），不再进二级页；整理页左栏勾选标签组、右栏看目标路径与视频清单、CTA 实时联动；竖屏与手机布局未变；单测 34/34；截图 `v140-tablet-{settings-transfer,organize-columns}.png` |
| 安卓 | 横屏设置页主从分栏（未发版）：左导航 + 右详情，和网页端一致 | ✅ 真机通过（Samsung SM-X810 横屏 2560×1600） | 服务器/账号/源文件夹/标签管理/播放历史/缓存/关于 七页右侧均正常、无返回箭头；上传下载走独立全屏页；平板竖屏与手机横屏（≈392dp 高）仍是原布局；单测 34/34；产物 `videosorter-1.3.9-split-{arm64-v8a,armeabi-v7a}.apk`；截图 `v140-tablet-settings-split*.png` |
| 安卓 | 横屏平板适配（未发版）：全 App 跟随设备旋转 / 视频库多列封面网格 / 设置页两列 / 各页限宽居中 / 底部弹层限宽 | ✅ 真机通过（Samsung SM-X810，Android 16，1600×2560，340dpi） | 横屏 4 列网格、竖屏 2 列、`wm size 1080x2340 + wm density 440`（≈392dp）模拟手机仍是单列横排无回归；设置页横屏两列竖屏单列；整理/标签/传输页内容限宽 760~780dp 居中；底部弹层 560dp；单测 34/34（修掉一条只在 11-03 当天成立的日期依赖断言）；截图 `v140-tablet-*.png` |
| 后端 | 双栈监听 IPv4 + IPv6（1.3.8） | ✅ 本机通过 | `0.0.0.0` 与 `[::]` 两个 socket 并存；IPv4 回环/内网、IPv6 公网地址访问 `/api/health`、网页首页、登录接口均 200；新增 `tests/test_dual_stack.py` 5 用例 |
| fnOS | 打成 `.fpk` 应用包 | ✅ 本机通过 | `bash packaging/fnos/build.sh` → `dist/fnos/videosorter.fpk`（3.5 MB）|
| fnOS | 包内应用启动 + 生命周期脚本 | ✅ 本机通过 | 解包后模拟 `TRIM_*` 环境跑 `cmd/main start/status/stop`，`/api/health` 正常 |
| fnOS | 包内应用端到端 | ✅ 本机通过 | 用包内实例跑 `tools/e2e-web.js` → **21/21 PASS**（含真实文件移动与撤销）|
| fnOS | 应用中心里真安装 | ⚠️ 未验证 | 需要 NAS 管理员在应用中心手动安装（本机无 root）|
| 安卓 | 编译 APK | ✅ 本机通过（JDK21+Gradle8.11+SDK35） | `assembleRelease`（固定证书签名）→ `app-<abi>-release.apk`；CI 也会出 APK artifact|
| 安卓 | 单元测试（normalize/主题/解析/发现/整理摘要/缓存上限） | ✅ 本机通过 | `testDebugUnitTest` → **25/25** |
| 安卓 | 真机运行（Xiaomi M2104K10AC / Android 13 / adb 无线） | ✅ 已验证 | 登录（局域网发现）→ 上传 → 播放（直放 + HLS 转码）→ 打标签 → 整理 → 下载全链路通过；见下方「安卓真机实测」 |
| 桌面端 | Rust 代码编译（Windows 目标） | ✅ 本机通过 | `cargo check --target x86_64-pc-windows-gnu`（用 zig 充当 C 编译器/链接器）|
| 桌面端 | 链接 exe / NSIS / MSI 打包 | ✅ CI 通过 | `windows.yml`（windows-latest）→ `VideoSorter_1.0.0_x64-setup.exe` 67 MB / `.msi` 90 MB |
| 发布 | tag 触发一键出包 | ✅ 已跑通 | `v1.3.6`、`v1.3.7`、`v1.3.8` 五个 job 全绿，Release 六个附件（x86/arm fpk、arm64/armeabi APK、Windows exe/msi）|\n| 发布 | Windows 打包的 ffmpeg 下载 | ✅ 加多源回退 | gyan.dev 偶发 503 会卡死整个 job，`windows.yml` 现在按 gyan.dev → GyanD/codexffmpeg → BtbN 顺序重试，每个源 3 次并校验体积 |

## 三、本机如何验证 Windows 目标的 Rust 代码（无 gcc/mingw 的情况）

机器上没有 gcc、没有 mingw，直接 `cargo build` 会在 proc-macro 链接阶段报 `linker cc not found`。
用 zig 既当 C 编译器又当链接器即可跑通 `cargo check`（不做最终链接，够验证代码正确性）：

```bash
# 1) 取 zig（自带 glibc/mingw 头文件与 lld）
curl -LO https://ziglang.org/download/0.13.0/zig-linux-x86_64-0.13.0.tar.xz && tar xf zig-linux-x86_64-0.13.0.tar.xz

# 2) 让 rustc 找得到 cc / c++ / ar
mkdir -p /tmp/tc/bin
printf '#!/bin/sh\nexec %s cc "$@"\n'  "$PWD/zig-linux-x86_64-0.13.0/zig" > /tmp/tc/bin/cc
printf '#!/bin/sh\nexec %s c++ "$@"\n' "$PWD/zig-linux-x86_64-0.13.0/zig" > /tmp/tc/bin/c++
printf '#!/bin/sh\nexec %s ar "$@"\n'  "$PWD/zig-linux-x86_64-0.13.0/zig" > /tmp/tc/bin/ar
chmod +x /tmp/tc/bin/*

# 3) 交叉目标 C 编译器（zig 的 triple 写法，cc-rs 会传 --target=x86_64-pc-windows-gnu，需要转换）
#    另需 windres 与 dlltool 的替身：见仓库 tools/zig-cross/README.md
export PATH=/tmp/tc/bin:$PATH
export CC_x86_64_pc_windows_gnu=/tmp/tc/bin/zigcc.py
export AR_x86_64_pc_windows_gnu=/tmp/tc/bin/ar
cd src-tauri && cargo check --target x86_64-pc-windows-gnu
```

`cargo check` 阶段需要 `src-tauri/binaries/` 里至少有一个文件（Tauri 的 `bundle.resources` 校验），
可以先放个占位文件，CI 里则由 PyInstaller 产物填充。

### 安卓真机实测（2026-10-26）

设备：`M2104K10AC`（chopin，Xiaomi，Android 13 / SDK 33，1080×2400），服务端是 fnOS 上的 `.fpk` 实例（`:8610`）。
跑通链路：UDP 局域网发现 → 登录 → 手机上传（`/api/upload`）→ 播放列表 → 直放 mp4 / HLS 转码 mkv（`.mkv` 需 ffmpeg 切片）→
播放页打标签 → 整理页执行移动（文件真的进了 `uploads/<标签>/`）→ 列表长按「下载到手机」（DownloadManager + Bearer）→ 三档主题切换。

真机上发现并修掉的问题（都是后端早就对了、手机端自己写错的地方）：

| # | 现象 | 原因 | 修法 |
| --- | --- | --- | --- |
| 1 | 登录提示「连不上服务器」 | `ping()` 把 `/api/health` 反序列化成 `Map<String,String>`，里面是 bool/数字 | 改成解析 `JsonObject` 判 `ok` |
| 2 | 列表页整页崩 | 后端无播放历史时 `position` 是 `null`，模型声明成非空 `Double` | `Double? = null` |
| 3 | 播放报 `ERROR_CODE_IO_BAD_HTTP_STATUS` | ExoPlayer 请求 `/raw` 没带令牌（401） | `DefaultHttpDataSource.Factory().setDefaultRequestProperties(headers)` + `DefaultMediaSourceFactory` |
| 4 | 整理页提示「接口不存在」 | `preview()` 写成 GET，服务端是 POST | 改 POST |
| 5 | 设置页「扫描源文件夹」报错 | `scan()` 同样 GET vs POST | 改 POST |
| 6 | 列表行没有文件名 | 后端字段叫 `filename`，模型字段叫 `name` 又没加 `@SerialName` | 加 `@SerialName("filename")` |
| 7 | 列表缩略图全空白 | Coil 的 OkHttpClient 不带 `Authorization` → `/thumb` 401 | `MainActivity` 里给 Coil 装带拦截器的 ImageLoader（token 实时读） |
| 8 | 356 KB 显示成「0 MB」 | 体积格式化只做了 MB 一档 | 抽出 `sizeText()`（B/KB/MB） |
| 9 | 设置页版本写死 `v0.1.0` | 硬编码字符串 | `BuildConfig.VERSION_NAME` + `buildFeatures.buildConfig = true` |
| 10 | 播放页空态与「加载中…」同时出现 | 两个分支没互斥 | 统一 `noteText` 互斥渲染 |
| 11 | mkv 首次播放偶发失败 | 没等 HLS 切片就绪就交给 ExoPlayer | 轮询 `/hlsstatus` + 「首次播放需转码处理 · N%」提示 |
| 12 | 播完轻点没反应 | `play()` 在 `STATE_ENDED` 下无效 | 先 `seekTo(0)` 再 `play()` |

**安卓端已知限制**：用固定正式证书签 `assembleRelease`（未开混淆）；`@zseven-w/dsh-android` 插件在本机会话里仍认不出 adb（其 `AdbToolchain` 在插件启动时就缓存了解析结果，需重启宿主服务），调试全程用原始 `adb` 命令。

### 安卓真机实测（2026-10-30，1.3.6）

设备同上（`M2104K10AC` / Android 13），服务端换成自建 18941 实例（数据 `/tmp/vs-and-data`）。
覆盖安装 `adb install -r videosorter-1.3.6-arm64-v8a.apk` → `versionCode=10306 / versionName=1.3.6`，
`firstInstallTime` 保持 2026-10-29 不变，证明固定证书的覆盖升级链路正常。

| 场景 | 结果 |
| --- | --- |
| 设置 → 缓存与储存 → 本机播放缓存 | 新增卡片，显示「已用 X MB / 上限 Y」；「缓存上限」弹窗五档 256MB/512MB/1GB/2GB/4GB |
| 改缓存上限 → 2 GB | toast「已保存，重新进入播放页后生效」，卡片显示「2 GB · 越滑越顺，但会占手机空间」；`run-as … cat shared_prefs/vs_session.xml` → `media_cache_mb="2048"`；进播放页再回来两处都稳定 2 GB |
| 整理 → 目标目录不可写 | 红块「1 个被跳过：目标目录不可写」+ 常见原因说明 + 「知道了」 |
| 整理 → 整批失败 | 红块「上次整理失败」+ 后端 detail 原文 |
| 上架整改 1.4.10 | 新装 0 标签、选择器只列存储池、上一级可回、首次引导 | ✅ 本机通过 | pytest 219 passed、vue-tsc/build、puppeteer 实测 5 项 |
| 上架整改 1.4.11 | 目录选择器接飞牛系统选择器（选择即授权）、引导序号居中 | ✅ 本机通过 | preflight --fast 全绿（pytest 219 passed）、puppeteer 实测选择器入口与上一级、待真机验证授权后能否浏览用户目录 |
| 上架整改 1.4.12 | 网页（浏览器直连）里也能用飞牛文件选择器：弹窗授权 + 站内回跳页 + postMessage/localStorage 双通道；授权根处「上一级」禁用并说明 | ✅ 本机通过 | preflight --fast 全绿（pytest 219 passed）、puppeteer 实测按钮/弹窗 URL/回跳页 relay/授权根钳制；待真机在浏览器里走完一次授权 |
| 上架整改 1.4.13 | 按 fnos-developer 技能规范审查：图标 64×64、生命周期脚本不写死路径、status 退出码 0/3、选择器 sidebarGroup、目录浏览「刷新」 | ✅ 本机通过 | 技能自带 validate_fnos_project.py 只剩 1 条 LOW（video/render 组必要）；preflight --fast 全绿（pytest 219 passed）；未做 ACL 复核（trim.file.userAcl）与语义路径（trim.file.path），待决策 |
| 上架整改 1.4.14 | 文件接口按飞牛用户 UID 复核 ACL（`trim.file.checkUserACL`） | ✅ 本机通过 | 新增 `server/videosorter/fnos_acl.py`（unix socket `trim_open_gateway_apiscope.socket` + `TRIM_API_TOKEN`，UID 只认网关注入的 `X-Trim-Userid` 且必须来自 socket 连接）；接入 fs/list、sources 增改、tags 目录、upload、videos/raw、organize/execute；`config/resource` 加 `trim.file.userAcl`；新增 17 项测试，全量 pytest **236 passed**；fpk `31,801,750 B` sha256 `889e9a6a…c89d6b`（1.4.14，已签名、scope 已含 userAcl）。NAS 端 dry-run 因 OAuth token 过期未跑，待用户在应用中心装 1.4.14 验证 |
| 整理 → 部分成功 | 「整理 2 个 → 旅行 / 美食」+「撤销」；红块「1 个被跳过」；待整理剩 1 个 |
| 启动 / 播放 / 连通性 | 1.3.6 App 连 1.3.6 后端正常播放，关于页显示 v1.3.6 |

### 安卓真机实测（2026-10-31，1.3.7）

覆盖安装 `adb install -r videosorter-1.3.7-arm64-v8a.apk` → `versionCode=10307 / versionName=1.3.7`，
`firstInstallTime` 仍为 2026-10-29，固定证书覆盖升级链路正常。

| 场景 | 结果 |
| --- | --- |
| 视频库滚动位置 | 造 12 个测试视频（共 17 个）滚到底 → 切播放页 → 切回，位置完整保留 |
| 播放页点标签 | 抓点击瞬间（`input tap … &` + `sleep 0.09` + `screencap`），标签纯色填充、无灰斑水波 |
| 标签排序按钮 | 每张卡右侧 `扫描 \| ↑ \| ↓`；连点 12 次 **12/12 生效**；release 包再连点 8 次 **8/8 生效**；1.3.7 release 包连点 6 次 **6/6 生效**；首行 ↑ / 末行 ↓ 禁用无反应；点卡片正文仍打开「编辑标签」 |
| 播放页全屏 | 点右下角按钮 → 屏幕从 1080×2400 变 2400×1080，状态栏/导航栏/底栏/标题/标签/进度条全部淡出，只留视频 + 退出按钮；点退出或按返回键回到竖屏且 UI 复原 |
| 全屏手势 | 全屏下上下滑切视频、轻点唤出/收起控件、双击快进都正常；横屏控件有渐变垫底，可读 |
| 全屏暂停 | 暂停时自动显示标题、标签胶囊、进度条与右侧按钮组（播放中轻点也能唤出） |

排序按钮走过一段弯路：先做「长按/握把拖动」，连续三版都没能稳定（根因是手势要和 `LazyColumn` 抢事件），
最后按用户要求改成按钮。完整复盘见 `docs/HANDOFF.md` §8.24–§8.27。

### 平台差异：只读目录预检用例在 Windows 跳过（2026-10-30）

`server/tests/test_paths_writable.py` 里 9 个用例靠 `chmod 0o555` 制造不可写目录来断言预检。
这在 POSIX 上成立，Windows 上不成立（chmod 只切只读位、`os.access(W_OK)` 照旧为真），
所以它们挂 `@pytest.mark.skipif(os.name == "nt")`，Windows 上只跑两条不打 chmod 的回归用例
（`effective_ids` 抛 `NotImplementedError` 时仍判可写 / 仍判只读）。

同一次发版还修了一个真 bug：`organizer._writable_reason()` 把两次 `os.access` 包在同一个 `try` 里，
Windows 上 `effective_ids=True` 抛异常后连普通判定也没跑到，导致**所有可写目录都被判成不可写**。
改完 CI 的 windows job 才转绿。详见 `docs/HANDOFF.md` §8.20。

## 四、接下来还需要什么

1. ✅ 仓库已开源：<https://github.com/mdjbn/video-sorter>，`v1.0.0` 已发布全部安装包。
2. **手机真机**：`adb install app-arm64-v8a-release.apk`，验证局域网发现、上下滑播放、上传下载（Media3 在真机上的行为）。
3. **fnOS 应用中心**：用管理员在应用中心手动安装 `videosorter.fpk`，验证图标、启动/停止、授权目录。
4. **Windows 桌面端**：装 NSIS 包，验证 sidecar 起服务、WebView2 加载、退出时子进程被回收。

## 五、fnOS 应用包

`packaging/fnos/` 是可直接安装到 fnOS 应用中心的应用工程，
`bash packaging/fnos/build.sh` 出 `dist/fnos/videosorter.fpk`；安装后桌面出现「视频整理」图标，
服务跑在 8610（专用应用用户，非 root），数据在 `/var/apps/videosorter/var`，
手机上传落到共享目录 `videosorter/uploads`。细节与排错见 `docs/build.md` 第 8 节。

包内 payload = `videosorter/`（后端源码）+ `vendor/`（FastAPI/uvicorn 等依赖，pip --target 装好）
+ `webdist/`（网页端构建产物），运行时用 fnOS 自带的 `python3`（3.11）启动，不需要 Docker、不需要联网装依赖。

## 六、CI 与发布

| 工作流 | 触发 | 内容 | 最近状态 |
|---|---|---|---|
| `backend.yml` | push main / PR | `pytest`（**200 项**） | ✅ |
| `web.yml` | push main | `vue-tsc` + `vite build` | ✅ |
| `e2e.yml` | push main / PR | 起服务 + Puppeteer 真实浏览器 **22 项**断言 | ✅ |
| `android.yml` | push main（android/**）/ 手动 | 单测 + `assembleRelease`（签名校验）→ APK artifact | ✅ |
| `windows.yml` | 手动 / 由 Release 调用 | PyInstaller sidecar + Tauri 打包 → NSIS/MSI | ✅ |
| `fnos.yml` | 手动 / 由 Release 调用 | `fnpack build` → `.fpk`（**从 secrets 还原开发者证书并签名**，产物校验 `META-INF/signature.json`） | ✅ |
| `release.yml` | tag `v*` | 汇总上面全部产物发 Release | ✅ |

### 本地工具与自检（2026-12-03）

| 项 | 位置 | 说明 |
|---|---|---|
| 安卓工具链 | `~/.cache/android-build/` | JDK21 / Gradle 8.11.1 / SDK / 依赖缓存 / 构建源码；`/tmp` 清了不丢 |
| fnpack | `~/.cache/fnpack/fnpack`（1.3.3） | 另留 `fnpack-1.2.3` 供预检模拟 CI |
| puppeteer | `~/.cache/e2e/node_modules`（23.11.1 + Chrome 131） | `tools/e2e-web.sh` 用 |
| 发版自检 | `tools/preflight.sh` | 版本号九处 / `vue-tsc`+构建 / 后端全量（隐藏 `web/dist`）/ 老 fnpack 打包冒烟 / E2E；`--fast` 跳过后两项 |
| 安卓出包 | `tools/build-apks.sh` | 安卓源码与版本号都没变时**跳过编译**（0.03s），`--force` 强制 |

发布操作见 [release.md](release.md)。
