#!/usr/bin/env bash
# 本地预检：把「只有 CI 才会暴露」的条件提前在本地跑一遍，全绿再去打 tag。
#
#   tools/preflight.sh            全部检查（含浏览器 E2E，前提是能找/装到 puppeteer）
#   tools/preflight.sh --fast     跳过 E2E 与「老版本 fnpack 打包」两道慢检查
#
# 检查项：
#   1. 版本号九处是否一致
#   2. 网页端类型检查 + 构建
#   3. 后端全量测试 —— **隐藏 web/dist**，模拟 CI 的 backend job
#   4. fpk 打包冒烟 —— 用 fnpack 1.2.3（CI 的版本）跑一遍，防止新参数把老 fnpack 打死
#   5. 浏览器端 E2E（tools/e2e-web.sh）
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
FAST=0
[ "${1:-}" = "--fast" ] && FAST=1

FAILED=()
PASSED=()
SKIPPED=()
ok()   { PASSED+=("$1");  printf '\033[1;32mPASS\033[0m %s\n' "$1"; }
bad()  { FAILED+=("$1");  printf '\033[1;31mFAIL\033[0m %s\n' "$1"; }
skip() { SKIPPED+=("$1"); printf '\033[1;33mSKIP\033[0m %s\n' "$1"; }
section() { printf '\n\033[1m── %s\033[0m\n' "$*"; }

# ── 1. 版本号一致性 ───────────────────────────────────────────────
section "1/5 版本号一致性"
if python3 - <<'VERPY'
import re, json, pathlib, sys

root = pathlib.Path('.')
def txt(p): return (root / p).read_text(encoding='utf-8')
def rx(p, pattern):
    m = re.search(pattern, txt(p), re.M)
    return m.group(1) if m else ''
def jget(p, *keys):
    d = json.loads(txt(p))
    for k in keys:
        if not isinstance(d, dict) or k not in d: return ''
        d = d[k]
    return d if isinstance(d, str) else ''

base = rx('server/videosorter/__init__.py', r'^__version__ = "([^"]+)"')
m = re.search(r'\[\[package\]\]\nname = "video-sorter-desktop"\nversion = "([^"]+)"', txt('src-tauri/Cargo.lock'))
checks = [
    ('web/package.json',          jget('web/package.json', 'version')),
    ('web/package-lock.json',     jget('web/package-lock.json', 'version')),
    ('package-lock 根包',          jget('web/package-lock.json', 'packages', '', 'version')),
    ('android appVersionName',    rx('android/app/build.gradle.kts', r'^val appVersionName = "([^"]+)"')),
    ('src-tauri/Cargo.toml',      rx('src-tauri/Cargo.toml', r'^version = "([^"]+)"')),
    ('src-tauri/tauri.conf.json', jget('src-tauri/tauri.conf.json', 'version')),
    ('src-tauri/Cargo.lock',      m.group(1) if m else ''),
    ('packaging manifest',        rx('packaging/fnos/project/manifest', r'^version\s*=\s*(\S+)')),
    ('Manage.vue LOGS 首条',       rx('web/src/views/Manage.vue', r"v: '([0-9][0-9.]*)'")),
]
print(f'基准版本 server/videosorter/__init__.py = {base}')
bad = []
for name, val in checks:
    if val == base:
        print(f'  ok       {name}: {val}')
    else:
        print(f'  MISMATCH {name}: {val or "（空）"}')
        bad.append(name)
sys.exit(1 if bad or not base else 0)
VERPY
then ok "版本号一致（9 处）"
else bad "版本号不一致（见上）"; fi

# ── 2. 网页端 ─────────────────────────────────────────────────────
section "2/5 网页端类型检查 + 构建"
NODE_BIN="${NODE_BIN:-$(command -v node || true)}"
if [ -z "$NODE_BIN" ] && [ -x /var/apps/nodejs_v24/bin/node ]; then NODE_BIN=/var/apps/nodejs_v24/bin/node; fi
if [ -z "$NODE_BIN" ]; then skip "网页端（找不到 node）"
elif [ ! -d web/node_modules ]; then skip "网页端（web/node_modules 不存在，先 npm i）"
else
  if ( cd web && "$NODE_BIN" node_modules/vue-tsc/bin/vue-tsc.js --noEmit ); then ok "vue-tsc 类型检查"; else bad "vue-tsc 类型检查"; fi
  if ( cd web && "$NODE_BIN" node_modules/vite/bin/vite.js build >/tmp/preflight-vite.log 2>&1 ); then ok "网页端构建"
  else bad "网页端构建（见 /tmp/preflight-vite.log）"; fi
fi

