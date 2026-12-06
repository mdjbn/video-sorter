/** 后端接口封装：同源 /api，cookie 登录态。 */

import { withBase } from './base'

export type Video = {
  id: number
  path: string
  filename: string
  ext: string
  size: number
  duration: number
  width: number
  height: number
  vcodec: string
  acodec: string
  thumb_url: string | null
  raw_url: string
  tag_id: number | null
  tag_name: string | null
  tag_color: string | null
  status: 'idle' | 'tagged' | 'organized' | 'missing'
  organized: boolean
  has_tag: boolean
  /** 必须转码才能播（播放页 / 播放历史显示「转码」小标） */
  transcode?: boolean
  /** 为什么要转码，例如「HEVC 视频编码、AC3 音频编码…」 */
  transcode_reason?: string
  position?: number
  watched_at?: string
  added_at?: string
}

export type Tag = {
  id: number
  name: string
  color: string
  dir_path: string
  sort_order: number
  count: number
  default_dir: string
  effective_dir: string
  /** 这个标签目录上次真正被扫描的时间；空串 = 没扫过（目录不存在时不记） */
  last_scan_at: string
  /** 上次扫描结果；null = 还没扫过 */
  last_scan?: LastScan | null
}

/** 某一个文件夹上次扫描扫到了什么（库里存着，刷新/重启都还在） */
export type LastScan = {
  kind: 'source' | 'tag'
  name: string
  found: number
  added: number
  updated: number
  skipped: number
  failed: number
}

export type Source = {
  id: number
  path: string
  enabled: number
  last_scan_at: string
  /** 上次扫描结果；null = 还没扫过 */
  last_scan?: LastScan | null
  count: number
  /** '' 普通源目录；'upload' 内置上传目录（可改路径、不可删除） */
  kind?: string
  editable?: boolean
  deletable?: boolean
}

export type Stats = {
  total: number
  bytes: number
  tagged: number
  untagged: number
  organized: number
  tagged_pending: number
  missing: number
  tags: { id: number; name: string; color: string; count: number }[]
  sources: Source[]
}

/** 某一个文件夹的扫描结果（前端逐目录弹提示用） */
export type ScanDirResult = {
  kind: 'source' | 'tag'
  id: number
  name: string
  path: string
  found: number
  added: number
  updated: number
  skipped: number
  failed: number
}

/** 提交扫描后的回执：排队了没有、排第几个、是不是并入了一个已有的同类任务 */
export type ScanAccepted = {
  task_id: string
  queued: boolean
  position: number
  merged: boolean
  unwritable?: Unwritable[]
}

export type ScanPending = {
  task_id: string
  /** 排第几个（1 = 下一个就跑） */
  position: number
  label: string
  source_ids: number[]
  tag_ids: number[]
  created_at: string
}

/** 目录对「服务用户」不可写：kind 区分是源目录/标签目录/整理根目录 */
export type Unwritable = {
  path: string
  kind: 'source' | 'tag' | 'root' | string
  reason: string
}

/** 某个文件/目录整理失败或跳过的原因 */
export type FailedFile = {
  video_id?: number
  name: string
  error: string
}

export type Task = {
  id: string
  kind: string
  status: 'running' | 'done' | 'error' | 'cancelled'
  total: number
  done: number
  percent: number
  message: string
  result: any
  error: string
  started_at: string
  finished_at: string | null
  /** 扫描类任务：不可写的目录（整理会失败，提前提示） */
  unwritable?: Unwritable[]
}

export type PlanItem = {
  video_id: number
  name: string
  size: number
  duration: number
  tag_id: number
  tag_name: string
  tag_color: string
  from: string
  to: string
  dir: string
  renamed: boolean
  cross_device: boolean
}

/** 按目录汇总的跳过原因：preview 的 blocked、execute 的 skipped_reasons 都是这个形状 */
export type SkipSummary = { path: string; reason: string; count: number }

export type Plan = {
  items: PlanItem[]
  total: number
  total_bytes: number
  skipped: number
  groups: { tag_id: number; tag_name: string; tag_color: string; dir: string; count: number; bytes: number }[]
  /** 源目录 / 标签目标目录对服务用户不可写（不可写目录下的视频整理会失败） */
  unwritable?: Unwritable[]
  /** 因目标目录不可写而整理不了的目录汇总 */
  blocked?: SkipSummary[]
  /** 被挡住的视频数 */
  blocked_count?: number
}

