"""按飞牛用户 UID 复核文件 ACL（`trim.file.checkUserACL`）。

为什么需要它：路径守卫（`fsguard`）只能保证「这个路径在存储池里、应用自己有权限」，
但飞牛上真正决定用户能不能看的是**当前登录的飞牛用户**对这个路径的 ACL。飞牛开放平台
《有文件读写接口时要注意什么》要求：列表 / 预览 / 下载前检查 `readable`，创建 / 修改前
检查 `writable`，删除前检查 `deletable`；「路径不存在或无法读取状态时，全部按 false 处理」。

调用方式（官方固定协议）：本地 Unix Socket
`POST /var/run/trim_open_gateway_apiscope.socket` 的 `/api/v1/trimapp`，带
`Authorization: Bearer $TRIM_API_TOKEN`（由飞牛注入到应用进程环境），body 形如

    {"reqId": "...", "req": "trim.file.checkUserACL", "appName": "com.videosorter.app",
     "data": {"uid": 1000, "path": ["/vol1/1000/videos"]}}

返回 `code == 0` 且 `data` 是 `[{path, readable, writable, deletable}]`。

UID 只认网关注入的请求头 `X-Trim-Userid`，**绝不用请求参数/请求体里的 uid**（可伪造）。
并且只在连接确实来自网关（Unix Socket）时才采信这个头：直连 IP+端口的请求没有这个头，
此时保持原有行为（路径守卫 + 应用自身鉴权），否则任何人加个请求头就能冒充别的用户。

失败策略：
  - 得到明确结果 → 按结果判定（不可读/不可写就拒绝，文案给用户看）；
  - 网关不可用 / 请求失败 → 先按「拒绝」处理（fail closed），但连续失败 3 次后自动
    降级 5 分钟（跳过 ACL 检查并记一条日志），避免在没装该能力的老系统上把应用锁死。
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .fsguard import PathDenied

SOCKET_PATH = "/var/run/trim_open_gateway_apiscope.socket"
API_PATH = "/api/v1/trimapp"
APP_NAME = "com.videosorter.app"
TOKEN_ENV = "TRIM_API_TOKEN"
UID_HEADER = "x-trim-userid"

# 结果缓存：一次请求里同一个目录可能被查好几次（列表 + 逐项判定），缓存 20 秒足够。
CACHE_TTL = 20.0
# 连续失败多少次后降级、降级多久（秒）
FAIL_LIMIT = 3
DEGRADE_SECONDS = 300.0

_cache: dict[tuple[int, str], tuple[float, dict[str, bool]]] = {}
_cache_lock = threading.Lock()
_fail_count = 0
_degraded_until = 0.0
_state_lock = threading.Lock()


class AclError(RuntimeError):
    """ACL 接口不可用（没有 token / socket 不存在 / 返回异常）。"""


def _token() -> str:
    return (os.environ.get(TOKEN_ENV) or "").strip()


def available() -> bool:
    """ACL 检查是否可用（飞牛环境下才有 token 与 socket）。"""
    return bool(_token()) and Path(SOCKET_PATH).exists()


def _degraded() -> bool:
    with _state_lock:
        return time.time() < _degraded_until


def _note_failure(err: Exception) -> None:
    global _fail_count, _degraded_until
    with _state_lock:
        _fail_count += 1
        if _fail_count >= FAIL_LIMIT and time.time() >= _degraded_until:
            _degraded_until = time.time() + DEGRADE_SECONDS
            _fail_count = 0
            print(f"[videosorter] 文件 ACL 检查连续失败，暂停 {int(DEGRADE_SECONDS)} 秒：{err}",
                  flush=True)


def _note_success() -> None:
    global _fail_count
    with _state_lock:
        _fail_count = 0


class _UnixHTTPConnection(http.client.HTTPConnection):
    """走 Unix Socket 的 HTTP 连接（http.client 不支持 unix socket，只能自己接）。"""

    def __init__(self, path: str, timeout: float = 5.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._uds = path

    def connect(self) -> None:  # noqa: D102 - 覆盖父类
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._uds)
        self.sock = sock


def call(req: str, data: dict[str, Any], timeout: float = 5.0) -> Any:
    """调一次飞牛开放 API，返回 `data`；任何异常都抛 AclError。"""
    token = _token()
    if not token:
        raise AclError("没有 TRIM_API_TOKEN")
    if not Path(SOCKET_PATH).exists():
        raise AclError("找不到飞牛网关 socket")
    body = json.dumps(
        {"reqId": uuid.uuid4().hex, "req": req, "appName": APP_NAME, "data": data},
        ensure_ascii=False,
    ).encode("utf-8")
    conn = _UnixHTTPConnection(SOCKET_PATH, timeout=timeout)
    try:
        conn.request(
            "POST",
            API_PATH,
            body=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
            },
        )
        resp = conn.getresponse()
        raw = resp.read()
        status = resp.status
    except (OSError, http.client.HTTPException) as e:  # socket 不存在 / 超时 / 协议错
        raise AclError(str(e)) from None
    finally:
        conn.close()
    if status != 200:
        raise AclError(f"HTTP {status}")
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        raise AclError("返回内容不是 JSON") from None
    if int(payload.get("code", -1)) != 0:
        raise AclError(str(payload.get("msg") or f"code={payload.get('code')}"))
    return payload.get("data")


def check_user_acl(uid: int, paths: Iterable[str], *, use_cache: bool = True) -> dict[str, dict[str, bool]]:
    """批量查 ACL，返回 `{path: {readable, writable, deletable}}`。

    查不到的路径（接口没返回）一律按全 false 处理——这是官方要求的保守规则。
    """
    wanted = [str(p) for p in paths if str(p)]
    if not wanted:
        return {}
    now = time.time()
    out: dict[str, dict[str, bool]] = {}
    missing: list[str] = []
    if use_cache:
        with _cache_lock:
            for p in wanted:
                hit = _cache.get((uid, p))
                if hit and hit[0] > now:
                    out[p] = hit[1]
                else:
                    missing.append(p)
    else:
        missing = wanted
    if missing:
        data = call("trim.file.checkUserACL", {"uid": int(uid), "path": missing})
        rows = data if isinstance(data, list) else []
        got: dict[str, dict[str, bool]] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            p = str(row.get("path") or "")
            if not p:
                continue
            got[p] = {
                "readable": bool(row.get("readable")),
                "writable": bool(row.get("writable")),
                "deletable": bool(row.get("deletable")),
            }
        for p in missing:
            flags = got.get(p) or {"readable": False, "writable": False, "deletable": False}
            out[p] = flags
            with _cache_lock:
                _cache[(uid, p)] = (now + CACHE_TTL, flags)
        _note_success()
    return out


def forget(path: str | None = None) -> None:
    """清缓存（改了目录、或测试里用）。"""
    with _cache_lock:
        if path is None:
            _cache.clear()
        else:
            for key in [k for k in _cache if k[1] == path]:
                _cache.pop(key, None)


def _via_gateway(request: Any) -> bool:
    """请求是不是从飞牛网关（Unix Socket）进来的。

    uvicorn 用 `--uds` 起服务时 `scope["client"]` 是 None；直连 TCP 时是 (ip, port)。
    """
    client = request.scope.get("client")
    if client is None:
        return True
    host = str(client[0] or "")
    return host in ("", "unix", "unixsocket")


def gateway_uid(request: Any) -> int | None:
    """取当前飞牛用户的 UID：只认网关注入的 `X-Trim-Userid`，且必须来自网关连接。"""
    raw = (request.headers.get(UID_HEADER) or "").strip()
    if not raw.isdigit():
        return None
    if not _via_gateway(request):
        return None
    return int(raw)


_ACTION = {"readable": "读取", "writable": "写入", "deletable": "删除"}


def denied_paths(request: Any, paths: Iterable[Any], need: str = "writable",
                 what: str = "目录") -> dict[str, str]:
    """批量检查，返回 `{path: 原因}`，只包含**没有**该权限的路径。

    非飞牛环境（没有 token / socket）或直连端口访问时返回空字典（保持原有行为）。
    """
    uid = gateway_uid(request)
    if uid is None or not available() or _degraded():
        return {}
    wanted = [str(p) for p in paths if str(p)]
    if not wanted:
        return {}
    try:
        flags = check_user_acl(uid, wanted)
    except AclError as e:
        _note_failure(e)
        raise PathDenied("暂时无法确认当前用户的访问权限，请稍后重试") from None
    action = _ACTION.get(need, need)
    out: dict[str, str] = {}
    for p in wanted:
        row = flags.get(p) or {}
        if not row.get(need):
            out[p] = f"当前飞牛用户没有{what}的{action}权限"
    return out


def require_acl(request: Any, path: Any, need: str = "readable", what: str = "目录") -> None:
    """校验当前飞牛用户对该路径有 `need` 权限，没有就抛 PathDenied。"""
    denied = denied_paths(request, [path], need, what)
    if denied:
        raise PathDenied(f"{next(iter(denied.values()))}：{path}")