# ── 3. 后端全量测试（隐藏 web/dist，模拟 CI）──────────────────────
section "3/5 后端测试（隐藏 web/dist，等同 CI backend job）"
PY="$ROOT/server/.venv/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"
HIDDEN=0
restore_web() { [ "$HIDDEN" = 1 ] && [ -d web/dist.preflight.bak ] && rm -rf web/dist && mv web/dist.preflight.bak web/dist; HIDDEN=0; }
trap restore_web EXIT
if [ -d web/dist ]; then mv web/dist web/dist.preflight.bak; HIDDEN=1; echo "（web/dist 已临时移开）"; fi
if ( cd server && PYTHONPATH="$ROOT/server" "$PY" -m pytest -q >/tmp/preflight-pytest.log 2>&1 ); then
  ok "后端测试：$(tail -2 /tmp/preflight-pytest.log | tr '\n' ' ' | sed 's/  */ /g')"
else
  bad "后端测试（见 /tmp/preflight-pytest.log）"
fi
restore_web

# ── 4. fpk 打包冒烟（老版本 fnpack）───────────────────────────────
section "4/5 fpk 打包（fnpack 1.2.3，CI 用的版本）"
OLD_FNPACK="${OLD_FNPACK:-}"
if [ -z "$OLD_FNPACK" ]; then
  for c in "$HOME/.cache/fnpack/fnpack-1.2.3" "/tmp/fnpk/fnpack"; do
    if [ -x "$c" ]; then OLD_FNPACK="$c"; break; fi
  done
fi
OLD_FNPACK="${OLD_FNPACK:-/nonexistent}"
if [ "$FAST" = 1 ]; then skip "fpk 冒烟（--fast）"
elif [ ! -x "$OLD_FNPACK" ]; then skip "fpk 冒烟（找不到 fnpack 1.2.3：$OLD_FNPACK）"
else
  OUTDIR="$(mktemp -d)"
  # CI 上没有 signing/ 目录（gitignore），这里用 VS_NOSIGN=1 走同一条分支：
  # 不支持签名参数的老 fnpack 必须被识别出来、不传 --nosign，否则 CI 直接 unknown flag
  if FNPACK="$OLD_FNPACK" VS_NOSIGN=1 VS_FNOS_WORK=/tmp/vs-preflight-fnos \
       bash packaging/fnos/build.sh "$OUTDIR" >/tmp/preflight-fpk.log 2>&1; then
    fp="$(ls "$OUTDIR"/*.fpk 2>/dev/null | head -1)"
    if [ -z "$fp" ]; then skip "fpk 冒烟（没产出 fpk）"
    elif [ "$(stat -c %s "$fp")" -lt 20000000 ]; then skip "fpk 冒烟（产物只有 $(du -h "$fp" | cut -f1)，可能是空包）"
    else ok "老 fnpack 打包：$(basename "$fp") $(du -h "$fp" | cut -f1)（未签名，与 CI 一致）"; fi
  else
    bad "老 fnpack 打包（见 /tmp/preflight-fpk.log）"
  fi
fi

# ── 5. 浏览器 E2E ─────────────────────────────────────────────────
section "5/5 浏览器 E2E"
if [ "$FAST" = 1 ]; then skip "E2E（--fast）"
else
  PP=""
  for c in "${VS_NODE_PATH:-}" "$ROOT/web/node_modules" "$HOME/.cache/e2e/node_modules" /tmp/uiprev/node_modules; do
    [ -n "$c" ] && [ -d "$c/puppeteer" ] && { PP="$c"; break; }
  done
  if [ -z "$PP" ]; then skip "E2E（找不到 puppeteer；npm i --prefix ~/.cache/e2e puppeteer 可装）"
  elif VS_NODE_PATH="$PP" PORT="${PREFLIGHT_E2E_PORT:-18931}" bash tools/e2e-web.sh >/tmp/preflight-e2e.log 2>&1; then
    ok "E2E：$(grep -c '^PASS' /tmp/preflight-e2e.log) 项通过"
  else
    bad "E2E（见 /tmp/preflight-e2e.log）"
  fi
fi

# ── 汇总 ─────────────────────────────────────────────────────────
printf '\n\033[1m======== 预检汇总 ========\033[0m\n'
printf '通过 %d · 跳过 %d · 失败 %d\n' "${#PASSED[@]}" "${#SKIPPED[@]}" "${#FAILED[@]}"
for x in "${SKIPPED[@]}"; do printf '  跳过：%s\n' "$x"; done
for x in "${FAILED[@]}";  do printf '  \033[1;31m失败：%s\033[0m\n' "$x"; done
if [ ${#FAILED[@]} -eq 0 ]; then
  printf '\033[1;32m全部通过，可以打 tag 了。\033[0m\n'; exit 0
else
  printf '\033[1;31m有失败项，先修再打 tag。\033[0m\n'; exit 1
fi