/** 整理执行的结果（POST /api/organize/execute 立即返回的部分） */
export type ExecuteResult = {
  task_id: string
  planned: number
  bytes: number
  /** 目标目录不可写而被跳过的视频数 */
  skipped?: number
  /** 被跳过的目录与原因（按目录汇总） */
  skipped_reasons?: SkipSummary[]
  /** 本次预检发现的不可写目录 */
  unwritable?: Unwritable[]
  /** 被跳过的计划项明细 */
  excluded?: { video_id?: number; name: string; dir?: string; path?: string; reason: string }[]
}

/** 整理任务的 result：moved 个数 + 失败明细 */
export type OrganizeResult = {
  batch_id?: string
  moved?: number
  failed?: FailedFile[]
  /** 后端在 0 成功 / 有失败时把它置成 error，任务 status 随之变成 error */
  task_status?: 'done' | 'error'
  /** 收尾消息：「已移动 X 个，失败 Y 个」/「N 个视频全部整理失败：<原因>」 */
  message?: string
}

export type CacheBucket = { count: number; bytes: number }

export type CacheInfo = {
  thumbs: CacheBucket
  hls: CacheBucket
  total_bytes: number
  data_dir: string
  thumb_dir: string
  hls_dir: string
  /** 转码缓存已用字节（= hls.bytes，单独给出便于画进度条） */
  hls_used_bytes?: number
  /** 转码缓存上限（MB），0 = 不自动清理 */
  hls_limit_mb?: number
  /** 转码缓存最长保留（小时），0 = 不按时间清理 */
  hls_max_age_hours?: number
}

/** POST /api/cache/sweep：清理统计 + 清理后的缓存概况 */
export type CacheSweepResult = CacheInfo & {
  ok?: boolean
  freed_bytes: number
  removed_dirs: number
  kept_dirs: number
  limit_mb: number
  age_hours: number
}


export type HistoryItem = Video & { position: number; watched_at: string }

/**
 * 目录权限探测结论（恢复备份后用）：飞牛的文件授权按应用授予，卸载重装会被回收，
 * 备份文件里没有这层信息，所以导入后要逐目录确认「本应用到底读不读得到」。
 */
export type AccessStatus = 'ok' | 'readonly' | 'denied' | 'missing' | 'blocked' | 'invalid'

export type AccessItem = {
  path: string
  kind: 'source' | 'tag' | 'setting' | string
  label: string
  exists: boolean
  readable: boolean
  writable: boolean
  status: AccessStatus
  reason: string
}

export type ImportResult = {
  ok: boolean
  rejected: { kind: string; path: string; reason: string }[]
  access: AccessItem[]
  applied: {
    settings: string[]
    sources_added: number
    sources_skipped: number
    tags_added: number
    tags_updated: number
    tag_conflicts?: number
  }
  /** 是不是完整备份（带视频库与整理历史） */
  full?: boolean
  /** 同名不同路径、本机又在用的标签：不动它，等用户改名 */
  tag_conflicts?: { name: string; local: string; backup: string; reason: string }[]
  /** 同名标签本机还没用过：目标文件夹采用了备份里的 */
  tag_adopted?: { name: string; from: string; to: string }[]
  restored?: {
    pending?: { pending: number }
    history?: { batches: number; logs: number }
    applied_now?: { matched: number; tagged: number; progress: number; added_at: number; unmatched: number }
  }
  /** 恢复后自动排队的那次全局扫描 */
  scan?: { task_id: string; queued: boolean; position: number | null; merged: boolean } | null
  settings: Record<string, any>
  restart_required: boolean
}

export type DirEntry = { name: string; path: string }

export type EncoderInfo = {
  configured: string
  resolved: string
  label: string
  hardware: boolean
  choices: { name: string; label: string; hw: boolean }[]
}

