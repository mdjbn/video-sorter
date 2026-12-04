/**
 * fnOS 微应用（宿主 iframe）桥接：只有在宿主里才有系统目录选择器。
 *
 * ⚠️ 这里的桥接完全取决于安装包 manifest 的 `micro_app`：
 * 桌面端渲染 iframe 时是 `t.microApp ? <桥接版 iframe> : <裸 iframe>`，
 * `micro_app = false` 就**没有** `@trimjs/web-app` 通道，`sdk.ready()` 永远不 resolve
 * （1.4.5 就是因为把它改成 false，导致「选择文件夹」点了没反应）。
 * 飞牛自家的第三方应用（fnzip / miyin / mkv-subtitle-translator 等）都是 true。
 *
 * 独立浏览器打开（Windows 桌面端 / Docker / 手机浏览器直连）时 `window.parent === window`，
 * 这时 SDK 的宿主通道握手会超时，所以延迟加载并只在这种情况下使用；
 * 其它环境（以及握手失败时）用内置的 DirPicker 弹窗兜底。
 */

import { withBase } from './base'

type PickResult = { code: number; msg: string; data?: string[] } | undefined

type TrimAppLike = {
  isWeb: boolean
  isStandaloneWeb: boolean
  ready(): Promise<void>
  pickUserFile(params?: Record<string, unknown>): Promise<PickResult>
  authorizeUserFile?(path: string): Promise<{ code?: number; msg?: string } | undefined>
}

let sdkPromise: Promise<TrimAppLike | null> | null = null
/** 握手失败一次就不再试：避免每次点「选择文件夹」都白等一个超时。 */
let hostUnavailable = false
/**
 * 宿主桥接握手最多等这么久。
 * SDK 内部先试原生通道（自带 1500ms 超时），失败后再试扩展宿主（最长 5s），
 * 最后才落到与父窗口的 penpal 握手 —— 所以这里必须留够 8s，
 * 早期写的 1200ms 会在原生探测还没超时就放弃，飞牛桌面里就永远拿不到选择器。
 */
const HANDSHAKE_TIMEOUT_MS = 8000
/** 系统目录选择器本身最多等这么久（用户在里面翻目录可以很慢，给足时间）。 */
const PICK_TIMEOUT_MS = 30000

function withTimeout<T>(p: Promise<T>, ms: number, onTimeout: () => T): Promise<T> {
  return Promise.race([
    p.catch(() => onTimeout()),
    new Promise<T>((resolve) => setTimeout(() => resolve(onTimeout()), ms)),
  ])
}

/** 是否运行在 fnOS 宿主页面里（微应用 iframe）。 */
export function isFnosHost(): boolean {
  try {
    return typeof window !== 'undefined' && window.parent !== window
  } catch {
    return false
  }
}

async function loadSdk(): Promise<TrimAppLike | null> {
  if (!isFnosHost() || hostUnavailable) return null
  if (!sdkPromise) {
    sdkPromise = (async () => {
      try {
        const mod: any = await import('@trimjs/web-app')
        const sdk = new mod.TrimApp() as TrimAppLike
        if (sdk.isStandaloneWeb) {
          hostUnavailable = true
          return null
        }
        // 关键：v1.4.5 起我们以普通 iframe 挂在飞牛桌面里（manifest `micro_app = false`），
        // 宿主不会给第三方应用开桥接，`sdk.ready()` 会永远不 resolve ——
        // 以前直接 await 它，结果就是点「选择文件夹」毫无反应。这里必须限时。
        const ready = await withTimeout(sdk.ready().then(() => true), HANDSHAKE_TIMEOUT_MS, () => false)
        if (!ready) {
          hostUnavailable = true
          return null
        }
        return sdk
      } catch {
        hostUnavailable = true
        return null
      }
    })()
  }
  return sdkPromise
}

/**
 * 提前在后台探一次宿主桥接，让第一次点「选择文件夹」不用等握手超时。
 * 没有宿主（普通浏览器 / 手机浏览器直连）时什么都不做。
 */
export function warmupHostPicker(): void {
  if (!isFnosHost()) return
  void loadSdk()
}

/**
 * 宿主选择器是否可用（用于在界面上决定要不要显示「用飞牛文件选择器」按钮）。
 * 已经在 warmup 里探过的会立刻返回。
 */
