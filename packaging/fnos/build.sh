#!/usr/bin/env bash
# 打 fnOS 应用包（.fpk）
#
# 用法： bash packaging/fnos/build.sh [输出目录]
#       VS_ARCH=x86|arm 选择目标架构（默认 x86）；arm 会用 aarch64 wheel 组装依赖
# 依赖： fnpack **1.3.3+**（https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64；1.3.3 起支持打包时签名）、
#       python3、npm（首次构建网页端时）
#
# 签名（上架应用中心必须）：
#   1. 一次性生成密钥与证书请求（已生成在 packaging/fnos/signing/，私钥别外传、别入库）
#   2. 把 developer.csr 传到飞牛开发者后台 → 签发 → 下载 developer.crt
#   3. 放进 packaging/fnos/signing/developer.crt，本脚本会自动带上 --key/--cert 签名
#   没有 crt 时自动退回 --nosign（仅供本机调试，不能提交审核）；想强制不签：VS_NOSIGN=1
#
# 产物： dist/fnos/videosorter_<version>_x86.fpk
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
OUT="${1:-$ROOT/dist/fnos}"
WORK="${VS_FNOS_WORK:-/tmp/vs-fnos-build}"
PROJ="$WORK/videosorter"
# fnpack 位置：优先持久目录里的 1.3.3（支持签名），其次 /tmp 下的旧位置
if [ -z "${FNPACK:-}" ]; then
  for c in "$HOME/.cache/fnpack/fnpack" "/tmp/fnpk/fnpack133" "/tmp/fnpk/fnpack"; do
    if [ -x "$c" ]; then FNPACK="$c"; break; fi
  done
fi
FNPACK="${FNPACK:-fnpack}"
SIGN_DIR="$HERE/signing"
SIGN_KEY="$SIGN_DIR/developer.key"
SIGN_CRT="$SIGN_DIR/developer.crt"
ARCH="${VS_ARCH:-x86}"
case "$ARCH" in
  x86|arm|all) ;;
  *) printf '\033[1;31mERROR:\033[0m VS_ARCH 只能是 x86 / arm / all，收到：%s\n' "$ARCH" >&2; exit 1 ;;
