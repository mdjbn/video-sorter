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

type PickResult = { code: number; msg: string; data?: string[] } | undefined

type TrimAppLike = {
  isWeb: boolean
  isStandaloneWeb: boolean
  ready(): Promise<void>
  pickUserFile(params?: Record<string, unknown>): Promise<PickResult>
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
      }),
      PICK_TIMEOUT_MS,
      () => TIMEOUT,
    )
    if (res === TIMEOUT) return undefined // 桥接异常：交给内置目录浏览
    if (!res) return null // 用户在系统选择器里点了取消

    if (res.code !== 0) return null
    const first = (res.data || [])[0]
    return first || null
  } catch {
    // 宿主里调用失败（版本太老 / 没授权）就退回内置浏览
    return undefined
  }
}