export async function hostPickerReady(): Promise<boolean> {
  return (await loadSdk()) !== null
}

/**
 * 调起 fnOS 宿主的目录选择器。
 *
 * 这个选择器是「选择并授权」：用户在飞牛的文件选择器里选定目录后，
 * 系统会把该目录的访问权限授予本应用（api-scope `trim.file.userAccess`），
 * 应用才读得到用户自己的文件夹（/vol1 根目录是 root 0000、用户目录是 0700，
 * 不授权的话应用连列目录都做不到）。
 * - 返回字符串：用户选好的绝对路径
 * - 返回 null：用户取消了
 * - 返回 undefined：当前环境没有宿主选择器（调用方应回退到内置目录浏览）
 */
/**
 * 把选中目录的**上一级**也授权给应用（尽力而为）。
 *
 * 飞牛的系统选择器只授权你选中的那一个目录，于是应用能读 `/vol1/x/videos/旅行`
 * 却读不到 `/vol1/x/videos` —— 在内置目录浏览器里点「上一级」就变成没权限。
 * 宿主桥接提供 `authorizeUserFile(path)`，可以额外授权一个路径，所以选完顺手把
 * 父目录也授权掉。失败无所谓（老版本 SDK 没有这个方法 / 用户没同意），
 * 浏览器直连场景没有桥接，只能靠「再选一次上一级目录」。
 */
async function authorizeParent(sdk: TrimAppLike, picked: string): Promise<void> {
  const parent = picked.replace(/\/+$/, '').split('/').slice(0, -1).join('/')
  if (!parent || !sdk.authorizeUserFile) return
  try {
    await sdk.authorizeUserFile(parent)
  } catch {
    /* 用户拒绝或系统不支持：忽略 */
  }
}

export async function pickDirFromHost(
  opts: { title?: string; okText?: string } = {},
): Promise<string | null | undefined> {
  const sdk = await loadSdk()
  if (!sdk) return undefined
  try {
    const TIMEOUT = Symbol('timeout')
    const res = await withTimeout<PickResult | typeof TIMEOUT>(
      sdk.pickUserFile({
        directory: true,
        title: opts.title || '选择文件夹',
        okText: opts.okText || '选择',
        // 官方模板的侧边栏分组：我的文件 / 其他共享 / 收藏，少这一项时选择器左侧可能空着
        sidebarGroup: ['myFiles', 'otherShare', 'favorites'],
      }),
      PICK_TIMEOUT_MS,
      () => TIMEOUT,
    )
    if (res === TIMEOUT) return undefined // 桥接异常：交给内置目录浏览
    if (!res) return null // 用户在系统选择器里点了取消

    if (res.code !== 0) return null
    const first = (res.data || [])[0]
    if (first) void authorizeParent(sdk, first)
    return first || null
  } catch {
    // 宿主里调用失败（版本太老 / 没授权）就退回内置浏览
    return undefined
  }
}

/* ------------------------------------------------------------------ *
 * 浏览器直连时的「飞牛文件选择器」
 *
 * 在飞牛桌面里，iframe 有宿主桥接，直接用 pickDirFromHost()。
 * 但用户经常直接用浏览器打开 http://<nas>:18610 —— 这时没有桥接，
 * 而 /vol1 根目录是 root 0000、用户目录是 0700，应用连列目录都做不到，
 * 必须让飞牛把目录授权给本应用才行。
 *
 * 飞牛的 Web 端为此提供了 /app-auth/<method> 页面（系统界面的一部分）：
 *   <飞牛系统地址>/app-auth/pick-user-file
 *     ?appName=<包名>&redirectUri=<回跳地址>&state=<随机串>&directory=true
 * 用户在飞牛界面里选好文件夹后，系统会调 addAppAuthorizationFolder() 把该目录
 * 授权给应用，然后跳回 redirectUri 并带上
 *   status=success|cancel|error & method=pick-user-file & path=["/vol1/..."...]
 *
 * 回跳地址指向本站的静态页 public/fnos-auth-callback.html：它把结果 postMessage
 * 给打开它的窗口，同时写一份到 localStorage（两条通道互为备份）。因此这里用
 * **弹窗**而不是整页跳转 —— 整页跳转会丢掉用户正在填的表单。
 *
 * 飞牛系统地址的猜法与 dsh-fnos-advanced 插件一致：
 *   1. 页面本身挂在网关下（路径以 /app/ 开头）→ 授权页就在同一个 origin；
 *   2. 就是 443 的 https → 同一个 origin；
 *   3. 其余情况（直连 IP:端口 / 反代）→ 同主机的 5666（fnOS 默认网关端口），
 *      用户可以在选择器里改成自己的地址（存 localStorage）。
 * ------------------------------------------------------------------ */