esac

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mERROR:\033[0m %s\n' "$*" >&2; exit 1; }

[ -x "$FNPACK" ] || die "找不到 fnpack：$FNPACK（可从 https://static2.fnnas.com/fnpack/fnpack-1.3.3-linux-amd64 下载）"

say "1/6 生成图标"
python3 "$ROOT/packaging/gen-fnos-icons.py" >/dev/null

say "2/6 准备网页端 dist"
if [ ! -f "$ROOT/web/dist/index.html" ]; then
  command -v npm >/dev/null 2>&1 || die "web/dist 不存在且没有 npm，请先构建网页端"
  ( cd "$ROOT/web" && { [ -d node_modules ] || npm install; } && npm run build )
fi

say "3/6 组装 fnOS 工程到 $PROJ"
rm -rf "$PROJ"
mkdir -p "$PROJ"
cp -a "$HERE/project/." "$PROJ/"
# 目标架构（x86 / arm / all）
python3 - "$PROJ/manifest" "$ARCH" <<'PYEOF'
import re, sys, pathlib
p = pathlib.Path(sys.argv[1]); arch = sys.argv[2]
s = p.read_text(encoding="utf-8")
s = re.sub(r"^platform\s*=.*$", f"platform                   = {arch}", s, flags=re.M)
p.write_text(s, encoding="utf-8")
print(f"    平台：{arch}")
PYEOF
mkdir -p "$PROJ/app/videosorter" "$PROJ/app/vendor" "$PROJ/app/webdist" "$PROJ/app/tools"

# 后端源码（不含 __pycache__ / 测试 / 开发依赖）
cp -a "$ROOT/server/videosorter/." "$PROJ/app/videosorter/"
find "$PROJ/app/videosorter" -type d -name '__pycache__' -prune -exec rm -rf {} +
find "$PROJ/app/videosorter" -type d -name 'tests' -prune -exec rm -rf {} + 2>/dev/null || true
find "$PROJ/app/videosorter" -name '*.pyc' -delete
cp -a "$ROOT/web/dist/." "$PROJ/app/webdist/"

# 手机 App 安装包（网页端「下载 App」按钮直接从这里取；没有就跳过，界面会退回 GitHub Releases）
mkdir -p "$PROJ/app/apk"
shopt -s nullglob
for f in "$ROOT"/dist/android/videosorter-*.apk; do
  cp -a "$f" "$PROJ/app/apk/"
  say "    打包 APK：$(basename "$f")"
done
shopt -u nullglob
cat > "$PROJ/app/tools/README.md" <<'EOF'
把 ffmpeg / ffprobe 放到这里即可让「视频整理」优先使用自带的二进制；
不放也能用，会自动回退到系统 PATH 里的 ffmpeg（fnOS 自带）。
EOF

say "4/6 安装 Python 运行时依赖到 app/vendor（$ARCH）"
# 先清空：pip --target 遇到「已满足版本」不会覆盖，旧的半套依赖会留下来和新包混在一起
# （2026-12-04 fastapi 0.165.1 配着老 opentelemetry-api，装到 NAS 上每个请求都 500）。
rm -rf "$PROJ/app/vendor"
mkdir -p "$PROJ/app/vendor"
PY="${VS_PYTHON:-$ROOT/server/.venv/bin/python}"
[ -x "$PY" ] || PY="$(command -v python3)"
if [ "$ARCH" = "arm" ]; then
  # 交叉打包：为本机 x86 下载 aarch64 wheel 再解包（pydantic-core 等是编译好的 .so，必须架构匹配）
  WHEELS="$(mktemp -d)"
  trap 'rm -rf "$WHEELS"' EXIT
  "$PY" -m pip download --quiet --disable-pip-version-check --no-cache-dir \
    --dest "$WHEELS" --only-binary=:all: \
    --platform manylinux2014_aarch64 --implementation cp --python-version 3.11 --abi cp311 \
    -r "$ROOT/server/requirements.txt"
  for w in "$WHEELS"/*.whl; do
    "$PY" - "$w" "$PROJ/app/vendor" <<'PYEOF'
import sys, zipfile
whl, dest = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(whl) as z:
    z.extractall(dest)
PYEOF
  done
else
  "$PY" -m pip install --quiet --disable-pip-version-check --no-cache-dir \
    --target "$PROJ/app/vendor" -r "$ROOT/server/requirements.txt"
fi

# 依赖自检：arm 是交叉下载 aarch64 wheel，PyPI 抖动时 pip 可能解析出一套**老版本**
# （2026-12-04 就出现过 pydantic 1.10.27 + fastapi 0.125 的组合，装到 NAS 上直接起不来），
# 而打包本身不报错，所以这里显式拦住：pydantic 必须是 2.x 且有 pydantic_core。
if ! ls "$PROJ/app/vendor"/pydantic-2.*.dist-info >/dev/null 2>&1 || [ ! -d "$PROJ/app/vendor/pydantic_core" ]; then
  echo "    依赖解析结果不对：$(ls "$PROJ/app/vendor" | grep -i '^pydantic' | tr '\n' ' ')" >&2
  die "app/vendor 里的 pydantic 不是 2.x（多半是网络抖动导致 pip 选到了老版本），请重跑本脚本"
fi
say "    依赖自检通过：$(ls "$PROJ/app/vendor" | grep -E '^pydantic-|^fastapi-' | tr '\n' ' ')"

# 冒烟自检：用打好的 vendor 真起一次服务，确认 /api/health 200。
# 只做 x86（arm 包里的 .so 在 x86 上跑不了）；这一步能挡住「依赖能 import、一请求就炸」的情况。
if [ "$ARCH" != "arm" ]; then
  # 端口要现挑一个空闲的：写死端口会被上一次失败的冒烟进程占住，症状是
  # "Address already in use" → 健康检查永远失败 → 误判成依赖有问题。
  pick_free_port() {
    local p
    for p in $(seq 18990 19050); do
      if ! (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null; then printf '%s' "$p"; return 0; fi
    done
    printf '%s' 19060
  }
  SMOKE_PORT="${VS_SMOKE_PORT:-$(pick_free_port)}"
  SMOKE_DIR="$(mktemp -d)"
  ( cd "$PROJ/app" && PYTHONPATH="$PROJ/app:$PROJ/app/vendor" "$PY" -m videosorter \
      --host 127.0.0.1 --port "$SMOKE_PORT" --data-dir "$SMOKE_DIR/data" \
      --web-dir "$PROJ/app/webdist" > "$SMOKE_DIR/run.log" 2>&1 & echo $! > "$SMOKE_DIR/pid" )
  SMOKE_OK=0
  for _ in $(seq 1 40); do
    if curl -fsS "http://127.0.0.1:$SMOKE_PORT/api/health" >/dev/null 2>&1; then SMOKE_OK=1; break; fi
    sleep 0.5
  done
  kill "$(cat "$SMOKE_DIR/pid" 2>/dev/null)" 2>/dev/null || true
  sleep 0.3
  if [ "$SMOKE_OK" != 1 ] && grep -q "Address already in use" "$SMOKE_DIR/run.log" 2>/dev/null; then
    echo "    端口 $SMOKE_PORT 被占用，换一个端口重试一次" >&2
    kill "$(cat "$SMOKE_DIR/pid" 2>/dev/null)" 2>/dev/null || true
    SMOKE_PORT="$(pick_free_port)"
    ( cd "$PROJ/app" && PYTHONPATH="$PROJ/app:$PROJ/app/vendor" "$PY" -m videosorter \
        --host 127.0.0.1 --port "$SMOKE_PORT" --data-dir "$SMOKE_DIR/data" \
        --web-dir "$PROJ/app/webdist" > "$SMOKE_DIR/run.log" 2>&1 & echo $! > "$SMOKE_DIR/pid" )
    for _ in $(seq 1 40); do
      if curl -fsS "http://127.0.0.1:$SMOKE_PORT/api/health" >/dev/null 2>&1; then SMOKE_OK=1; break; fi
      sleep 0.5
    done
    kill "$(cat "$SMOKE_DIR/pid" 2>/dev/null)" 2>/dev/null || true
    sleep 0.3
  fi
  if [ "$SMOKE_OK" != 1 ]; then
    echo "    ---- 冒烟日志（最后 30 行）----" >&2
    tail -30 "$SMOKE_DIR/run.log" >&2 || true
    rm -rf "$SMOKE_DIR"
    die "冒烟自检失败：用 app/vendor 起不来或 /api/health 不是 200（见上面的日志）"
  fi
  rm -rf "$SMOKE_DIR"
  say "    冒烟自检通过：vendor 能启动，/api/health 200"
fi

# 去掉第三方依赖里的字节码缓存，减小体积
find "$PROJ/app/vendor" -type d -name "__pycache__" -prune -exec rm -rf {} + 2>/dev/null || true
find "$PROJ/app/vendor" -name "*.pyc" -delete 2>/dev/null || true

say "5/6 规范化文件权限（NAS 卷上的权限不可靠）"
chmod -R u+rwX "$PROJ"
find "$PROJ" -type d -exec chmod 755 {} +
find "$PROJ" -type f -exec chmod 644 {} +
chmod 755 "$PROJ"/cmd/* 2>/dev/null || true
find "$PROJ/app/vendor" -type f \( -name '*.so' -o -name '*.so.*' \) -exec chmod 755 {} + 2>/dev/null || true

say "6/6 fnpack build"
mkdir -p "$OUT"
cd "$PROJ"
SIGN_ARGS=()
# fnpack 1.3.3 起才有 --nosign / --key / --cert；1.2.3 只认 --directory，
# 传不认识的参数会直接 "unknown flag" 退出（CI 就是这么挂的），所以先探测一下。
NOSIGN_SUPPORTED=0
if "$FNPACK" build --help 2>&1 | grep -q -- "--nosign"; then
  NOSIGN_SUPPORTED=1
fi
if [ "${VS_NOSIGN:-0}" = "1" ]; then
  say "   跳过签名（VS_NOSIGN=1）—— 只能自己装，不能提交审核"
  [ "$NOSIGN_SUPPORTED" = "1" ] && SIGN_ARGS=(--nosign)
elif [ -f "$SIGN_CRT" ] && [ -f "$SIGN_KEY" ]; then
  if [ "$NOSIGN_SUPPORTED" = "1" ]; then
    say "   用 packaging/fnos/signing/developer.{key,crt} 签名"
    SIGN_ARGS=(--key "$SIGN_KEY" --cert "$SIGN_CRT")
  else
    die "当前 fnpack 不支持签名（需要 1.3.3+），要么换 fnpack，要么 VS_NOSIGN=1 打不签名的包"
  fi
else
  say "   ⚠ 没找到 developer.crt，先打不签名的包（本机可装，但应用中心不收）"
  say "     签名步骤见本脚本开头注释"
  [ "$NOSIGN_SUPPORTED" = "1" ] && SIGN_ARGS=(--nosign)
fi
"$FNPACK" build --directory "$PROJ" ${SIGN_ARGS[@]+"${SIGN_ARGS[@]}"} | tail -5
PKG="$(ls -1 "$PROJ"/*.fpk 2>/dev/null | head -1)"
[ -n "${PKG:-}" ] || die "fnpack 没有产出 .fpk，检查上面的输出"
VER="$(VS_ROOT="$ROOT" "$PY" - <<'PYEOF'
import os, re, pathlib
s = pathlib.Path(os.environ["VS_ROOT"], "server/videosorter/__init__.py").read_text(encoding="utf-8")
print(re.search(r'__version__\s*=\s*"([^"]+)"', s).group(1))
PYEOF
)"
NAME="videosorter-${VER}-${ARCH}.fpk"
cp -f "$PKG" "$OUT/$NAME"
chmod 644 "$OUT/$NAME"
say "完成： $OUT/$NAME  ($(du -h "$OUT/$NAME" | cut -f1))"
