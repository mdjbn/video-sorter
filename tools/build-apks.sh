#!/usr/bin/env bash
# 编译安卓 release APK 并放进 dist/android/
#
#   tools/build-apks.sh           安卓源码没改动且当前版本已出过包时直接跳过
#   tools/build-apks.sh --force   强制重新编译
#
# 判断依据：android/ 目录内容哈希 + android/app/build.gradle.kts 里的 appVersionName，
# 两者都与上次编译时一致、且 dist/android 里两个架构的 APK 都在，就不再调用 Gradle。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_HOME="${ANDROID_BUILD_HOME:-$HOME/.cache/android-build}"
FORCE=0
[ "${1:-}" = "--force" ] && FORCE=1

version="$(sed -nE 's/^val appVersionName = "([^"]+)".*/\1/p' "$ROOT/android/app/build.gradle.kts" | head -1)"
[ -n "$version" ] || { echo "读不到 appVersionName" >&2; exit 2; }

tree_hash() {
  cd "$ROOT"
  find android -type f \
      -not -path '*/build/*' -not -path '*/.gradle/*' \
      -not -name 'local.properties' -not -name '*.hprof' \
      -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1
}

STAMP="$ROOT/dist/android/.build-stamp"
ARM64="$ROOT/dist/android/videosorter-$version-arm64-v8a.apk"
ARMEABI="$ROOT/dist/android/videosorter-$version-armeabi-v7a.apk"

hash="$(tree_hash)"
if [ "$FORCE" = 0 ] && [ -f "$STAMP" ] && [ -f "$ARM64" ] && [ -f "$ARMEABI" ]; then
  stamp_ver="$(sed -n 's/^version=//p' "$STAMP")"
  stamp_hash="$(sed -n 's/^tree=//p' "$STAMP")"
  if [ "$stamp_ver" = "$version" ] && [ "$stamp_hash" = "$hash" ]; then
    echo "==> 跳过编译：安卓端自上次打包后没有改动（版本 $version）"
    echo "    $ARM64"
    echo "    $ARMEABI"
    exit 0
  fi
  echo "==> 需要重新编译：$( [ "$stamp_ver" != "$version" ] && echo "版本 $stamp_ver → $version" || echo "android/ 有改动" )"
else
  [ "$FORCE" = 1 ] && echo "==> 强制重新编译（版本 $version）"
fi

if [ ! -x "$BUILD_HOME/build.sh" ]; then
  echo "找不到安卓工具链：$BUILD_HOME/build.sh" >&2
  echo "按 docs/HANDOFF.md §4.6 重建，或用 ANDROID_BUILD_HOME 指定目录" >&2
  exit 3
fi

"$BUILD_HOME/build.sh" release "$ROOT"

mkdir -p "$ROOT/dist/android"
for abi in arm64-v8a armeabi-v7a; do
  src="$BUILD_HOME/src/app/build/outputs/apk/release/app-$abi-release.apk"
  [ -f "$src" ] || { echo "找不到产物 $src" >&2; exit 4; }
  cp -f "$src" "$ROOT/dist/android/videosorter-$version-$abi.apk"
done

printf 'version=%s\ntree=%s\nbuilt_at=%s\n' "$version" "$hash" "$(date '+%Y-%m-%d %H:%M:%S')" > "$STAMP"
echo "==> 完成（版本 $version）"
ls -l "$ROOT/dist/android/videosorter-$version-"*.apk