const AUTH_BASE_KEY = 'vs_fnos_origin'
const AUTH_STATE_KEY = 'vs_appauth_state'
/** 最近一次通过飞牛界面授权到的目录，选择器里可以一键使用。 */
export const AUTH_LAST_KEY = 'vs_last_authorized_dir'

/** 飞牛系统地址：用户没设过就猜「同一台主机的 5666 端口」（fnOS 默认 HTTP 端口）。 */
export function appAuthBase(): string {
  try {
    const saved = localStorage.getItem(AUTH_BASE_KEY)
    if (saved) return saved.replace(/\/+$/, '')
  } catch {
    /* localStorage 不可用时忽略 */
  }
  if (typeof location === 'undefined') return 'http://localhost:5666'
  const { origin, pathname, protocol, hostname, port } = location
  // 走飞牛网关时（/app/<前缀>/…），授权页就在同一个 origin 上
  if (/^\/app(?:\/|$)/.test(pathname)) return origin
  // 标准端口的 https 通常也能在根路径上访问到网关
  if (protocol === 'https:' && (port === '' || port === '443')) return origin
  return `${protocol}//${hostname}:5666`
}

export function setAppAuthBase(v: string): void {
  try {
    const t = v.trim().replace(/\/+$/, '')
    if (t) localStorage.setItem(AUTH_BASE_KEY, t)
    else localStorage.removeItem(AUTH_BASE_KEY)
  } catch {
    /* 忽略 */
  }
}

/** 授权回跳页（本站静态页，见 public/fnos-auth-callback.html）。 */
export function appAuthRedirectUri(): string {
  return location.origin + withBase('/fnos-auth-callback.html')
}

/**
 * 生成授权页地址（不跳转）。
 * `redirect` 默认指向本站的回跳页；弹窗被浏览器拦掉时改用应用根地址整页跳，
 * 那时由 App.vue 的 `takeAppAuthResult()` 从地址栏读结果。
 */
export function buildAppAuthUrl(state?: string, redirect?: string): string {
  const st = state || randomState()
  const u = new URL(`${appAuthBase()}/app-auth/pick-user-file`)
  u.searchParams.set('appName', 'com.videosorter.app')
  u.searchParams.set('redirectUri', redirect || appAuthRedirectUri())
  u.searchParams.set('state', st)
  u.searchParams.set('directory', 'true')
  // 与 SDK buildAppAuthUrl 一致：sidebarGroup 用逗号拼接
  u.searchParams.set('sidebarGroup', 'myFiles,otherShare,favorites')
  return u.toString()
}

/**
 * 生成「把已知目录授权给本应用」的页面地址（`/app-auth/authorize-user-file`）。
 *
 * 与选择器的区别：这里用户不需要再翻目录，飞牛直接把 `path` 交给用户确认；
 * 确认后系统执行 addAppAuthorizationFolder，回跳参数形如
 * `?status=success&method=authorize-user-file&path=["/vol1/..."]`。
 * 典型场景：恢复设置备份后，备份里的目录在飞牛这边还没授权给本应用。
 */
export function buildAuthorizeUrl(path: string, state?: string, redirect?: string): string {
  const st = state || randomState()
  const u = new URL(`${appAuthBase()}/app-auth/authorize-user-file`)
  u.searchParams.set('appName', 'com.videosorter.app')
  u.searchParams.set('redirectUri', redirect || appAuthRedirectUri())
  u.searchParams.set('state', st)
  u.searchParams.set('path', path)
  return u.toString()
}

function randomState(): string {
  return Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4)
}

/**
 * 在点击事件里同步开一个空白弹窗（浏览器只允许在用户手势里开窗）。
 * 拿不到弹窗说明被拦截，调用方应退回整页跳转。
 */
