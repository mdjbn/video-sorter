"""文件接口的路径守卫：只允许访问存储池里的路径。

为什么需要它：上架审核不通过——「登录后的文件接口未把路径限制在存储池内，可以列出
系统根目录、/etc、/tmp，并把这些路径添加为视频源或上传目标」。之前 `/api/fs/list`
可以直接列任意目录、`POST /api/sources` 可以接受任意绝对路径，等于给了一个带鉴权的
任意目录读写入口。

飞牛开放平台《有文件读写接口时要注意什么》要求的几条，这里逐条落实：

1. **只接受存储卷下的绝对路径**，例如 `/vol1/...`；并且不能只用 `startsWith("/vol")`
   判断——`/volume-fake/...` 也会通过，所以必须按「目录边界」比较（复用 paths.is_under）。
2. **`../` 穿越**：先拒绝任何含 `..` 段的输入，再用 `os.path.realpath` 规范化后比较，
   规范化结果才是真正会被操作的目标。
3. **编码绕过**：`%2e%2e%2f` 这类编码一律拒绝（我们自己的前端只传纯路径，不需要编码）。
4. **目录前缀伪装**：`/vol1/share` 的授权不能放行 `/vol1/share-other`——由
   `paths.is_under` 的分隔符边界判断保证。
5. **符号链接绕过**：`realpath` 会把链接解析到真实位置，再判断真实位置是否在允许范围内，
   所以 `/vol1/share/link -> /etc` 会被拦下。
6. **应用能访问 ≠ 当前用户能访问**：写入前单独用 `os.access(..., W_OK)` 判一次。

允许范围的来源（按顺序合并）：
  - 环境变量 `VIDEOSORTER_ALLOWED_ROOTS`（用 `os.pathsep` 分隔）：**一旦设置就只认它**
    （测试与开发实例用；也方便 Docker 用户显式声明挂载点）；
  - 存储卷：Linux/fnOS 的 `/vol1`、`/vol2`…（真实存在的目录），macOS 的 `/Volumes/*`，
    Windows 的固定盘符；
  - 应用自己的目录：数据目录、上传目录、缩略图/HLS 缓存，以及飞牛注入的
    `TRIM_APPDEST` / `TRIM_PKGVAR` / `TRIM_DATA_SHARE_PATHS`；
  - **已经配置过的目录**（数据库里的源目录、标签目录、配置里的 upload_dir/root_dir）：
    升级不能把老用户正在用的目录判成非法，否则扫描/整理立刻全挂。这一条只影响
    「这些路径及其子目录」，不会把 `/etc` 放进来。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import unquote

from .paths import is_same_dir, is_under, norm_path

__all__ = [
    "PathDenied",
    "ENV_ROOTS",
    "allowed_roots",
    "storage_volumes",
    "check",
    "ensure_dir",
    "list_roots",
]

# 显式声明允许范围（os.pathsep 分隔）。设置后**只**认它，便于测试、开发实例与 Docker。
ENV_ROOTS = "VIDEOSORTER_ALLOWED_ROOTS"

MAX_PATH_LEN = 4096


class PathDenied(ValueError):
    """路径不在允许范围内。message 是直接给用户看的中文原因。"""


def _real(p: Path) -> Path:
    """解析到真实位置（解开符号链接、去掉 `..`）。解析失败时退回原路径。"""
    try:
        return Path(os.path.realpath(p))
    except (OSError, RuntimeError):
        return p


def _env_roots() -> list[Path]:
    raw = os.environ.get(ENV_ROOTS) or ""
    out: list[Path] = []
    for piece in raw.split(os.pathsep):
        text = piece.strip()
        if not text:
            continue
        p = Path(text).expanduser()
        if p.is_absolute():
            out.append(_real(p))
    return out


def _mount_points() -> set[str]:
    """当前挂载点集合（读 /proc/mounts）。读不到就返回空集合，调用方自己退回旧行为。"""
    pts: set[str] = set()
    try:
        with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                parts = line.split()
                if len(parts) >= 2:
                    pts.add(parts[1].replace("\\040", " "))
    except OSError:
        return set()
    return pts


def storage_volumes() -> list[Path]:
    """这台机器上的存储池根目录。

    飞牛/Linux：`/vol1`、`/vol2`…（只认真实存在的目录，且不跟随软链）；
    macOS：`/Volumes/*` 加上用户主目录（用户自己的文件都在里面）；
    Windows：所有存在的盘符根。
    """
    out: list[Path] = []
    if os.name == "nt":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            d = Path(f"{letter}:\\")
            try:
                if d.is_dir():
                    out.append(d)
            except OSError:
                continue
        return out
    if sys.platform == "darwin":
        try:
            out.extend(p for p in sorted(Path("/Volumes").iterdir()) if p.is_dir())
        except OSError:
            pass
        out.append(_real(Path.home()))
        return out
    # Linux / fnOS：/vol1 /vol2 … 是存储池；`vol[0-9]*` 不会误伤 /volume1。
    # 注意 fnOS 上还有 /vol00、/vol01、/vol02 这种**系统盘上的普通目录**（不是存储池，
    # 里面是空的或只有内部目录），所以必须用 /proc/mounts 过滤出真正的挂载点，
    # 否则目录选择器里会混进一排点进去什么也没有的「存储空间」。
    try:
        # 注意：不能用 os.access 过滤。飞牛的存储卷根目录是 d---------（靠 ACL 单独授权），
        # os.access(R_OK) 对所有用户都返回 False，而实际列目录往往是通的，按 access 判会
        # 把真正的 /vol1 /vol2 全部滤掉、只留下 /vol01 这种系统盘上的空目录。
        cands = [p for p in sorted(Path("/").glob("vol[0-9]*"))
                 if p.is_dir() and not p.is_symlink()]
    except OSError:
        cands = []
    mounted = _mount_points()
    real = [p for p in cands if str(p) in mounted] if mounted else []
    out.extend(real or cands)
    if not out:
        # 普通 Linux（开发机、Docker）没有 /vol*：退回到几个常规挂载点 + 主目录
        for candidate in (Path.home(), Path("/media"), Path("/mnt"), Path("/srv"), Path("/data")):
            try:
                if candidate.is_dir():
                    out.append(_real(candidate))
            except OSError:
                continue
        try:
            for base in (Path("/media"), Path("/mnt")):
                if base.is_dir():
                    out.extend(p for p in sorted(base.iterdir()) if p.is_dir())
        except OSError:
            pass
    return out


def _app_dirs(st=None) -> list[Path]:
    """应用自己的目录：数据目录（缩略图/HLS 缓存都在里面）+ 飞牛注入的几个路径。"""
    out: list[Path] = []
    data_dir = getattr(getattr(st, "cfg", None), "data_dir", None) if st is not None else None
    if data_dir:
        out.append(_real(Path(data_dir)))
    for key in ("TRIM_APPDEST", "TRIM_PKGVAR", "TRIM_DATA_SHARE_PATHS"):
        raw = os.environ.get(key) or ""
        for piece in raw.split(":"):
            text = piece.strip()
            if text and Path(text).is_absolute():
                out.append(_real(Path(text)))
    return out


def _configured_dirs(st) -> list[Path]:
    """已经配置过的目录（升级兼容用）：源目录、标签目录、上传/整理根目录。"""
    out: list[Path] = []
    if st is None:
        return out
    try:
        for r in st.db.query("SELECT path FROM sources"):
            text = (r["path"] or "").strip()
            if text and Path(text).is_absolute():
                out.append(_real(Path(text)))
    except Exception:  # noqa: BLE001 - 守卫不该因为数据库问题把接口打死
        pass
    try:
        for key in ("upload_dir", "root_dir"):
            text = str(st.cfg.get(key) or "").strip()
            if text and Path(text).is_absolute():
                out.append(_real(Path(text)))
    except Exception:  # noqa: BLE001
        pass
    try:
        for r in st.db.query("SELECT dir_path FROM tags"):
            text = (r["dir_path"] or "").strip()
            if text and Path(text).is_absolute():
                out.append(_real(Path(text)))
    except Exception:  # noqa: BLE001
        pass
    return out


def allowed_roots(st=None) -> list[Path]:
    """允许访问的根目录集合（去重，保持顺序：显式声明 → 存储池 → 应用目录 → 已配置目录）。"""
    roots: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = str(p).rstrip("\\/") or str(p)
        if key in seen:
            return
        seen.add(key)
        roots.append(p)

    env = _env_roots()
    for p in env:
        add(p)
    if not env:
        for p in storage_volumes():
            add(p)
    for p in _app_dirs(st):
        add(p)
    for p in _configured_dirs(st):
        add(p)
    return roots


def _root_ok(real: Path, roots: list[Path]) -> bool:
    for root in roots:
        if is_same_dir(real, root) or is_under(real, root):
            return True
    return False


def check(raw: str, *, what: str = "目录", must_exist: bool = True,
          must_be_dir: bool = True, write: bool = False, st=None) -> Path:
    """校验一个用户提供的路径，返回规范化后的真实路径；不合法就抛 PathDenied。

    `what` 只用于拼错误文案（「源文件夹」「标签的目标文件夹」「上传目录」…）。
    """
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        raise PathDenied(f"请填写{what}路径")
    if len(text) > MAX_PATH_LEN or "\x00" in text:
        raise PathDenied(f"{what}路径不合法")
    # 编码绕过：%2e%2e%2f 之类的输入一律拒绝（前端只传纯路径，不需要编码）
    if unquote(text) != text:
        raise PathDenied(f"{what}路径里不能包含 URL 编码")
    if not os.path.isabs(text):
        raise PathDenied(f"{what}必须填绝对路径，例如 /vol1/…")
    p = Path(text).expanduser()
    if ".." in p.parts:
        raise PathDenied(f"{what}路径里不能包含「..」")
    real = _real(p)
    roots = allowed_roots(st)
    if not _root_ok(real, roots):
        shown = "、".join(str(r) for r in roots[:4]) or "（没有可用的存储池）"
        raise PathDenied(f"{what}必须在存储池里（当前允许：{shown}）")
    if must_exist:
        if not real.exists():
            raise PathDenied(f"{what}不存在：{real}")
        if must_be_dir and not real.is_dir():
            raise PathDenied(f"{what}不是目录：{real}")
        if write and not os.access(real, os.W_OK):
            raise PathDenied(f"{what}没有写权限：{real}")
    return real


def ensure_dir(raw: str, *, what: str = "目录", st=None) -> Path:
    """校验并（必要时）创建目录。

    新建目录要先确认**父目录**在允许范围内，再创建，最后用 realpath 复核一遍——
    防止父目录或目标本身是个指向范围外的符号链接。
    """
    real = check(raw, what=what, must_exist=False, st=st)
    if real.exists():
        if not real.is_dir():
            raise PathDenied(f"{what}不是目录：{real}")
        return real
    parent = real.parent
    while not parent.exists():
        if parent.parent == parent:
            break
        parent = parent.parent
    check(str(parent), what=what, must_exist=True, st=st)
    try:
        real.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise PathDenied(f"{what}不可创建：{real}：{e}") from e
    return check(str(real), what=what, must_exist=True, st=st)


def probe_access(items: list[dict[str, str]], st=None) -> list[dict[str, object]]:
    """逐个目录探测「应用进程自己」能不能读、能不能写。

    为什么要它：飞牛的文件授权是按应用授予的 ACL，卸载重装会把授权一起回收。
    恢复设置备份只把路径写回数据库，不会（也无法）替应用补授权，于是这些目录事后
    扫描不到东西、整理报「不可写」，用户在界面上只看到一个笼统的失败。
    这里给出逐目录的结论，前端据此弹「向飞牛申请权限」的引导。

    `items` 里每项至少要有 `path`，可以带 `kind`（source/tag/setting）与 `label`。

    返回每项的 `status`：
      - `ok`       可读（源目录）或可读可写（目标目录）
      - `readonly` 可读但没有写权限
      - `denied`   目录存在但没有读权限（飞牛没给本应用授权）
      - `missing`  目录不存在，但上级目录可写，首次使用会自动创建
      - `blocked`  目录不存在，上级目录也不可写
      - `invalid`  路径非法（不在存储池内、含 .. 等）
    """
    out: list[dict[str, object]] = []
    for item in items or []:
        raw = str(item.get("path") or "").strip()
        entry: dict[str, object] = {
            "path": raw,
            "kind": str(item.get("kind") or ""),
            "label": str(item.get("label") or ""),
            "exists": False,
            "readable": False,
            "writable": False,
            "status": "invalid",
            "reason": "",
        }
        if not raw:
            entry["reason"] = "路径为空"
            out.append(entry)
            continue
        try:
            target = Path(check(raw, what=entry["label"] or "目录", must_exist=False, st=st))
        except PathDenied as e:
            entry["reason"] = str(e)
            out.append(entry)
            continue
        entry["path"] = str(target)

        if not target.exists():
            # 还没创建：看最近一个已存在的上级目录能不能写，决定「会自动创建」还是「创建不了」
            parent = target.parent
            while not parent.exists() and parent != parent.parent:
                parent = parent.parent
            writable, why = False, ""
            try:
                probe = os.scandir(parent)
                probe.close()
                writable = os.access(str(parent), os.W_OK)
                if not writable:
                    why = "上级目录不可写"
            except PermissionError:
                why = "上级目录没有读取权限"
            except OSError as e:
                why = f"上级目录无法访问：{e}"
            entry["writable"] = bool(writable)
            if writable:
                entry["status"] = "missing"
                entry["reason"] = "目录还不存在，首次使用时会自动创建"
            else:
                entry["status"] = "blocked"
                entry["reason"] = why or "目录不存在且无法创建"
            out.append(entry)
            continue

        entry["exists"] = True
        if not target.is_dir():
            entry["status"] = "blocked"
            entry["reason"] = "这个路径不是文件夹"
            out.append(entry)
            continue

        readable, reason = True, ""
        try:
            with os.scandir(target) as it:
                next(it, None)
        except PermissionError:
            readable, reason = False, "应用没有读取权限（飞牛未把这个目录授权给本应用）"
        except OSError as e:
            readable, reason = False, f"目录无法读取：{e}"
        entry["readable"] = readable
        if not readable:
            entry["status"] = "denied"
            entry["reason"] = reason
            out.append(entry)
            continue

        writable = os.access(str(target), os.W_OK)
        entry["writable"] = writable
        if writable:
            entry["status"] = "ok"
        else:
            entry["status"] = "readonly"
            entry["reason"] = "目录可读，但服务用户没有写入权限"
        out.append(entry)
    return out


def list_roots(st=None) -> list[dict[str, str]]:
    """给目录选择器的快捷入口：只返回允许范围内的根目录，绝不返回 `/` 或 `/etc`。"""
    out: list[dict[str, str]] = []

    def add(name: str, path: str | Path) -> None:
        key = str(path)
        if not key or any(r["path"] == key for r in out):
            return
        out.append({"name": name, "path": key})

    # 入口只给存储池。应用自己的目录（数据/上传/缓存）和「已添加的目录」不再摆出来：
    # 前者是应用的实现细节，后者用户自己配过、在别处已经能看到，堆在入口里只会让人
    # 分不清哪个是「存储空间」。路径守卫仍然放行这些目录，只是不主动展示。
    for p in (_env_roots() or storage_volumes()):
        name = p.name or str(p)
        if name.startswith("vol") and name[3:].isdigit():
            name = f"存储空间 {name[3:]}"
        elif p.parent != Path("/"):
            name = f"存储空间 {name}"
        add(name, p)
    return out
