/**
 * 应用根路径：让同一份构建产物既能直连端口，也能挂在 fnOS 统一网关下。
 *
 * - 直连（`http://nas:18610/`、Windows 桌面端、手机 App）：`APP_BASE === ''`，行为与以前一致。
 * - 走 fnOS 网关：宿主把页面挂在 `https://<域名>/app/<包名>/`，并且把 `/app/<包名>/…`
 *   **原样**转发给应用（不去前缀，后端在 ASGI 层自己剥）。这时页面里所有以 `/` 开头的
 *   绝对路径（静态资源、`/api`、封面、下载链接）都必须补上这段前缀，否则浏览器会去
 *   飞牛自己的根路径要资源，全是 404 —— 表现就是「桌面里打开一片白」。
 */
export const APP_BASE: string = (() => {
  try {
    const m = window.location.pathname.match(/^\/app\/[^/]+/)
    return m ? m[0] : ''
  } catch {
    return ''
  }
})()

/**
 * 给站内绝对路径补上前缀。
 * 外链（`http://`、`//host`）、`data:`、`blob:`、相对路径一律原样返回；
 * 已经带过前缀的不重复加。
 */
export function withBase(url: string): string
export function withBase(url: null | undefined): null | undefined
export function withBase(url: string | null | undefined): string | null | undefined
export function withBase(url: string | null | undefined): string | null | undefined {
  if (typeof url !== 'string' || !url.startsWith('/') || url.startsWith('//')) return url
  if (!APP_BASE) return url
  if (url === APP_BASE || url.startsWith(APP_BASE + '/')) return url
  return APP_BASE + url
}

/** CSS `url(...)` 里用的封面地址：`withBase` 的别名，纯粹为了可读性。 */
export function mediaUrl(url: string | null | undefined): string | null | undefined {
  return withBase(url)
}