export function openAppAuthPopup(): Window | null {
  try {
    return window.open('', 'vs_fnos_auth', 'width=560,height=720,menubar=no,toolbar=no,location=no,status=no')
  } catch {
    return null
  }
}

export type AppAuthOutcome = {
  /** success / cancel / error / cancelled（弹窗被关掉） */
  status: string
  path: string
  error: string
}

const AUTH_MSG_TYPE = 'vs-fnos-auth'
const AUTH_RESULT_KEY = 'vs_appauth_result'
/** 用户在飞牛选择器里翻目录可能很慢，给足 5 分钟。 */
const AUTH_TIMEOUT_MS = 5 * 60 * 1000

function parseStored(state: string): AppAuthOutcome | null {
  try {
    const raw = localStorage.getItem(AUTH_RESULT_KEY)
    if (!raw) return null
    const v = JSON.parse(raw) as { state?: string; search?: string; ts?: number }
    if (!v || (v.state && state && v.state !== state)) return null
    const q = new URLSearchParams(v.search || '')
    const paths = parsePathParam(q.get('path'))
    return {
      status: q.get('status') || (paths.length ? 'success' : 'cancel'),
      path: paths[0] || '',
      error: q.get('error') || '',
    }
  } catch {
    return null
  }
}

function parsePathParam(raw: string | null): string[] {
  if (!raw) return []
  try {
    const arr = JSON.parse(raw)
    return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string' && x.length > 0) : []
  } catch {
    return []
  }
}

/**
 * 等一次授权结果：postMessage（回跳页 → opener）、storage 事件、以及弹窗关闭。
 * 返回 status=success 时 path 就是被授权（并已加进应用授权名单）的目录。
 */
export function awaitAppAuth(popup: Window | null, state: string): Promise<AppAuthOutcome> {
  return new Promise<AppAuthOutcome>((resolve) => {
    let settled = false
    let pollTimer = 0
    let closeTimer = 0
    let timeoutTimer = 0

    const cleanup = () => {
      window.removeEventListener('message', onMessage)
      window.removeEventListener('storage', onStorage)
      window.clearInterval(pollTimer)
      window.clearTimeout(closeTimer)
      window.clearTimeout(timeoutTimer)
      try {
        localStorage.removeItem(AUTH_RESULT_KEY)
      } catch {
        /* 忽略 */
      }
    }
    const finish = (out: AppAuthOutcome) => {
      if (settled) return
      settled = true
      cleanup()
      resolve(out)
    }
    const acceptSearch = (search: string) => {
      const q = new URLSearchParams(search)
      const paths = parsePathParam(q.get('path'))
      finish({
        status: q.get('status') || (paths.length ? 'success' : 'cancel'),
        path: paths[0] || '',
        error: q.get('error') || '',
      })
    }

    function onMessage(ev: MessageEvent) {
      if (ev.origin !== location.origin) return
      const data = ev.data as { type?: string; state?: string; search?: string } | null
      if (!data || data.type !== AUTH_MSG_TYPE) return
      if (data.state && state && data.state !== state) return
      if (typeof data.search === 'string') acceptSearch(data.search)
    }
    function onStorage(ev: StorageEvent) {
      if (ev.key !== AUTH_RESULT_KEY || !ev.newValue) return
      const got = parseStored(state)
      if (got) finish(got)
    }

    window.addEventListener('message', onMessage)
    window.addEventListener('storage', onStorage)

    // 回跳页可能已经写过结果（用户很快就选完了）
    const early = parseStored(state)
    if (early) {
      finish(early)
      return
    }

    pollTimer = window.setInterval(() => {
      if (!popup || popup.closed) {
        window.clearInterval(pollTimer)
        // 给回跳页一点时间把结果写进 storage，再判定为「用户关掉了窗口」
        closeTimer = window.setTimeout(() => {
          const late = parseStored(state)
          if (late) finish(late)
          else finish({ status: 'cancelled', path: '', error: '授权窗口已关闭' })
        }, 450)
      }
    }, 500)

    timeoutTimer = window.setTimeout(() => {
      finish({ status: 'cancelled', path: '', error: '授权超时，请重试' })
    }, AUTH_TIMEOUT_MS)
  })
}

/**
 * 浏览器直连时打开飞牛授权页并等结果。
 * 必须在点击事件里**同步**调用（内部第一步就 window.open）。
 */