export type Info = {
  version: string
  data_dir: string
  platform: string
  python: string
  ffmpeg: string
  ffprobe: string
  media_ready: boolean
  encoder?: EncoderInfo
  root_dir: string
  web_dir: string
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

const listeners = new Set<(status: number) => void>()
export function onApiError(fn: (status: number) => void) {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) }
  if (init.body && !(init.body instanceof FormData)) headers['Content-Type'] = 'application/json'
  const res = await fetch(`${withBase('/api')}${path}`, { credentials: 'include', ...init, headers })
  if (res.status === 204) return undefined as T
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = { detail: text }
  }
  if (!res.ok) {
    const msg = data?.detail || `请求失败（${res.status}）`
    if (res.status === 401) listeners.forEach((f) => f(401))
    throw new ApiError(res.status, typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  return data as T
}

const get = <T>(p: string) => request<T>(p)
const post = <T>(p: string, body?: any) =>
  request<T>(p, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
const put = <T>(p: string, body?: any) =>
  request<T>(p, { method: 'PUT', body: body === undefined ? undefined : JSON.stringify(body) })
const patch = <T>(p: string, body?: any) =>
  request<T>(p, { method: 'PATCH', body: JSON.stringify(body) })
const del = <T>(p: string) => request<T>(p, { method: 'DELETE' })

export const api = {
  // 认证
  login: (username: string, password: string, remember = true) =>
    post<{ token: string; user: { id: number; username: string }; must_change_password?: boolean }>('/auth/login', { username, password, remember }),
  logout: () => post<{ ok: boolean }>('/auth/logout'),
  me: () => get<{ user: { id: number; username: string } }>('/auth/me'),
  changePassword: (old_password: string, new_password: string) =>
    post<{ ok: boolean; message: string }>('/auth/password', { old_password, new_password }),
  changeUsername: (username: string) => post<{ ok: boolean; message: string }>('/auth/username', { username }),
  sessions: () => get<{ sessions: { token: string; created_at: string; last_used_at: string; user_agent: string; current: boolean }[] }>('/auth/sessions'),
  revokeAll: () => post<{ ok: boolean }>('/auth/revoke-all'),
  revokeOthers: () => post<{ ok: boolean; revoked: number }>('/auth/revoke-others'),

  // 设置/信息
  settings: () => get<{ settings: Record<string, any>; defaults: Record<string, any> }>('/settings'),
  saveSettings: (patchBody: Record<string, any>) => put<{ ok: boolean; settings: Record<string, any> }>('/settings', patchBody),
  /** 备份：返回下载地址（带 cookie 直接下载 JSON 文件）。full=true 时连视频库与整理历史一起导出 */
  exportSettingsUrl: (full = false) =>
    withBase(full ? '/api/settings/export?full=1' : '/api/settings/export'),
  /** 导入设置：把备份的 JSON 套回来 */
  importSettings: (payload: any) => post<ImportResult>('/settings/import', payload),
  info: () => get<Info>('/info'),
  apkList: () =>
    get<{ version: string; apps: { name: string; abi: string; version: string; size: number; url: string }[]; releases: string }>('/app/apk'),
  stats: () => get<Stats>('/stats'),

  // 源目录
  sources: () => get<{ sources: Source[] }>('/sources'),
  addSource: (path: string) => post<{ ok: boolean; source: Source }>('/sources', { path }),
  removeSource: (id: number) =>
    del<{ ok: boolean; removed: string; videos_removed: number }>(`/sources/${id}`),
  updateSource: (id: number, path: string) => put<{ ok: boolean; source: Source }>(`/sources/${id}`, { path }),
  browse: (path?: string) => get<{ path: string; parent: string | null; dirs: DirEntry[] }>(`/fs/list${path ? `?path=${encodeURIComponent(path)}` : ''}`),
  fsRoots: () => get<{ roots: DirEntry[]; home: string }>('/fs/roots'),
  fsAccess: (paths: (string | { path: string; kind?: string; label?: string })[]) =>
    post<{ items: AccessItem[] }>('/fs/access', { paths }),

  // 扫描/任务
  scan: (body: { source_ids?: number[]; tag_ids?: number[]; full?: boolean } = {}) =>
    post<ScanAccepted>('/scan', body),
  /** 当前扫描队列：正在跑的任务 + 排队等待的任务 */
  scanQueue: () => get<{ running: string | null; pending: ScanPending[] }>('/scan/queue'),
  task: (id: string) => get<Task>(`/tasks/${id}`),
  cancelTask: (id: string) => post<{ ok: boolean }>(`/tasks/${id}/cancel`),

  // 标签
  tags: () => get<{ tags: Tag[] }>('/tags'),
  createTag: (body: { name: string; color?: string; dir_path?: string }) =>
    post<{ ok: boolean; tag: Tag }>('/tags', body),
  updateTag: (id: number, body: Partial<{ name: string; color: string; dir_path: string }>) =>
    put<{ ok: boolean; tag: Tag }>(`/tags/${id}`, body),
  deleteTag: (id: number) => del<{ ok: boolean; released: number }>(`/tags/${id}`),
  /** 拖拽排序：把完整的标签 id 顺序发给服务端，服务端只改 sort_order */
  reorderTags: (ids: number[]) => put<{ ok: boolean; order: number[]; tags: Tag[] }>('/tags/order', { ids }),

  // 视频
  videos: (q: {
    status?: string
    tag?: string | number
    tags?: string
    q?: string
    sort?: string
    order?: string
    limit?: number
    offset?: number
  } = {}) => {
    const sp = new URLSearchParams()
    Object.entries(q).forEach(([k, v]) => {
      if (v !== undefined && v !== '' && v !== null) sp.set(k, String(v))
    })
    const qs = sp.toString()
    return get<{ items: Video[]; total: number; counts: Record<string, number> }>(`/videos${qs ? `?${qs}` : ''}`)
  },
  video: (id: number) => get<Video>(`/videos/${id}`),
  setTag: (id: number, tag_id: number | null) => post<Video>(`/videos/${id}/tag`, { tag_id }),
  renameVideo: (id: number, name: string) => post<Video>(`/videos/${id}/rename`, { name }),
  deleteVideo: (id: number, file = false) => del<{ ok: boolean; file_removed: boolean }>(`/videos/${id}?file=${file ? 1 : 0}`),
  play: (id: number) => get<{ mode: 'direct' | 'hls' | 'missing' | 'error'; url?: string; status?: string; percent?: number; duration?: number; message?: string; warning?: string; reason?: string }>(`/videos/${id}/play`),
  hlsStatus: (id: number, start = 0) =>
    get<{ status: string; percent: number; ready: boolean; finished: boolean; error: string }>(
      `/videos/${id}/hlsstatus${start > 0 ? `?start=${Math.floor(start)}` : ''}`,
    ),

  // 播放历史
  history: (limit = 60) => get<{ items: HistoryItem[] }>(`/history?limit=${limit}`),
  saveHistory: (id: number, position: number, duration: number) =>
    post<{ ok: boolean }>(`/videos/${id}/history`, { position, duration }),
  deleteHistory: (id: number) => del<{ ok: boolean }>(`/history/${id}`),
  clearHistory: () => del<{ ok: boolean }>('/history'),

  // 整理
  preview: (body: { tag_ids?: number[]; video_ids?: number[] } = {}) => post<Plan>('/organize/preview', body),
  execute: (body: { tag_ids?: number[]; video_ids?: number[] } = {}) =>
    post<ExecuteResult>('/organize/execute', body),
  records: (limit = 50) => get<{ items: { id: string; created_at: string; undone: number; note: string; files: number; dirs: string[] }[] }>(`/organize/records?limit=${limit}`),
  undo: (batchId: string) => post<{ restored: number; failed: { name: string; error: string }[] }>(`/organize/undo/${batchId}`),

  // 缓存
  cache: () => get<CacheInfo>('/cache'),
  clearCache: (target: 'all' | 'hls' | 'thumbs' = 'all') =>
    post<{ ok: boolean; freed_bytes: number } & CacheInfo>('/cache/clear', { target }),
  /** 立即清理超额/过期的转码缓存 */
  sweepCache: () => post<CacheSweepResult>('/cache/sweep'),

  // 上传
  upload: (file: File, dir: string, tagId?: number | null) => {
    const fd = new FormData()
    fd.append('file', file)
    fd.append('dir', dir)
    if (tagId) fd.append('tag_id', String(tagId))
    return request<{ ok: boolean; video: Video; path: string }>('/upload', { method: 'POST', body: fd })
  },
}

/** 轮询任务直到结束 */
export async function waitTask(id: string, onTick?: (t: Task) => void, timeoutMs = 10 * 60 * 1000): Promise<Task> {
  const end = Date.now() + timeoutMs
  for (;;) {
    const t = await api.task(id)
    onTick?.(t)
    if (t.status !== 'running') return t
    if (Date.now() > end) throw new ApiError(408, '任务超时')
    await new Promise((r) => setTimeout(r, 350))
  }
}

export function fmtDur(sec?: number): string {
  const s = Math.max(0, Math.round(sec || 0))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const ss = s % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(ss)}` : `${m}:${pad(ss)}`
}

export function fmtSize(bytes?: number): string {
  const b = bytes || 0
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(2)} GB`
  if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(1)} MB`
  if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`
  return `${b} B`
}

export function basename(p: string): string {
  return p.split(/[\\/]/).filter(Boolean).pop() || p
}

export function fmtTime(iso?: string): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d.getTime())) return iso
  const pad = (n: number) => String(n).padStart(2, '0')
  const today = new Date()
  const sameDay = d.toDateString() === today.toDateString()
  const hm = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  if (sameDay) return `今天 ${hm}`
  return `${d.getMonth() + 1}-${pad(d.getDate())} ${hm}`
}