export function startAppAuthPick(): Promise<AppAuthOutcome> {
  const state = randomState()
  const popup = openAppAuthPopup()
  if (!popup || popup.closed) {
    // 弹窗被拦截：退回整页跳转（会丢掉当前表单，但至少还能授权）。
    // 回跳目标改成应用根地址 + 一个占位参数，飞牛会往后追加 &status=…，
    // 由 takeAppAuthResult() 在页面加载时收口。
    try {
      sessionStorage.setItem(AUTH_STATE_KEY, state)
    } catch {
      /* 忽略 */
    }
    location.assign(buildAppAuthUrl(state, location.origin + withBase('/') + '?vs_auth=1'))
    return new Promise<AppAuthOutcome>(() => {
      /* 页面即将离开，不会返回 */
    })
  }
  const url = buildAppAuthUrl(state)
  try {
    popup.location.replace(url)
  } catch {
    popup.location.href = url
  }
  return awaitAppAuth(popup, state).then((out) => {
    // 记住最近一次授权到的目录，下次点「选择文件夹」可以一键进去
    if (out.status === 'success' && out.path) {
      try {
        localStorage.setItem(AUTH_LAST_KEY, out.path)
      } catch {
        /* 忽略 */
      }
    }
    return out
  })
}

/**
 * 让飞牛把「一个已知目录」授权给本应用（不需要用户重新选一遍）。
 *
 * - 飞牛桌面窗口（有宿主桥接）：`sdk.authorizeUserFile(path)`，飞牛弹原生授权面板；
 * - 浏览器直连：打开 /app-auth/authorize-user-file 确认页，回跳机制与选择器一致。
 *
 * 必须在点击事件里**同步**调用（浏览器只允许在用户手势里开窗）。
 */
export async function startAuthorizePath(path: string): Promise<AppAuthOutcome> {
  if (isFnosHost()) {
    const sdk = await loadSdk()
    if (sdk && sdk.authorizeUserFile) {
      try {
        const res = await withTimeout<{ code?: number; msg?: string } | undefined>(
          sdk.authorizeUserFile(path),
          PICK_TIMEOUT_MS,
          () => undefined,
        )
        if (res && res.code === 0) return { status: 'success', path, error: '' }
        return { status: 'error', path, error: (res && res.msg) || '飞牛没有返回授权结果' }
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e)
        return { status: 'error', path, error: msg || '授权失败' }
      }
    }
  }

  const state = randomState()
  const popup = openAppAuthPopup()
  const url = buildAuthorizeUrl(path, state)
  if (!popup || popup.closed) {
    // 弹窗被拦：退回整页跳转（授权完回到应用根地址，由 takeAppAuthResult 收口）
    location.assign(url)
    return new Promise<AppAuthOutcome>(() => {
      /* 页面即将离开，不会返回 */
    })
  }
  try {
    popup.location.replace(url)
  } catch {
    popup.location.href = url
  }
  return awaitAppAuth(popup, state)
}

/**
 * 读取授权页回跳的参数，并把它们从地址栏清掉（避免刷新时重复处理）。
 * 没有回跳参数时返回 null。
 */
export function takeAppAuthResult(): { status: string; path: string; error: string } | null {
  try {
    const q = new URLSearchParams(location.search)
    const method = q.get('method')
    if (!method) return null
    const status = q.get('status') || ''
    const error = q.get('error') || ''
    let path = ''
    const raw = q.get('path')
    if (raw) {
      try {
        const arr = JSON.parse(raw)
        if (Array.isArray(arr) && arr.length) path = String(arr[0])
      } catch {
        /* path 不是合法 JSON 就当作没选 */
      }
    }
    for (const k of ['method', 'status', 'path', 'state', 'appName', 'error']) q.delete(k)
    const qs = q.toString()
    history.replaceState(null, '', location.pathname + (qs ? `?${qs}` : '') + location.hash)
    if (path) {
      try {
        localStorage.setItem(AUTH_LAST_KEY, path)
      } catch {
        /* 忽略 */
      }
    }
    return { status, path, error }
  } catch {
    return null
  }
}

/** 最近一次授权到的目录（没有就返回空串）。 */
export function lastAuthorizedDir(): string {
  try {
    return localStorage.getItem(AUTH_LAST_KEY) || ''
  } catch {
    return ''
  }
}
