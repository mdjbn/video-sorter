<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Icon from '../components/Icon.vue'
import DirPicker from '../components/DirPicker.vue'
import GrantAccess from '../components/GrantAccess.vue'
import { api, fmtDur, fmtSize, fmtTime, waitTask, type CacheInfo, type FailedFile, type OrganizeResult, type SkipSummary, type HistoryItem, type Plan, type LastScan, type PlanItem, type ScanDirResult, type ScanPending, type Source, type Stats, type Tag, type Unwritable, type Video, type AccessItem } from '../api'
import { withBase, mediaUrl } from '../base'
import { isFnosHost, pickDirFromHost } from '../fnos'
import { toast, toastEach } from '../toast'
import { openOnboarding } from '../onboard'
import { nextThemeMode, setThemeMode, themeMode, THEME_LABEL, type ThemeMode } from '../theme'
import '../styles/manage.css'

const props = defineProps<{ user?: { username: string } | null }>()
const router = useRouter()

type View = 'overview' | 'library' | 'tags' | 'organize' | 'history' | 'settings' | 'account' | 'about'
const view = ref<View>('overview')
const navOpen = ref(false)   // 窄屏抽屉导航
const VIEW_TITLE: Record<View, string> = {
  overview: '概览', library: '视频库', tags: '标签管理', organize: '整理',
  history: '播放历史', settings: '设置', account: '登录管理', about: '关于项目',
}
const views: { id: View; label: string; icon: string; group?: string }[] = [
  { id: 'overview', label: '概览', icon: 'grid' },
  { id: 'library', label: '视频库', icon: 'film' },
  { id: 'tags', label: '标签管理', icon: 'tag' },
  { id: 'organize', label: '整理', icon: 'move' },
  { id: 'history', label: '播放历史', icon: 'clock', group: '记录与设置' },
  { id: 'settings', label: '设置', icon: 'settings' },
  { id: 'account', label: '登录管理', icon: 'shield' },
  { id: 'about', label: '关于项目', icon: 'info' },
]

const tags = ref<Tag[]>([])
const stats = ref<Stats | null>(null)
const sources = ref<Source[]>([])
const records = ref<any[]>([])
const history = ref<HistoryItem[]>([])
const info = ref<any>(null)
const sessions = ref<any[]>([])
const busy = ref(false)

const counts = reactive({ lib: 0, tags: 0, org: 0, hist: 0 })
const username = computed(() => props.user?.username || 'admin')
const initial = computed(() => (username.value[0] || 'A').toUpperCase())

async function loadTags() {
  tags.value = (await api.tags()).tags
  counts.tags = tags.value.length
}
async function loadStats() {
  stats.value = await api.stats()
  counts.org = stats.value.tagged_pending || 0
}
async function loadSources() { sources.value = (await api.sources()).sources }
async function loadRecords() {
  try { records.value = (await api.records()).items } catch { records.value = [] }
}
async function loadHistory() {
  try { history.value = (await api.history(200)).items } catch { history.value = [] }
  counts.hist = history.value.length
}
async function loadInfo() {
  try { info.value = await api.info() } catch { info.value = null }
}
async function loadSessions() {
  try { sessions.value = (await api.sessions()).sessions } catch { sessions.value = [] }
}

/* ---------------- 设置 / 备份 / 导入 ---------------- */
const setForm = reactive({
  root_dir: '',
  upload_dir: '',
  theme: 'auto',
  transcode: true,
  // 显卡转码总开关：开 = 自动探测显卡（auto），关 = 强制只用 CPU（libx264）
  transcode_gpu: true,
  transcode_encoder: 'auto',
  transcode_preset: 'veryfast',
  transcode_jobs: 2,
  thumb_position: 0,
  scan_workers: 3,
  discovery: true,
  discovery_port: 38080,
  port: 8080,
  host: '0.0.0.0',
  // 转码缓存（HLS 分片）自动清理：上限 MB，0 = 不自动清理
  hls_cache_limit_mb: 4096,
  // 缓存最长保留小时数，0 = 不按时间清理
  hls_cache_max_age_hours: 168,
})
const setLoading = ref(false)
const setSaving = ref(false)
const setRestart = ref(false)
const importing = ref(false)
const importInput = ref<HTMLInputElement | null>(null)

// 「用显卡/不用显卡」由上面的开关表达，这里只列具体的编码器（不含 auto）
const encoderOptions = computed(() => {
  const list = info.value?.encoder?.choices || []
  // 「自动」这一项必须留着：GPU 开关打开、但还没指定具体编码器时，库里存的就是 auto。
  // 之前把 auto 过滤掉了，下拉框找不到对应选项就显示成空白（看着像根本没设置）。
  const auto = list.find((e: { name: string }) => e.name === 'auto')
    || { name: 'auto', label: '自动（优先用显卡）', hw: false }
  const concrete = list.filter((e: { name: string }) => e.name !== 'auto')
  if (concrete.length) return [auto, ...concrete]
  return [auto, { name: 'libx264', label: 'CPU（libx264）', hw: false }]
})

/** 显卡开关 → 实际保存的编码器：关 = libx264，开 = 原来选的硬件编码器或 auto */
function encoderFromGpu() {
  if (!setForm.transcode_gpu) return 'libx264'
  return setForm.transcode_encoder === 'libx264' ? 'auto' : setForm.transcode_encoder
}

function setGpu(on: boolean) {
  setForm.transcode_gpu = on
  if (!on) setForm.transcode_encoder = 'libx264'
  else if (setForm.transcode_encoder === 'libx264') setForm.transcode_encoder = 'auto'
}

// 「当前使用」以服务端实际探测结果为准；关掉显卡开关时就直接显示 CPU
const encNow = computed(() => {
  if (!setForm.transcode_gpu) return 'CPU（libx264）'
  return info.value?.encoder?.label || '—'
})

const TRANSCODE_PRESETS = [
  { v: 'ultrafast', label: '最快（体积大）' },
  { v: 'veryfast', label: '很快（默认）' },
  { v: 'faster', label: '较快' },
  { v: 'medium', label: '均衡' },
  { v: 'slow', label: '慢（体积小）' },
]
// 同时转码任务数：一路 1080p CPU 编码就吃满四核，所以默认给 2；0 = 不限
const TRANSCODE_JOBS = [
  { v: 1, label: '1 路（最省资源）' },
  { v: 2, label: '2 路（默认）' },
  { v: 3, label: '3 路' },
  { v: 4, label: '4 路' },
  { v: 0, label: '不限（机器强再选）' },
]
const THEME_OPTIONS: { v: ThemeMode; label: string }[] = [
  { v: 'auto', label: '跟随系统' },
  { v: 'light', label: '浅色' },
  { v: 'dark', label: '深色' },
]

/* ---------------- 转码缓存上限 ---------------- */
// 0 = 不自动清理。默认 4 GB / 7 天，和转码分片一集几百 MB 的量级对得上。
const HLS_LIMITS = [
  { v: 0, label: '不自动清理' },
  { v: 1024, label: '1 GB' },
  { v: 2048, label: '2 GB' },
  { v: 4096, label: '4 GB（默认）' },
  { v: 8192, label: '8 GB' },
  { v: 16384, label: '16 GB' },
]
const HLS_MAX_AGE = [
  { v: 0, label: '不按时间清理' },
  { v: 72, label: '3 天' },
  { v: 168, label: '7 天（默认）' },
  { v: 720, label: '30 天' },
]
const cacheInfo = ref<CacheInfo | null>(null)
const cacheLoading = ref(false)
const sweeping = ref(false)

async function loadCache() {
  cacheLoading.value = true
  try {
    cacheInfo.value = await api.cache()
  } catch {
    cacheInfo.value = null
  } finally {
    cacheLoading.value = false
  }
}
const hlsUsedBytes = computed(() => cacheInfo.value?.hls?.bytes || 0)
const hlsLimitBytes = computed(() => (setForm.hls_cache_limit_mb || 0) * 1024 * 1024)
const cacheUsageText = computed(() => {
  const used = `已用 ${fmtSize(hlsUsedBytes.value)}`
  if (!setForm.hls_cache_limit_mb) return `${used} / 上限 不限制`
  return `${used} / 上限 ${setForm.hls_cache_limit_mb >= 1024 ? (setForm.hls_cache_limit_mb / 1024) + ' GB' : setForm.hls_cache_limit_mb + ' MB'}`
})
// 超出上限的占比，用来给用量条上色（>100% 说明还没触发清理或正在清理）
const cachePct = computed(() => {
  const lim = hlsLimitBytes.value
  if (!lim) return 0
  return Math.min(100, Math.round((hlsUsedBytes.value / lim) * 100))
})
const cacheOver = computed(() => !!hlsLimitBytes.value && hlsUsedBytes.value > hlsLimitBytes.value)

async function sweepCache() {
  if (sweeping.value) return
  sweeping.value = true
  try {
    const r = await api.sweepCache()
    const freed = fmtSize(r.freed_bytes || 0)
    toast(r.freed_bytes
      ? `已清理 ${r.removed_dirs} 个转码缓存，释放 ${freed}`
      : `没有需要清理的缓存（保留 ${r.kept_dirs} 个）`)
    await loadCache()
  } catch (e: any) {
    toast(e?.message || '清理缓存失败', true)
  } finally {
    sweeping.value = false
  }
}

async function loadSettings() {
  setLoading.value = true
  try {
    const r = await api.settings()
    const s = r.settings || {}
    setForm.root_dir = s.root_dir || ''
    setForm.upload_dir = s.upload_dir || ''
    setForm.theme = themeMode.value || s.theme || 'auto'
    setForm.transcode = s.transcode !== false
    setForm.transcode_encoder = s.transcode_encoder || 'auto'
    setForm.transcode_gpu = setForm.transcode_encoder !== 'libx264'
    setForm.transcode_preset = s.transcode_preset || 'veryfast'
    setForm.transcode_jobs = typeof s.transcode_jobs === 'number' ? s.transcode_jobs : 2
    setForm.thumb_position = Number(s.thumb_position ?? 0)
    setForm.scan_workers = Number(s.scan_workers ?? 3)
    setForm.discovery = s.discovery !== false
    setForm.discovery_port = Number(s.discovery_port ?? 38080)
    setForm.port = Number(s.port ?? 8080)
    setForm.host = s.host || '0.0.0.0'
    // 缓存上限：老版本没有这两个键，按默认 4 GB / 7 天显示
    const limMb = Number(s.hls_cache_limit_mb ?? cacheInfo.value?.hls_limit_mb ?? 4096)
    const ageH = Number(s.hls_cache_max_age_hours ?? cacheInfo.value?.hls_max_age_hours ?? 168)
    setForm.hls_cache_limit_mb = Number.isFinite(limMb) ? limMb : 4096
    setForm.hls_cache_max_age_hours = Number.isFinite(ageH) ? ageH : 168
  } catch (e: any) {
    toast(e?.message || '读取设置失败', true)
  } finally {
    setLoading.value = false
  }
}
async function saveSettingsAll() {
  setSaving.value = true
  try {
    const r: any = await api.saveSettings({
      root_dir: setForm.root_dir.trim(),
      upload_dir: setForm.upload_dir.trim(),
      theme: setForm.theme,
      transcode: setForm.transcode,
      transcode_encoder: encoderFromGpu(),
      transcode_preset: setForm.transcode_preset,
      transcode_jobs: setForm.transcode_jobs,
      thumb_position: Number(setForm.thumb_position) || 0,
      scan_workers: Math.max(1, Math.min(16, Number(setForm.scan_workers) || 3)),
      discovery: setForm.discovery,
      discovery_port: Math.max(1, Math.min(65535, Number(setForm.discovery_port) || 38080)),
      hls_cache_limit_mb: Math.max(0, Number(setForm.hls_cache_limit_mb) || 0),
      hls_cache_max_age_hours: Math.max(0, Number(setForm.hls_cache_max_age_hours) || 0),
    })
    setRestart.value = !!r.restart_required
    setThemeMode(setForm.theme as ThemeMode)
    toast('设置已保存')
    await Promise.all([loadSettings(), loadSources(), loadInfo(), loadCache()])
  } catch (e: any) {
    toast(e?.message || '保存失败', true)
  } finally {
    setSaving.value = false
  }
}
function downloadBackup(full: boolean) {
  // 同源下载，登录 cookie 会一起带上
  const a = document.createElement('a')
  a.href = api.exportSettingsUrl(full)
  a.download = ''
  document.body.appendChild(a)
  a.click()
  a.remove()
  toast(full ? '已导出完整备份（含视频库与整理历史）' : '已导出配置文件（不含视频库）')
}
function backupSettings() {
  downloadBackup(true)
}
function backupSettingsOnly() {
  downloadBackup(false)
}
/* 恢复备份后的目录授权引导（飞牛的 ACL 不在备份里，卸载重装后要重新申请） */
const importIssues = ref<{ name: string; local: string; backup: string; reason: string }[]>([])
const grantOpen = ref(false)
const grantItems = ref<AccessItem[]>([])
const NEEDS_AUTH = new Set(['denied', 'readonly', 'blocked'])
function onGrantRefresh(items: AccessItem[]) {
  grantItems.value = items
  if (!items.some((i) => NEEDS_AUTH.has(i.status))) void Promise.all([loadSources(), loadTags(), loadStats()])
}

function pickImportFile() {
  importInput.value?.click()
}
async function onImportFile(e: Event) {
  const el = e.target as HTMLInputElement
  const file = el.files?.[0]
  el.value = ''
  if (!file) return
  importing.value = true
  try {
    const text = await file.text()
    let payload: any
    try {
      payload = JSON.parse(text)
    } catch {
      throw new Error('这个文件不是 JSON，可能选错了')
    }
    const r = await api.importSettings(payload)
    const a = r.applied
    const restored = r.restored || {}
    const pending = restored.pending?.pending || 0
    const hist = restored.history || { batches: 0, logs: 0 }
    const parts = [
      a.settings.length ? `设置 ${a.settings.length} 项` : '',
      a.sources_added ? `新增源目录 ${a.sources_added} 个` : '',
      a.sources_skipped ? `已存在源目录 ${a.sources_skipped} 个` : '',
      a.tags_added ? `新增标签 ${a.tags_added} 个` : '',
      a.tags_updated ? `更新标签 ${a.tags_updated} 个` : '',
      pending ? `视频记录 ${pending} 条` : '',
      hist.batches ? `整理历史 ${hist.batches} 批` : '',
    ].filter(Boolean)
    importIssues.value = r.tag_conflicts || []
    const access = r.access || []
    const blocked = access.filter((i) => NEEDS_AUTH.has(i.status))
    const scanNote = r.scan ? '，已开始扫描（扫完自动把标签和进度贴回视频）' : ''
    if (blocked.length) {
      grantItems.value = access
      grantOpen.value = true
      toast(`导入完成，但有 ${blocked.length} 个目录需要授权${scanNote}`)
    } else {
      toast(parts.length ? `导入完成：${parts.join('、')}${scanNote}` : '导入完成，没有需要变更的内容')
    }
    setRestart.value = !!r.restart_required
    const importedTheme = r.settings?.theme
    if (importedTheme && ['light', 'dark', 'auto'].includes(importedTheme)) setThemeMode(importedTheme as ThemeMode)
    await Promise.all([loadSettings(), loadSources(), loadTags(), loadStats(), loadInfo()])
  } catch (err: any) {
    toast(err?.message || '导入失败', true)
  } finally {
    importing.value = false
  }
}
const themeKeyPreview = computed(() => setForm.theme)
function pickTheme(v: ThemeMode) {
  setForm.theme = v
  setThemeMode(v) // 立即生效，保存时再同步到服务端
}

function go(v: View) {
  navOpen.value = false
  view.value = v
  if (v === 'library') loadLibrary()
  if (v === 'organize') loadPlan()
  if (v === 'history') loadHistory()
  if (v === 'settings') { loadSettings(); loadInfo(); loadCache() }
  if (v === 'account') loadSessions()
  if (v === 'about') loadInfo()
}

/* ---------------- 扫描 ---------------- */
const scan = reactive({ running: false, percent: 0, text: '' })
type ScanPayload = { source_ids?: number[]; tag_ids?: number[] }

/* 排队中的扫描（服务端串行执行，同一时刻只跑一个）。
   以前这里用 scan.running 直接挡住第二次点击，但手机 App、另一个标签页、
   直接调接口都绕得过去，服务端又没有互斥——两个扫描同时写库会撞
   videos.path 的唯一约束，整轮报 IntegrityError。现在改成提交即排队。 */
const scanQueue = ref<ScanPending[]>([])
let queueTimer: number | undefined

function queueHint(): string {
  const n = scanQueue.value.length
  if (!n) return ''
  return `排队中 ${n} 个扫描任务`
}

async function refreshQueue() {
  try {
    const r = await api.scanQueue()
    scanQueue.value = r.pending || []
  } catch {
    /* 队列接口失败不该打扰用户，下次轮询再来 */
  }
}

/* ---------------- 扫描面板（页头常驻按钮展开） ---------------- */
// 一次扫描的逐目录结果，留在面板里给用户回看（toast 会飘走，这里不飘）
const scanPanel = ref(false)
type ScanHistoryItem = {
  at: string
  label: string
  dirs: ScanDirResult[]
  added: number
  updated: number
  missing: number
  failed: number
}
const scanHistory = ref<ScanHistoryItem[]>([])

/** 角标数字：正在扫 + 排队中的总条数（也就是「还有几件事没干完」） */
const scanBadge = computed(() => (scan.running ? 1 : 0) + scanQueue.value.length)

/** 一条目录结果的说明文字，如「源文件夹 inbox：新增 3、更新 1」 */
function dirResultText(d: ScanDirResult): string {
  const kind = d.kind === 'tag' ? '标签' : '源文件夹'
  const bits: string[] = []
  if (d.added) bits.push(`新增 ${d.added}`)
  if (d.updated) bits.push(`更新 ${d.updated}`)
  if (d.failed) bits.push(`失败 ${d.failed}`)
  if (!bits.length) bits.push(d.skipped ? `无变化（${d.skipped} 个）` : '没有视频')
  return `${kind}「${d.name}」扫完：${bits.join('、')}`
}

/** 「新增 2」这种短结果，用在行上的「扫于 今天 15:30 · 新增 2」 */
function shortScanResult(ls?: LastScan | null): string {
  if (!ls) return ''
  const bits: string[] = []
  if (ls.added) bits.push(`新增 ${ls.added}`)
  if (ls.updated) bits.push(`更新 ${ls.updated}`)
  if (ls.failed) bits.push(`失败 ${ls.failed}`)
  if (bits.length) return bits.join(' ')
  return ls.skipped ? '无变化' : '没有视频'
}

/** 面板/角标上的短状态 */
const scanStateText = computed(() => {
  if (scan.running) return scan.text || '正在扫描…'
  if (scanQueue.value.length) return `排队中 ${scanQueue.value.length} 个`
  return '空闲'
})

/** 扫描任务结束后把排队列表刷新一下（同时兜住「别的标签页排的队」） */
function pollQueue() {
  window.clearInterval(queueTimer)
  queueTimer = window.setInterval(() => {
    if (!document.hidden) void refreshQueue()
  }, 4000)
}

/* ---------------- 目录不可写（整理会失败）的提前提示 ---------------- */
// 两处来源：扫描任务对象上的 unwritable、整理预览里的 unwritable，合并去重
const unwritable = ref<Unwritable[]>([])
const unwDismissed = ref(false)   // 「知道了」：本次会话内不再显示（只活在内存里）
const unwOpen = ref(false)        // 「详情」展开
const unwHint = computed(() => {
  const list = unwritable.value
  if (!list.length) return ''
  const head = list.slice(0, 2).map((u) => u.path).join('、')
  const more = list.length > 2 ? ` 等 ${list.length} 个` : ''
  return `有 ${list.length} 个目录对服务用户不可写，整理会失败：${head}${more}`
})
const showUnw = computed(() => unwritable.value.length > 0 && !unwDismissed.value)

function mergeUnwritable(list: Unwritable[] | undefined | null) {
  if (!Array.isArray(list) || !list.length) return
  const seen = new Set(unwritable.value.map((u) => `${u.kind}|${u.path}`))
  const next = [...unwritable.value]
  for (const u of list) {
    if (!u || !u.path) continue
    const k = `${u.kind}|${u.path}`
    if (seen.has(k)) continue
    seen.add(k)
    next.push({ path: u.path, kind: u.kind || 'source', reason: u.reason || '' })
  }
  unwritable.value = next
}
function dismissUnw() {
  unwDismissed.value = true
  unwOpen.value = false
}

async function runScan(payload: ScanPayload = {}) {
  // 不再在这里挡第二次点击：服务端会排队串行执行，点几次都不会把库写坏。
  // 只提示一下「已排队」，免得用户以为没点上。
  scan.running = true; scan.percent = 0; scan.text = '准备扫描…'
  try {
    const { task_id, unwritable: scanUnw, queued, position, merged } = await api.scan(payload)
    mergeUnwritable(scanUnw)
    if (merged) {
      toast('同样的扫描已经在队列里了，等它跑完')
      return
    }
    if (queued && position > 1) {
      scan.text = `已排队，前面还有 ${position - 1} 个扫描`
      toast(`已排队（第 ${position} 个），前面的扫描跑完就轮到它`)
    }
    void refreshQueue()
    let sawUnwritable = false
    const task = await waitTask(task_id, (t) => {
      scan.percent = t.percent || 0
      scan.text = t.message || `扫描中 ${t.done}/${t.total}`
      // 扫描任务对象上也可能带 unwritable，出现就并进提示条
      if (t.unwritable?.length) {
        sawUnwritable = true
        mergeUnwritable(t.unwritable)
      }
    })
    if (!sawUnwritable) mergeUnwritable((task as any).unwritable)
    const r: any = task.result || {}
    const added = Number(r.added ?? 0)
    const removed = Number(r.missing ?? 0)
    scan.text = `扫描完成：新增 ${added}，更新 ${r.updated ?? 0}，移除 ${removed}`
    // 每个文件夹单独弹一条：用户想知道「哪个目录、扫到几个」，
    // 汇总成一句就看不出来了。用 toastEach 逐条播放，避免互相顶掉。
    const dirs: ScanDirResult[] = Array.isArray(r.dirs) ? r.dirs : []
    for (const d of dirs) toastEach(dirResultText(d))
    const bits: string[] = []
    if (added) bits.push(`新增 ${added} 个`)
    if (removed) bits.push(`移除 ${removed} 个`)
    // 末尾再补一条总账（逐目录都报了，这条给个整体数）
    toastEach(bits.length ? `扫描完成，共${bits.join('、')}视频` : '扫描完成，没有变化')
    if (dirs.length) {
      scanHistory.value.unshift({
        at: new Date().toISOString(),
        label: (task as any).label || '扫描',
        dirs,
        added,
        updated: Number(r.updated ?? 0),
        missing: removed,
        failed: Number(r.failed ?? 0),
      })
      scanHistory.value = scanHistory.value.slice(0, 8)
    }
    markLibStale()
    await Promise.all([loadStats(), loadSources(), loadTags()])
    if (view.value === 'library') await loadLibrary(true)
    if (view.value === 'organize') await loadPlan()
  } catch (e: any) {
    toast(e?.message || '扫描失败', true)
  } finally {
    scan.running = false
    setTimeout(() => { scan.percent = 0; scan.text = '' }, 6000)
    void refreshQueue()
  }
}
// 标签行内的「扫描」：只扫这个标签对应的文件夹
function scanTag(id: number) {
  void runScan({ tag_ids: [id] })
}
const newSource = ref('')
async function addSource() {
  const p = newSource.value.trim()
  if (!p) return
  try {
    const r = await api.addSource(p)
    newSource.value = ''
    await Promise.all([loadSources(), loadStats()])
    const sid = (r && r.source && r.source.id) || 0
    if (sid) {
      // 新加的文件夹马上扫一遍，不然得手动点「扫描」才能看到里面的视频
      toast('已添加源文件夹，正在扫描…')
      void runScan({ source_ids: [sid] })
    } else {
      toast('已添加源文件夹')
    }
  } catch (e: any) { toast(e?.message || '添加失败', true) }
}
async function removeSource(id: number) {
  try {
    const r = await api.removeSource(id)
    markLibStale()
    await Promise.all([loadSources(), loadStats()])
    // 正停在视频库就立刻刷新，别让被删掉的片子还挂在网格里
    if (view.value === 'library') await loadLibrary(true)
    const n = Number(r?.videos_removed ?? 0)
    toast(n > 0 ? `已移除源文件夹，删掉 ${n} 个视频` : '已移除源文件夹')
  } catch (e: any) { toast(e?.message || '移除失败', true) }
}

/* ---------------- 视频库 ---------------- */
const lib = reactive({ status: 'all', tags: new Set<number>(), q: '', mode: 'grid' as 'grid' | 'list' })
const videos = ref<Video[]>([])
const sel = reactive(new Set<number>())
// 视频库分两组展示：还在源文件夹里的 / 已按标签整理到标签文件夹的
const sourceVideos = computed(() => videos.value.filter((v) => !v.organized))
const organizedVideos = computed(() => videos.value.filter((v) => v.organized))
type LibKey = 'source' | 'organized'
// 分组内筛选：纯前端过滤，只影响视频库这两张卡片的展示，不影响播放列表
const libPick = reactive<Record<LibKey, number | 'all'>>({ source: 'all', organized: 'all' })
// 两张卡片固定大小：一屏最多 4 行卡片，超出部分在卡片内部滚动
const LIB_MAX_ROWS = 4
const LIB_GAP = 13
const libH = reactive<Record<LibKey, { rowH: number; cols: number; full: number }>>({
  source: { rowH: 0, cols: 0, full: 0 },
  organized: { rowH: 0, cols: 0, full: 0 },
})
const libBodies: Partial<Record<LibKey, HTMLElement | null>> = {}

function normPath(p: string) { return (p || '').replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase() }
function srcLabel(s: Source) {
  if (s.kind === 'upload') return '手机上传'
  const seg = normPath(s.path).split('/').filter(Boolean)
  return seg[seg.length - 1] || s.path
}
function inSource(v: Video, s: Source) {
  const base = normPath(s.path)
  if (!base) return false
  const p = normPath(v.path)
  return p === base || p.startsWith(base + '/')
}
const libGroups = computed(() => {
  const base: { k: LibKey; title: string; icon: string; desc: string; items: Video[] }[] = [
    { k: 'source', title: '源文件夹', icon: 'folder', desc: '还没整理，文件仍在源文件夹里', items: sourceVideos.value },
    { k: 'organized', title: '标签文件夹', icon: 'tag', desc: '已整理，文件已移动到标签对应的文件夹', items: organizedVideos.value },
  ]
  return base.map((g) => {
    const pick = libPick[g.k]
    const opts: { k: number | 'all'; label: string; n: number; color?: string; title?: string }[] = [
      { k: 'all', label: '全部', n: g.items.length },
    ]
    if (g.k === 'source') {
      for (const s of sources.value) {
        const n = g.items.filter((v) => inSource(v, s)).length
        if (n) opts.push({ k: s.id, label: srcLabel(s), n, title: s.path })
      }
    } else {
      for (const t of tags.value) {
        const n = g.items.filter((v) => v.tag_id === t.id).length
        if (n) opts.push({ k: t.id, label: t.name, n, color: t.color })
      }
    }
    const items = pick === 'all'
      ? g.items
      : g.k === 'source'
        ? g.items.filter((v) => {
            const s = sources.value.find((x) => x.id === pick)
            return s ? inSource(v, s) : false
          })
        : g.items.filter((v) => v.tag_id === pick)
    return { ...g, total: g.items.length, items, opts }
  })
})
const libLoading = ref(false)

function pickLibFilter(k: LibKey, v: number | 'all') {
  libPick[k] = v
  resetLibScroll(k)
  nextTick(() => measureLib(k))
}
function bindLibBody(k: LibKey, el: any) {
  libBodies[k] = el as HTMLElement | null
  if (el) (el as HTMLElement).scrollTop = libScroll[k]
  measureLib(k)
}
// 量出卡片高度与每行几列：高度 = 行数 × 卡片高 + 行间距。
// 列数直接从 grid-template-columns 算（不用量每个卡片的 top），这样窗口化只渲染几行也能算准。
function measureLib(k?: LibKey) {
  for (const key of (k ? [k] : (['source', 'organized'] as LibKey[]))) {
    const el = libBodies[key]
    if (!el) continue
    const grid = el.querySelector<HTMLElement>('.grid')
    const card = el.querySelector<HTMLElement>('.vcard')
    if (!grid || !card) {
      libH[key].rowH = 0; libH[key].cols = 0; libH[key].full = 0
      continue
    }
    const cols = (getComputedStyle(grid).gridTemplateColumns || '').split(' ').filter(Boolean).length || 1
    const rowH = card.offsetHeight
    libH[key].rowH = rowH
    libH[key].cols = cols
    libH[key].full = rowH
  }
}

// 窗口化：几千个视频时不能一次性把它们全渲染出来（每张卡片都要加载一张缩略图）。
// 只渲染滚动窗口内的几行，用 padding-top 顶出前面的行占位。
const LIB_OVERSCAN = 1
const libScroll = reactive<Record<LibKey, number>>({ source: 0, organized: 0 })
let libScrollRaf = 0
const libPendingScroll = { source: 0, organized: 0 }

function libViewport(k: LibKey, items: Video[]) {
  const s = libH[k]
  if (!s.rowH || !s.cols) return { items, pad: 0, totalH: 0 }
  const rows = Math.min(Math.max(1, Math.ceil(items.length / s.cols)), LIB_MAX_ROWS)
  const bodyH = rows * s.rowH + (rows - 1) * LIB_GAP
  const pitch = s.rowH + LIB_GAP
  const top = Math.max(0, libScroll[k])
  const firstRow = Math.max(0, Math.floor(top / pitch) - LIB_OVERSCAN)
  const lastRow = Math.floor((top + bodyH) / pitch) + LIB_OVERSCAN
  const start = firstRow * s.cols
  const end = Math.min(items.length, (lastRow + 1) * s.cols)
  const pad = start ? firstRow * pitch : 0
  const allRows = Math.max(1, Math.ceil(items.length / s.cols))
  const totalH = allRows * s.rowH + (allRows - 1) * LIB_GAP
  return { items: items.slice(start, Math.max(end, start)), pad, totalH }
}

const libViews = computed(() => {
  const out = {} as Record<LibKey, { items: Video[]; pad: number; totalH: number }>
  for (const g of libGroups.value) out[g.k] = libViewport(g.k, g.items)
  return out
})

function onLibScroll(k: LibKey, e: Event) {
  libPendingScroll[k] = (e.target as HTMLElement).scrollTop
  if (libScrollRaf) return
  libScrollRaf = requestAnimationFrame(() => {
    libScrollRaf = 0
    libScroll.source = libPendingScroll.source
    libScroll.organized = libPendingScroll.organized
  })
}

function resetLibScroll(k?: LibKey) {
  for (const key of (k ? [k] : (['source', 'organized'] as LibKey[]))) {
    libPendingScroll[key] = 0
    libScroll[key] = 0
    const el = libBodies[key]
    if (el) el.scrollTop = 0
  }
}
// 卡片高度按「这个分组一共多少视频」算，不看当前筛选结果 —— 筛选时卡片大小不跟着跳
function libBodyStyle(k: LibKey, total: number) {
  const s = libH[k]
  const style: Record<string, string> = {}
  if (!s.rowH || !s.cols) return style
  const rows = Math.min(Math.max(1, Math.ceil(total / s.cols)), LIB_MAX_ROWS)
  style.height = `${rows * s.rowH + (rows - 1) * LIB_GAP}px`
  style['--lib-card-h'] = `${s.rowH}px`
  return style
}
watch([videos, sources, tags, () => lib.mode, () => [libPick.source, libPick.organized]],
  () => nextTick(() => measureLib()))

const libChips = computed<any[]>(() => {
  const base = [
    { k: 'all', label: '全部' },
    { k: 'untagged', label: '未打标签' },
    { k: 'tagged', label: '待整理' },
    { k: 'organized', label: '已整理' },
  ]
  return [...base.map((b) => ({ ...b, v: b.k, on: lib.status === b.k && lib.tags.size === 0 })),
    ...tags.value.map((t) => ({ k: `tag:${t.id}`, label: t.name, v: t.name, on: lib.tags.has(t.id), color: t.color }))]
})
function chipClick(c: any) {
  if (c.k.startsWith('tag:')) {
    // 标签多选：点一次加入、再点移除（取并集），状态筛选清空
    const id = Number(c.k.slice(4))
    if (lib.tags.has(id)) lib.tags.delete(id)
    else lib.tags.add(id)
    lib.status = 'all'
  } else {
    lib.status = c.k
    lib.tags.clear()
  }
  resetLibScroll()
  loadLibrary()
}
// 视频库缓存：几千个视频时每次切页签都重新拉全量（几 MB JSON）会很卡，
// 所以只在「第一次打开 / 数据变了 / 换个筛选」时才请求；切回来直接用内存里的。
const libCache = reactive({ key: '', loaded: false, at: 0 })
function libQueryKey() {
  return [lib.status, [...lib.tags].sort().join(','), lib.q.trim()].join('|')
}
function markLibStale() {
  libCache.loaded = false
}
async function loadLibrary(force = false) {
  const key = libQueryKey()
  if (!force && libCache.loaded && libCache.key === key && videos.value.length) {
    return
  }
  libLoading.value = true
  try {
    const r = await api.videos({
      status: lib.status,
      tags: lib.tags.size ? [...lib.tags].join(',') : undefined,
      q: lib.q.trim() || undefined,
      sort: 'added', order: 'desc', limit: 0,
    })
    videos.value = r.items
    counts.lib = ((r.counts as any)?.total) || r.items.length
    libCache.key = key
    libCache.loaded = true
    libCache.at = Date.now()
  } catch (e: any) { toast(e?.message || '加载失败', true) }
  finally { libLoading.value = false }
}
let libTimer: any = null
watch(() => lib.q, () => { clearTimeout(libTimer); libTimer = setTimeout(loadLibrary, 260) })
function toggleSel(id: number) { sel.has(id) ? sel.delete(id) : sel.add(id) }
async function bulkTag(tagId: number) {
  if (!sel.size) return
  busy.value = true
  try {
    await Promise.all([...sel].map((id) => api.setTag(id, tagId)))
    toast(`已为 ${sel.size} 个视频打标签`)
    sel.clear()
    await Promise.all([loadLibrary(true), loadStats(), loadTags()])
  } catch (e: any) { toast(e?.message || '操作失败', true) }
  finally { busy.value = false }
}
function openVideo(v: Video) { router.push({ path: '/', query: { v: String(v.id) } }) }

/* ---------------- 上传（与手机端共用同一个上传目录） ---------------- */
type UploadItem = { name: string; pct: number; state: 'run' | 'ok' | 'err'; msg?: string }
const uploads = ref<UploadItem[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
function pickFiles() { fileInput.value?.click() }
function clearUploads() { uploads.value = uploads.value.filter((u) => u.state === 'run') }
function errText(text: string): string {
  try { const j = JSON.parse(text); return j.detail || j.error || '上传失败' } catch { return '上传失败' }
}
function uploadOne(f: File): Promise<void> {
  return new Promise((resolve) => {
    const item: UploadItem = { name: f.name, pct: 0, state: 'run' }
    uploads.value.unshift(item)
    const fd = new FormData()
    fd.append('file', f)
    const xhr = new XMLHttpRequest()
    xhr.open('POST', withBase('/api/upload'))
    xhr.withCredentials = true
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) item.pct = Math.round((e.loaded / e.total) * 100) }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) { item.pct = 100; item.state = 'ok' }
      else { item.state = 'err'; item.msg = errText(xhr.responseText) }
      resolve()
    }
    xhr.onerror = () => { item.state = 'err'; item.msg = '网络错误'; resolve() }
    xhr.send(fd)
  })
}
async function onFiles(ev: Event) {
  const input = ev.target as HTMLInputElement
  const files = Array.from(input.files || [])
  input.value = ''
  if (!files.length) return
  try {
    for (const f of files) await uploadOne(f)
    const ok = uploads.value.filter((u) => u.state === 'ok').length
    toast(`上传完成 ${ok} 个，正在刷新视频库`)
    await Promise.all([loadLibrary(true), loadStats()])
  } catch (e: any) { toast(e?.message || '上传失败', true) }
}

/* ---------------- 删除视频（单个 / 批量） ---------------- */
const delVideo = reactive({ show: false, ids: [] as number[], names: [] as string[] })
const delFile = ref(false)
function openDelVideo(ids: number[], names: string[]) {
  delVideo.ids = ids
  delVideo.names = names
  delFile.value = false
  delVideo.show = true
}
async function doDelVideo() {
  const ids = [...delVideo.ids]
  if (!ids.length) return
  delVideo.show = false
  busy.value = true
  try {
    const withFile = delFile.value
    for (const id of ids) await api.deleteVideo(id, withFile)
    sel.clear()
    toast(withFile ? `已删除 ${ids.length} 个视频（含文件）` : `已删除 ${ids.length} 条记录`)
    await Promise.all([loadLibrary(true), loadStats(), loadTags()])
  } catch (e: any) { toast(e?.message || '删除失败', true) }
  finally { busy.value = false }
}

/* ---------------- 标签管理 ---------------- */
const tagModal = reactive({ show: false, id: 0, name: '', color: '#35d18a', dir: '', saving: false })
const TAG_COLORS = [
  '#f4a259', '#ef5b7b', '#4cc9f0', '#9b8cff',
  '#8d98a8', '#35d18a', '#f2c14e', '#ef7d4f',
  '#e76f51', '#2a9d8f', '#457b9d', '#b5179e',
]

/* ---------- 标签行内编辑（不弹卡片） ---------- */
interface TagDraft { name: string; color: string; dir_path: string }
const tagDrafts = reactive<Record<number, TagDraft>>({})
const tagState = reactive<Record<number, 'idle' | 'saving' | 'saved' | 'err'>>({})
const colorPop = reactive<{ id: number | null }>({ id: null })
const saveTimers: Record<number, ReturnType<typeof setTimeout>> = {}

function draftOf(t: Tag): TagDraft {
  if (!tagDrafts[t.id]) {
    tagDrafts[t.id] = { name: t.name, color: t.color || TAG_COLORS[0], dir_path: t.dir_path || '' }
  }
  return tagDrafts[t.id]
}
function normalizeHex(v: string): string {
  let s = (v || '').trim()
  if (!s) return ''
  if (!s.startsWith('#')) s = '#' + s
  if (/^#[0-9a-fA-F]{3}$/.test(s)) s = '#' + s.slice(1).split('').map((c) => c + c).join('')
  return /^#[0-9a-fA-F]{6}$/.test(s) ? s.toLowerCase() : ''
}
function queueSave(id: number) {
  clearTimeout(saveTimers[id])
  tagState[id] = 'idle'
  saveTimers[id] = setTimeout(() => void saveTagInline(id), 500)
}
async function saveTagInline(id: number) {
  const d = tagDrafts[id]
  if (!d) return
  const name = d.name.trim()
  if (!name) { tagState[id] = 'err'; return }
  tagState[id] = 'saving'
  try {
    await api.updateTag(id, { name, color: d.color, dir_path: d.dir_path.trim() })
    tagState[id] = 'idle'
    toast('已保存')
    await loadTags()
  } catch (e) {
    tagState[id] = 'err'
    toast((e as Error).message || '保存失败', true)
  }
}
function toggleColorPop(id: number) { colorPop.id = colorPop.id === id ? null : id }
function setColor(id: number, c: string) {
  const t = tags.value.find((x) => x.id === id)
  if (!t) return
  draftOf(t).color = c
  void saveTagInline(id)
  colorPop.id = null
}
function onColorPicker(id: number, e: Event) {
  const t = tags.value.find((x) => x.id === id)
  if (!t) return
  draftOf(t).color = (e.target as HTMLInputElement).value
  queueSave(id)
}
function onHexInput(id: number, e: Event) {
  const t = tags.value.find((x) => x.id === id)
  if (!t) return
  draftOf(t).color = (e.target as HTMLInputElement).value
  queueSave(id)
}
function closeColorPop(e: MouseEvent) {
  const el = e.target as HTMLElement
  if (el.closest('.color-pop') || el.closest('.dot-btn')) return
  colorPop.id = null
}
function openTag(t?: Tag) {
  tagModal.id = t?.id || 0
  tagModal.name = t?.name || ''
  tagModal.color = t?.color || TAG_COLORS[0]
  tagModal.dir = t?.dir_path || ''
  tagModal.show = true
}
async function saveTag() {
  if (!tagModal.name.trim()) return toast('请填写标签名称', true)
  tagModal.saving = true
  const creating = !tagModal.id
  try {
    let newId = 0
    if (tagModal.id) await api.updateTag(tagModal.id, { name: tagModal.name.trim(), color: tagModal.color, dir_path: tagModal.dir.trim() })
    else {
      const r = await api.createTag({ name: tagModal.name.trim(), color: tagModal.color, dir_path: tagModal.dir.trim() })
      newId = (r && r.tag && r.tag.id) || 0
    }
    tagModal.show = false
    await Promise.all([loadTags(), loadStats()])
    if (creating && newId) {
      // 新标签的文件夹里可能已经躺着整理好的视频，马上扫一次让它出现在库里
      toast('已创建标签，正在扫描文件夹…')
      void runScan({ tag_ids: [newId] })
    } else {
      toast(tagModal.id ? '已保存标签' : '已创建标签')
    }
  } catch (e: any) { toast(e?.message || '保存失败', true) }
  finally { tagModal.saving = false }
}
const delTag = reactive({ show: false, tag: null as Tag | null })
async function doDelTag() {
  if (!delTag.tag) return
  try {
    await api.deleteTag(delTag.tag.id)
    delTag.show = false
    await Promise.all([loadTags(), loadStats()])
    toast('已删除标签，相关视频已回落为未打标签')
  } catch (e: any) { toast(e?.message || '删除失败', true) }
}

/* ---------------- 标签拖拽排序 ---------------- */
const drag = reactive({ id: 0, on: false, moved: false })
let dragStartScroll = 0
let dragBusy = false

/** 记录每一行当前的屏幕位置，供 FLIP 动画算位移 */
function captureRowTops(): Map<number, number> {
  const tops = new Map<number, number>()
  document.querySelectorAll<HTMLElement>('.rows > .trow').forEach((el) => {
    const id = Number(el.dataset.tagId || 0)
    if (id) tops.set(id, el.getBoundingClientRect().top)
  })
  return tops
}

/** 让「让位」的行从旧位置滑到新位置，而不是瞬间跳过去 */
function playRowMove(before: Map<number, number>) {
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  document.querySelectorAll<HTMLElement>('.rows > .trow').forEach((el) => {
    const id = Number(el.dataset.tagId || 0)
    const oldTop = before.get(id)
    if (oldTop == null) return
    const dy = oldTop - el.getBoundingClientRect().top
    if (Math.abs(dy) < 1) return
    if (reduce) return
    el.animate(
      [{ transform: `translateY(${dy}px)` }, { transform: 'translateY(0)' }],
      { duration: 190, easing: 'cubic-bezier(.22,.72,.28,1)' },
    )
  })
}

function onDragHandleDown(e: PointerEvent, id: number) {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  e.preventDefault()
  drag.id = id
  drag.on = true
  drag.moved = false
  dragStartScroll = window.scrollY
  document.body.style.userSelect = 'none'
  window.addEventListener('pointermove', onDragMove, { passive: false })
  window.addEventListener('pointerup', onDragEnd)
  window.addEventListener('pointercancel', onDragEnd)
}

/** 指针经过某一行的一半时就把这一行让位，实现「拖到哪插到哪」的实时预览（带滑动动画） */
async function onDragMove(e: PointerEvent) {
  if (!drag.on || dragBusy) return
  e.preventDefault()
  const rowsEl = document.querySelector<HTMLElement>('.rows')
  if (!rowsEl) return
  const rows = Array.from(rowsEl.querySelectorAll<HTMLElement>(':scope > .trow'))
  if (!rows.length) return
  // 用 offsetTop（布局位置，不受 FLIP 动画的 transform 影响）判断落点，避免动画期间来回抽搐
  const localY = e.clientY - rowsEl.getBoundingClientRect().top
  let target = rows.length - 1
  for (let i = 0; i < rows.length; i++) {
    const center = rows[i].offsetTop - rowsEl.offsetTop + rows[i].offsetHeight / 2
    if (localY < center) { target = i; break }
  }
  const from = tags.value.findIndex((x) => x.id === drag.id)
  if (from < 0 || target === from) return
  dragBusy = true
  const before = captureRowTops()
  const [item] = tags.value.splice(from, 1)
  tags.value.splice(target, 0, item)
  drag.moved = true
  await nextTick()
  playRowMove(before)
  dragBusy = false
}

async function onDragEnd() {
  window.removeEventListener('pointermove', onDragMove)
  window.removeEventListener('pointerup', onDragEnd)
  window.removeEventListener('pointercancel', onDragEnd)
  document.body.style.userSelect = ''
  window.scrollTo({ top: dragStartScroll })
  if (!drag.on) return
  const moved = drag.moved
  drag.on = false
  drag.moved = false
  if (!moved) return
  try {
    const r = await api.reorderTags(tags.value.map((t) => t.id))
    tags.value = r.tags
    toast('标签顺序已保存')
  } catch (e) {
    toast((e as Error).message || '保存标签顺序失败', true)
    await loadTags()
  }
}

/* ---------------- 目录选择器 ---------------- */
type PickTarget =
  | { kind: 'source' }
  | { kind: 'tag'; id: number }
  | { kind: 'tagModal' }
  | { kind: 'setting'; key: 'root_dir' | 'upload_dir' }

const picker = reactive({ open: false, start: '', target: null as PickTarget | null })

function startDirOf(t: PickTarget): string {
  if (t.kind === 'source') return ''
  if (t.kind === 'tag') {
    const tag = tags.value.find((x) => x.id === t.id)
    return (tag && (tagDrafts[t.id]?.dir_path || tag.dir_path)) || ''
  }
  if (t.kind === 'tagModal') return tagModal.dir || ''
  return setForm[t.key] || ''
}

function applyPickedDir(t: PickTarget, path: string) {
  if (t.kind === 'source') newSource.value = path
  else if (t.kind === 'tag') {
    const tag = tags.value.find((x) => x.id === t.id)
    if (!tag) return
    draftOf(tag).dir_path = path
    void saveTagInline(t.id)
  } else if (t.kind === 'tagModal') tagModal.dir = path
  else setForm[t.key] = path
}

async function chooseDir(t: PickTarget) {
  // fnOS 宿主（微应用 iframe）里优先调系统目录选择器；其它环境用内置目录浏览
  if (isFnosHost()) {
    const picked = await pickDirFromHost({ title: '选择文件夹' })
    if (picked !== undefined) {
      if (picked) applyPickedDir(t, picked)
      return
    }
  }
  picker.target = t
  picker.start = startDirOf(t)
  picker.open = true
}

function onDirPicked(path: string) {
  if (picker.target) applyPickedDir(picker.target, path)
}

/* ---------------- 整理 ---------------- */
const plan = ref<Plan | null>(null)
// 预览里被「目标目录不可写」挡住的视频数，整理页侧栏提示用
const planBlocked = ref(0)
const planLoading = ref(false)
const selTags = reactive(new Set<number>())
const orgInit = ref(false)
const orgRun = reactive({
  running: false, percent: 0, text: '',
  // 上次整理的结果明细
  moved: 0,
  failed: [] as FailedFile[],
  skipped: 0,
  skipReasons: [] as SkipSummary[],
  errText: '',
  detailOpen: true,
})

const planGroups = computed(() => {
  const items = plan.value?.items || []
  const map = new Map<number, { tag_id: number; name: string; color: string; dir: string; items: PlanItem[] }>()
  for (const it of items) {
    const g = map.get(it.tag_id) || { tag_id: it.tag_id, name: it.tag_name, color: it.tag_color, dir: it.dir, items: [] }
    g.items.push(it); map.set(it.tag_id, g)
  }
  return [...map.values()]
})
const selItems = computed(() => (plan.value?.items || []).filter((i) => selTags.has(i.tag_id)))
const selBytes = computed(() => selItems.value.reduce((a, b) => a + (b.size || 0), 0))
const planDirs = computed(() => new Set(selItems.value.map((i) => i.dir)).size)

async function loadPlan() {
  planLoading.value = true
  try {
    plan.value = await api.preview()
    // 预览里带了「目标目录不可写」就直接并进顶部提示条（整理会失败）
    mergeUnwritable(plan.value?.unwritable)
    if (plan.value?.blocked_count) planBlocked.value = plan.value.blocked_count
    if (!orgInit.value) {
      selTags.clear()
      for (const g of planGroups.value) selTags.add(g.tag_id)
      orgInit.value = true
    }
    // 已不存在的分组自动取消勾选
    for (const id of [...selTags]) if (!planGroups.value.some((g) => g.tag_id === id)) selTags.delete(id)
  } catch (e: any) { toast(e?.message || '预览失败', true) }
  finally { planLoading.value = false }
}
function toggleTag(id: number) { selTags.has(id) ? selTags.delete(id) : selTags.add(id) }
function selectAll(b: boolean) {
  selTags.clear()
  if (b) for (const g of planGroups.value) selTags.add(g.tag_id)
  orgInit.value = true
}
async function runOrganize() {
  if (!selTags.size || orgRun.running) return
  orgRun.running = true; orgRun.percent = 0; orgRun.text = '准备移动…'
  try {
    const r = await api.execute({ tag_ids: [...selTags] })
    // 执行前预检就发现目标目录不可写：先并进顶部提示条（含被跳过的视频数）
    mergeUnwritable(r.unwritable)
    const task = await waitTask(r.task_id, (t) => {
      orgRun.percent = t.percent || 0
      orgRun.text = t.message || '正在移动…'
    })
    const res = (task.result || {}) as OrganizeResult
    const failed: FailedFile[] = Array.isArray(res.failed) ? res.failed : []
    // 被跳过的视频数：执行响应里的 skipped 最准（planned 已扣掉跳过项），结果里没有这个字段
    const skippedNum = Number(r.skipped ?? 0) || 0
    orgRun.failed = failed
    orgRun.skipReasons = Array.isArray(r.skipped_reasons) ? r.skipped_reasons : []
    orgRun.skipped = skippedNum
    orgRun.moved = Number(res.moved ?? r.planned ?? 0)
    // 全部失败时后端把任务 status 置成 error，error 里就是「N 个视频全部整理失败：<原因>」
    orgRun.errText = task.status === 'error' ? (task.error || res.message || '整理失败') : ''

    if (task.status === 'error') {
      orgRun.text = orgRun.errText
      orgRun.detailOpen = true
      toast(orgRun.errText, true)
    } else {
      orgRun.text = res.message || `完成：移动 ${orgRun.moved} 个，失败 ${failed.length} 个`
      let msg = res.message || (failed.length
        ? `已移动 ${orgRun.moved} 个，失败 ${failed.length} 个`
        : `整理完成，移动 ${orgRun.moved} 个视频`)
      if (skippedNum > 0) msg += `，跳过 ${skippedNum} 个（目标目录不可写）`
      if (failed.length || skippedNum > 0) orgRun.detailOpen = true
      toast(msg, failed.length > 0 || skippedNum > 0)
    }
    orgInit.value = false
    markLibStale()
    await Promise.all([loadPlan(), loadStats(), loadRecords(), loadTags()])
    if (view.value === 'library') await loadLibrary(true)
  } catch (e: any) {
    const msg = e?.message || '整理失败'
    orgRun.errText = msg
    orgRun.detailOpen = true
    toast(msg, true)
  }
  finally {
    orgRun.running = false
    setTimeout(() => { orgRun.percent = 0 }, 6000)
  }
}
async function undo(batchId: string) {
  try {
    await api.undo(batchId)
    toast('已撤销这批整理')
    await Promise.all([loadPlan(), loadStats(), loadRecords(), loadTags()])
  } catch (e: any) { toast(e?.message || '撤销失败', true) }
}

/* ---------------- 历史 ---------------- */
async function delHist(videoId: number) {
  try {
    await api.deleteHistory(videoId)
    // 删掉播放记录 = 续播进度一起没了，视频库里的进度条也要跟着消失
    await Promise.all([loadHistory(), loadLibrary(true)])
  } catch (e: any) { toast(e?.message || '删除失败', true) }
}
async function clearHist() {
  try {
    await api.clearHistory()
    await Promise.all([loadHistory(), loadLibrary(true)])
    toast('已清空播放历史')
  }
  catch (e: any) { toast(e?.message || '清空失败', true) }
}
function histPct(h: any) { return h.duration ? Math.min(100, Math.round((h.position / h.duration) * 100)) : 0 }

/* ---------------- 账号 ---------------- */
const acc = reactive({ username: '', oldPass: '', newPass: '', newPass2: '', showPass: false })
const accSaving = ref(false)
async function savePassword() {
  if (!acc.oldPass || !acc.newPass) return toast('请填写当前密码与新密码', true)
  if (acc.newPass.length < 6) return toast('新密码至少 6 位', true)
  if (acc.newPass !== acc.newPass2) return toast('两次输入的新密码不一致', true)
  accSaving.value = true
  try {
    await api.changePassword(acc.oldPass, acc.newPass)
    acc.oldPass = acc.newPass = acc.newPass2 = ''
    toast('密码已修改，其他设备的登录已失效')
    await loadSessions()
  } catch (e: any) { toast(e?.message || '修改失败', true) }
  finally { accSaving.value = false }
}
async function saveUsername() {
  const n = acc.username.trim()
  if (!n) return toast('请输入用户名', true)
  try {
    await api.changeUsername(n)
    toast('用户名已修改')
    await loadSessions()
  } catch (e: any) { toast(e?.message || '修改失败', true) }
}
async function revokeAll() {
  try { await api.revokeAll(); await loadSessions(); toast('已退出全部设备') }
  catch (e: any) { toast(e?.message || '操作失败', true) }
}
async function revokeOthers() {
  try {
    const r = await api.revokeOthers()
    await loadSessions()
    toast(r.revoked ? `已退出其它设备（${r.revoked} 个）` : '没有其它设备在登录')
  } catch (e: any) { toast(e?.message || '操作失败', true) }
}
// 把 User-Agent 粗解析成「系统 · 浏览器」，够区分设备就行，不引库
function deviceLabel(ua: string) {
  if (!ua) return '未知设备'
  // 手机 App 自己报的 UA：VideoSorter-App/1.5.2 (Android 13; M2104K10AC; abc123)
  const app = ua.match(/VideoSorter-App\/[\d.]+ \(([^;]+); ([^;]+);/)
  if (app) return `${app[2].trim()} · App`
  const s = ua.toLowerCase()
  let os = ''
  if (s.includes('windows')) os = 'Windows'
  else if (s.includes('android')) os = 'Android'
  else if (s.includes('iphone') || s.includes('ipad') || s.includes('ios')) os = 'iOS'
  else if (s.includes('mac os')) os = 'macOS'
  else if (s.includes('linux')) os = 'Linux'
  let br = ''
  if (s.includes('okhttp')) br = 'App'
  else if (s.includes('edg/')) br = 'Edge'
  else if (s.includes('chrome') || s.includes('crios')) br = 'Chrome'
  else if (s.includes('firefox') || s.includes('fxios')) br = 'Firefox'
  else if (s.includes('safari')) br = 'Safari'
  return [os, br].filter(Boolean).join(' · ') || '未知设备'
}
const logoutModal = ref(false)
const appDl = reactive({
  show: false,
  loading: false,
  apps: [] as { name: string; abi: string; version: string; size: number; url: string }[],
  releases: 'https://github.com/mdjbn/video-sorter/releases/latest',
  version: '',
})
async function openAppDl() {
  appDl.show = true
  if (appDl.apps.length) return
  appDl.loading = true
  try {
    const r = await api.apkList()
    appDl.apps = r.apps
    appDl.releases = r.releases
    appDl.version = r.version
  } catch {
    /* 拿不到列表就只显示 GitHub 入口 */
  } finally {
    appDl.loading = false
  }
}
async function doLogout() {
  try { await api.logout() } catch {}
  location.reload()
}

function cycleTheme() { setThemeMode(nextThemeMode()) }
const themeTitle = computed(() => `切换主题 · 当前：${THEME_LABEL[themeMode.value]}`)

/* ---------------- 更新日志（关于页只显示最近 5 条） ---------------- */
const LOGS: { v: string; text: string }[] = [
  { v: '1.5.3', text: '手机 App 三处观感修复：视频库右上角的图标按钮在浅色主题下不再有亮斑；播放页和视频库切换时画面跟着一起淡入淡出，不再突然出现或消失；播放页进度条右边的时间改成白色（浅色主题下原来几乎看不清）。' },
  { v: '1.5.2', text: '登录记录不再越堆越多——同一个浏览器重复登录只保留一条，30 天没动过的记录自动清掉；「已登录的设备」显示成「Windows · Chrome」「Redmi Note 10 Pro · App」这样的名字，按钮从「全部退出」改成「退出其它设备」，只踢别人、自己不掉线。手机 App 现在会报自己的机型和版本，两台手机不会再互相顶下线。' },
  { v: '1.5.1', text: '设置页「完整备份」和「导入」两个按钮样式统一——原来一个是灰底、一个是描边，看着像两种不同级别的操作，现在与设置页其它按钮一致。' },
  { v: '1.5.0', text: '备份升级为「完整备份」——除了设置、源文件夹和标签，还把视频库（每个视频的标签、播放进度、加入时间）和整理历史一起导出；恢复完自动扫一次全库，把标签和进度贴回扫到的视频上——只补空的，不会盖掉你后来改过的标签；同名标签指向不同目录时，本机已经在用的会提示你先改名，没用过的直接采用备份里的目录；恢复来的整理记录不能撤销。只想要配置的还有「仅导出配置」。' },
  {
    v: '1.4.16',
    text: '恢复设置备份后会自动检查目录权限：飞牛的文件授权按应用授予、不在备份里（卸载重装会被回收），导入完直接列出没有权限的目录，点一下就能向飞牛申请授权（桌面里是系统授权面板，浏览器里是飞牛授权确认页），授权完自动复查。',
  },
  { v: '1.4.15', text: '修复 1.4.14 安装包起不来的问题——打包时把运行时依赖的版本固定住（fastapi / uvicorn），并在打包流程里加了一道冒烟自检（用打好的依赖真起一次服务、请求一次 /api/health），避免再把不匹配的依赖打进安装包。' },
  { v: '1.4.14', text: '文件接口按飞牛用户 UID 复核 ACL——列目录、加源文件夹、播放/下载要「读」，写上传目录、改源目录、整理到标签目录要「写」；权限由飞牛网关注入的用户身份判定，不再只看应用自身鉴权。直连 IP+端口的老用法不受影响。' },
  { v: '1.4.13', text: '按飞牛应用开发规范做的打包与交互加固——桌面图标按规范出 64×64（原来 256×256 在大图标列表里会被拉伸）；生命周期脚本不再写死安装路径，改成从 TRIM_* 环境变量或脚本自身位置推导（手动执行也不会再报 unbound variable），status 明确用 0/3 退出码；文件选择器带上「我的文件 / 其他共享 / 收藏」侧边栏分组，目录浏览新增「刷新」按钮。' },
  { v: '1.4.12', text: '网页里也能用飞牛文件选择器了——直接用浏览器打开应用时，点「选择文件夹」会弹出飞牛系统的授权页，选完自动回到原处（不再整页跳走、丢掉正在填的内容）；被授权的文件夹之后在应用里就能正常浏览、扫描、整理。飞牛只授权你选中的那一个文件夹，所以内置目录浏览到这一层就停住并说明原因，想往上浏览请重新选它的上一级。' },
  { v: '1.4.11', text: '目录选择器接上飞牛自带的文件选择器：在飞牛桌面里点「选择文件夹」会弹出系统的文件选择器，选中的文件夹会由飞牛授权给本应用，之后就能正常浏览、扫描、整理你自己的文件夹（此前应用没有权限读 /vol1 下的用户目录，点开任何存储空间都提示「没有读取权限」）；内置目录浏览里也加了同一个入口，并说明为什么要用它；修掉首次使用引导里序号没有在圆圈正中间的问题。' },
  { v: '1.4.10', text: '开箱更干净：新装不再预置「旅行 / 美食 / 运动 / 学习 / 待整理」这五个标签，标签由你自己建；目录选择器里只列真正的存储空间（不再混进 /vol01、/vol02 这类系统盘上的空目录），应用自己的数据目录和标签目录也不再摆出来；进到存储空间里之后「上一级」能点，一路可以回到最外层；第一次打开应用会弹一次使用流程（设置页右上角「使用流程」可以再看）。' },
  { v: '1.4.9', text: '修掉内置目录浏览器被弹窗盖住（比如「新建标签」里点选择，选择器出现在弹窗后面，点不到）；目录输入框的示例路径改成 fnOS 的 /vol1；播放页「默认整理路径」不再显示编造的绝对路径。' },
  { v: '1.4.8', text: '恢复飞牛系统的文件选择器：1.4.5 把应用改成普通 iframe（安装包 manifest 的 micro_app 关了），飞牛桌面就不给 iframe 注入宿主桥接，「选择文件夹」因此点了没反应；现在重新按微应用挂载，系统选择器恢复可用，取不到桥接时仍自动回退到内置目录浏览。' },
  { v: '1.4.7', text: '修掉「选择文件夹」点了没反应：从 1.4.5 起应用以普通 iframe 挂在飞牛桌面里，宿主不再给第三方应用开目录选择桥接，前端一直等一个永远不会回来的握手，所以按钮毫无反应；现在握手限时 1.2 秒，超时自动改用应用内置的目录浏览（只列存储池里的目录）。同时修掉重新构建网页端后仍返回旧 index.html 导致整页 404 的问题。' },
  { v: '1.4.6', text: '文件接口只做存储池内的路径：目录选择器、添加源文件夹/标签目标文件夹、上传目录、设置导入都只接受存储池（/vol1…）里的绝对路径，系统根目录、/etc、/tmp 既列不出来也加不进去；../ 穿越、%2e%2e 编码、目录前缀伪装、指向池外的符号链接都会被拒。升级前已经在用的目录照旧可用。' },
  { v: '1.4.5', text: '桌面图标改走飞牛统一网关：用 HTTPS 域名打开飞牛桌面时，视频整理能直接在窗口里打开，不再白屏（原因是 HTTPS 页面不允许内嵌 HTTP 服务）；网关模式下视频播放、上传、下载 App 也都正常。应用包名改为 com.videosorter.app，从 1.4.1 升级需要先卸载旧版再装（卸载时选「保留数据」）。直连 IP+端口、手机 App、Windows 桌面端访问方式完全不变。' },
  { v: '1.4.1', text: '首次使用更安全：默认口令 admin / admin1234 登录后，会先要求设置自己的密码，改完才让进（网页和手机 App 都一样）；上传加了两道路径校验，文件名里的 ../ 和奇怪的目录参数会被挡掉。' },
  { v: '1.4.0', text: '手机 App 适配平板设备：跟随设备旋转（手机也不再锁竖屏）；横屏时视频库变成多列网格；设置页改成「左边导航 + 右边内容」的主从分栏，上传下载也在右侧直接展开；整理页改成左右两栏，左边勾选标签组、右边看目标路径与视频清单；各页面内容限宽居中，底部弹层限宽。' },
  { v: '1.3.9', text: '扫描不再互相打架：同时点好几次扫描会排队、一个跑完再跑下一个，不会再出现「唯一约束冲突」这种失败；排队中的任务可以取消，重复点同一个扫描不会重复排队而是直接复用。源文件夹和标签的目标文件夹都加了检查——源文件夹之间不能重叠、也不能放进标签目录里，标签目录不能放进源文件夹里、标签之间也不能重叠，标签的目标文件夹改成必填（建标签时会自动预填一个建议路径）。每个源文件夹和每个标签现在各自记录「上次扫描时间 + 结果」，扫完还会逐条告诉你每个目录发现了多少、有没有变化。设置页改成两列独立排布，卡片不会再被拉成一样高、中间留一大片空白；顺手修好「开了 GPU 转码后编码器下拉框显示空白」的问题。' },
  { v: '1.3.8', text: '手机 App 视频库更好用了：不再分「源文件夹 / 标签文件夹」两段卡片，所有视频排成一条连续列表；右上角新增排序按钮，可以按添加时间、文件名、时长、文件大小排序，同一个字段再点一次就在升序和降序之间切换。服务默认同时监听 IPv4 和 IPv6，家里宽带给的 IPv6 地址可以直接访问，不用再在路由器上折腾「只通 IPv4」的映射；机器没开 IPv6 时照旧只用 IPv4，不影响启动。' },
  { v: '1.3.7', text: '手机 App 体验改进：视频库来回切页不再跳回顶部（滚动位置会保留）；播放页点标签不再有点击水波，点下即亮；标签顺序可以在「设置 → 标签管理」里用每行右侧的上下箭头调整，点一下立刻保存；播放页右下角新增全屏按钮，横屏观看时只留视频，轻点屏幕或暂停会唤出标题、标签和进度条，返回键即可退出全屏；按住进度条预览时如果视频正好播完，不再直接跳到下一个，而是停在结尾，松手后从滑块位置继续播放。' },
  { v: '1.3.6', text: '整理失败会明确报错了：整批都没搬成功时不再假装「已完成」，而是标成失败并写清原因（例如「2 个视频全部整理失败：源文件已不存在」），网页和 App 里都能展开看到每个文件失败的原因；整理前先检查目标文件夹能不能写，不能写的目录会提前在视频库顶部和整理页用黄色提示条列出来（写明是哪个目录、为什么不可写），执行时直接跳过这些视频并在结果里说明，不再搬到一半才报错；转码缓存（NAS 上切出来的 HLS 分片）现在有上限也会过期了，默认超过 4 GB 或 7 天没看过就自动清理，设置页新增「缓存」卡片可以改上限、改过期时间，也能一键立即清理；安卓 App 的播放缓存上限从固定 512 MB 改成可选（256 MB / 512 MB / 1 GB / 2 GB / 4 GB），在「设置 → 缓存与储存 → 本机播放缓存」里改，缓存放不下时自动淘汰最久没看的。' },
  { v: '1.3.5', text: '手机 App 优先直连原文件：MKV / TS 容器与 HEVC、AC3、EAC3、FLAC 在手机上能硬解的格式不再走 NAS 转码，直接播原文件（不占 CPU、起播更快），万一某个机型的解码器解不了会自动退回转码；设置页「转码」卡片新增「使用 GPU 转码」开关：打开时有显卡就自动用显卡编码、没驱动或没权限自动回落 CPU，关掉则只用 CPU 编码（功耗低）；新增「设置」页：整理根目录、上传目录、缩略图位置、扫描线程数、转码、局域网发现都可以在网页里改；新增「备份设置 / 导入设置」，把配置、源文件夹、标签一起导出成一个 JSON 文件，换机器或重装后一键还原（导入只补不会删）；关于页的更新日志只显示最近 5 条，完整历史去 GitHub Releases 看；所有填目录的输入框后面多了「选择」按钮，可直接点选文件夹（fnOS 里调系统目录选择器，其它环境用内置目录浏览）。转码默认改用显卡：有 NVIDIA / Intel 核显 / AMD 显卡 / Apple 芯片时优先硬件编码，CPU 时间大幅下降（实测 1080p 快 4～5 倍）、可同时转更多路；没驱动或没权限时自动回落 CPU，不会转码失败；设置页新增「转码编码器」选项（自动 / 指定硬件 / 只用 CPU）并显示当前实际使用的编码器；即使只用 CPU 编码，解码也尽量交给显卡。' },
  { v: '1.3.4', text: 'Windows 桌面端修复「英文等非中文系统启动即崩」（控制台编码打印中文报错导致服务端起不来）；发版自动产出 Windows 安装包（.exe / .msi）；新增 Docker 镜像，同时发布到 Docker Hub 与 GHCR（amd64 / arm64）；安卓安装包改用固定证书签名，以后升级可直接覆盖安装、不用卸载重装（这一版仍需卸载旧包一次）。' },
  { v: '1.3.3', text: '网页端 HLS 播放也会续播了（需要转码的视频不再每次从头播）；整理时文件被占用（如正在播放）会先自动重试两次，仍不行就提示「文件正被占用，请关闭播放器后重试」；全新安装后新增第一个源目录，上传目录会自动跟到「<源目录>/手机上传」；会话列表会标出「当前设备」。' },
  { v: '1.3.2', text: '修复上传目录会自我嵌套（每次重启/新增源目录都多套一层「手机上传」，导致上传的视频散落在多层目录）；升级后启动会自动收敛回一层。' },
  { v: '1.3.1', text: '管理页「下载手机 App」改成强调色按钮，与「扫描全部」统一；窄屏自动显示为「下载 App」。' },
  { v: '1.3.0', text: '顶栏新增「下载手机 App」按钮（可直接从服务器下载安卓安装包）；手机浏览器打开网页端会提示安装 App。' },
  { v: '1.2.0', text: '网页端适配移动设备：窄屏侧栏收成抽屉（左上角菜单），内容单列、统计卡 2×2、标签行自动换行、视频网格自适应，播放页在手机上改为上下布局。' },
  { v: '1.1.4', text: '标签名称框常显边框；目标文件夹框恢复撑满并贴近删除按钮；预设颜色扩到 12 个。' },
  { v: '1.1.3', text: '标签颜色改为小圆角色块并挪到名称右边，目标文件夹输入框收窄。' },
  { v: '1.1.2', text: '标签管理改为行内编辑：名称、颜色、目标文件夹都可以直接在卡片上改（自动保存）；颜色支持自定义取色。' },
  { v: '1.1.1', text: '视频封面改为取每个视频的第一帧（旧封面会自动重建）；概览页四个统计卡片改为 2×2，与标签分布卡片同排、标签分布卡片固定尺寸。' },
  { v: '1.1.0', text: '扫描会同时遍历源文件夹与各标签的目标文件夹；网页端「源文件夹」管理移到视频库页；标签管理页新增扫描按钮；手机端标签管理页也新增扫描按钮。' },
  { v: '1.0.11', text: '整理过的视频重新扫描后仍留在媒体库；视频库按「源文件夹 / 标签文件夹」分组展示。' },
  { v: '1.0.10', text: 'fnOS 安装包：安装向导可选择服务端口；卸载时可选择保留或删除应用数据。' },
  { v: '1.0.9', text: '筛选支持多标签（手机端与网页端都可同时勾选多个标签取并集）；手机端视频库筛选后播放器只播筛选结果，切回视频库筛选状态保留。' },
  { v: '1.0.8', text: '修复网页播放页筛选（切换全部/未打标签/待整理/已整理/标签后列表实时刷新）；安卓播放器新增预加载（预取后 2 个视频开头数据与 HLS 切片，切换起播更快）。' },
  { v: '1.0.7', text: '网页端播放页新增下载按钮；源文件夹管理显示「上传目录」角标且不可删除；视频库支持单条与批量删除（可选同时删除文件）；重新扫描后已删除文件的视频不再出现在视频库与播放列表。' },
  { v: '1.0.6', text: '上传目录纳入源文件夹管理（可改路径、不可删除），扫描覆盖上传目录；网页端新增上传（多文件+进度）与下载；手机端修「删除文件后视频库不刷新」「磁盘文件被删后播放报错」、进度条按住即跟手、长按手势分区、传输历史多选删除、播放记录去重与「视频已删除」标记。' },
  { v: '1.0.5', text: '修复视频封面与视频内容错乱：缩略图按视频 id 命名（原来同一毫秒扫描多个文件会撞名）、封面地址带版本号自动破缓存、历史脏封面自动重建。' },
  { v: '1.0.4', text: '修复窗口较矮时左侧栏底部用户栏被裁切（侧栏导航可滚动、用户栏始终可见）。' },
  { v: '1.0.3', text: '修复 .avi/.wmv 老容器转码失败（copy 失败自动回退完整转码）；静态资源不再被浏览器缓存，升级后立即生效；安卓端真机联调修 12 处。' },
  { v: '1.0.1', text: '关于页展示项目仓库与问题反馈入口；打包信息里的开发者/发布者改为项目作者。' },
  { v: '1.0.0', text: '首个公开版本：扫描源文件夹、播放器打标签、按标签整理并支持撤销、整理预览、播放历史、三档主题；安卓 App、Windows 桌面端、fnOS 应用包。' },
]
const recentLogs = computed(() => LOGS.slice(0, 5))

function onKeydown(e: KeyboardEvent) {
  if (e.key !== 'Escape') return
  // 有弹层时先让弹层处理，这里不跳转
  if (document.querySelector('.modal-mask.show')) return
  router.push('/')
}

onMounted(async () => {
  acc.username = username.value
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('click', closeColorPop)
  window.addEventListener('resize', onResize)
  await Promise.all([loadTags(), loadStats(), loadSources(), loadRecords()])
  counts.lib = stats.value?.total || 0
  // 页面一开就拉一次队列：别的标签页/手机 App 排的队也能看到
  void refreshQueue()
  pollQueue()
})

onBeforeUnmount(() => {
  window.clearInterval(queueTimer)
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('click', closeColorPop)
  window.removeEventListener('resize', onResize)
})
function onResize() {
  if (window.innerWidth > 820) navOpen.value = false
  // 列数变了卡片高度也变，收起高度要重算
  nextTick(() => measureLib())
}
</script>

<template>
  <div class="m-app">
    <div v-if="navOpen" class="nav-mask" @click="navOpen = false" />
    <aside class="m-side" :class="{ open: navOpen }">
      <button class="back-side" @click="router.push('/')">
        <Icon name="chevron-left" :size="16" /><span>返回播放页</span>
      </button>
      <div class="m-nav">
        <template v-for="(v, i) in views" :key="v.id">
          <div v-if="v.group && (i === 0 || views[i - 1].group !== v.group)" class="nav-g">{{ v.group }}</div>
          <button class="nav-item" :class="{ on: view === v.id }" @click="go(v.id)">
            <Icon :name="v.icon" :size="17" /><span>{{ v.label }}</span>
            <i v-if="v.id === 'library'" class="cnt">{{ counts.lib }}</i>
            <i v-else-if="v.id === 'tags'" class="cnt">{{ counts.tags }}</i>
            <i v-else-if="v.id === 'organize' && counts.org" class="cnt">{{ counts.org }}</i>
            <i v-else-if="v.id === 'history' && counts.hist" class="cnt">{{ counts.hist }}</i>
          </button>
        </template>
      </div>
      <div class="m-side-foot">
        <button class="user-row" @click="go('account')">
          <span class="avatar">{{ initial }}</span>
          <span><span class="user-nm">{{ username }}</span><br /><span class="user-sub">单人使用</span></span>
          <span class="logout-mini" title="退出登录" @click.stop="logoutModal = true"><Icon name="logout" :size="15" /></span>
        </button>
      </div>
    </aside>

    <main class="m-main">
      <div class="m-top">
        <button class="nav-toggle" :class="{ open: navOpen }" aria-label="菜单" @click="navOpen = !navOpen">
          <Icon :name="navOpen ? 'close' : 'menu'" :size="18" />
        </button>
        <div class="m-crumb">视频整理 <span style="opacity:.4">/</span> <b>{{ VIEW_TITLE[view] }}</b></div>
        <div class="sp" />
        <button id="btnAppDl" class="btn primary top-cta" title="下载手机 App" @click="openAppDl">
          <Icon name="download" :size="15" /><span class="lbl-long">下载手机 App</span><span class="lbl-short">下载 App</span>
        </button>
        <button
          id="btnScanPanel"
          class="icon-btn scan-btn"
          :class="{ live: scanBadge > 0, on: scanPanel }"
          :title="`扫描进度与排队 · ${scanStateText}`"
          :aria-label="`扫描进度与排队 · ${scanStateText}`"
          @click.stop="scanPanel = !scanPanel"
        >
          <Icon name="refresh" :size="17" />
          <span v-if="scanBadge > 0" class="scan-badge">{{ scanBadge }}</span>
        </button>
        <button id="btnTheme" class="icon-btn" :title="themeTitle" @click="cycleTheme"><Icon :name="themeMode === 'auto' ? 'auto' : themeMode === 'light' ? 'sun' : 'moon'" :size="17" /></button>
      </div>

      <!-- 扫描面板：常驻按钮展开，显示当前进度、排队情况、最近几次逐目录结果 -->
      <div v-if="scanPanel" class="scan-pop" @click.stop>
        <div class="sp-head">
          <Icon name="refresh" :size="14" />
          <b>扫描进度与排队</b>
          <span class="sp-state" :class="{ live: scanBadge > 0 }">{{ scanStateText }}</span>
          <div class="spacer" />
          <button class="icon-act" title="关闭" @click="scanPanel = false"><Icon name="close" :size="14" /></button>
        </div>

        <!-- 正在扫 -->
        <div v-if="scan.running || scan.percent > 0" class="sp-block">
          <div class="sp-row"><span>当前扫描</span><span class="num">{{ Math.round(scan.percent) }}%</span></div>
          <div class="track"><i :style="{ width: scan.percent + '%' }" /></div>
          <div class="sp-note">{{ scan.text || '正在扫描…' }}</div>
        </div>
        <div v-else class="sp-empty">现在没有在扫描</div>

        <!-- 排队 -->
        <div v-if="scanQueue.length" class="sp-block">
          <div class="sp-row"><span>排队中</span><span class="num">{{ scanQueue.length }} 个</span></div>
          <div v-for="q in scanQueue" :key="q.task_id" class="sp-q">
            <span class="q-idx">{{ q.position }}</span>
            <span class="q-label">{{ q.label }}</span>
            <span class="q-what">{{ q.tag_ids.length ? `${q.tag_ids.length} 个标签` : q.source_ids.length ? `${q.source_ids.length} 个源文件夹` : '全部' }}</span>
          </div>
        </div>

        <!-- 最近几次的逐目录结果 -->
        <div v-if="scanHistory.length" class="sp-block">
          <div class="sp-row"><span>最近扫描</span><span class="num">{{ scanHistory.length }} 次</span></div>
          <div v-for="(h, i) in scanHistory" :key="i" class="sp-hist">
            <div class="h-head">
              <span class="h-time">{{ fmtTime(h.at) }}</span>
              <span class="h-sum">新增 {{ h.added }} · 更新 {{ h.updated }}<template v-if="h.missing"> · 移除 {{ h.missing }}</template><template v-if="h.failed"> · 失败 {{ h.failed }}</template></span>
            </div>
            <div v-for="(d, j) in h.dirs" :key="j" class="h-dir">
              <span class="d-kind" :class="d.kind">{{ d.kind === 'tag' ? '标签' : '源' }}</span>
              <span class="d-name">{{ d.name }}</span>
              <span class="d-num">
                <template v-if="d.added">+{{ d.added }}</template>
                <template v-else-if="d.updated">~{{ d.updated }}</template>
                <template v-else-if="d.failed" class="bad">!{{ d.failed }}</template>
                <template v-else>无变化</template>
              </span>
            </div>
          </div>
        </div>
        <div v-else-if="!scan.running && !scanQueue.length" class="sp-empty">还没有扫描记录</div>
      </div>

      <div class="m-scroll">
        <!-- ================= 概览 ================= -->
        <template v-if="view === 'overview'">
          <div class="m-head">
            <div>
              <div class="m-title">概览</div>
              <div class="m-desc">扫描源文件夹与标签文件夹、给视频打标签，然后一键把带标签的视频移动到对应文件夹。源文件夹的新增/移除在「视频库」页。</div>
            </div>
            <div class="sp" />
            <button class="btn primary" @click="runScan()">
              <Icon name="refresh" :size="15" />扫描全部
            </button>
          </div>

          <div class="ov-top">
            <!-- 四个统计卡片：2×2 -->
            <div class="stats">
              <div class="stat" style="--c:rgba(53,209,138,.18)">
                <div class="k">视频总数</div>
                <div class="v">{{ stats?.total ?? 0 }} <small>个</small></div>
                <div class="d">占用 {{ fmtSize(stats?.bytes ?? 0) }}</div>
              </div>
              <div class="stat" style="--c:rgba(244,162,89,.18)">
                <div class="k">待整理</div>
                <div class="v">{{ stats?.tagged_pending ?? 0 }} <small>个</small></div>
                <div class="d">已打标签、还没移动</div>
              </div>
              <div class="stat" style="--c:rgba(155,140,255,.16)">
                <div class="k">已整理</div>
                <div class="v">{{ stats?.organized ?? 0 }} <small>个</small></div>
                <div class="d">已移动到标签文件夹</div>
              </div>
              <div class="stat" style="--c:rgba(76,201,240,.16)">
                <div class="k">未打标签</div>
                <div class="v">{{ stats?.untagged ?? 0 }} <small>个</small></div>
                <div class="d">{{ scan.running ? (scan.text || '正在扫描…') : (queueHint() || '每个文件夹的上次扫描时间见源文件夹 / 标签列表') }}</div>
              </div>
            </div>

            <!-- 标签分布：固定尺寸，与统计卡同一排 -->
            <div class="card dist-card">
              <div class="card-head"><h2>标签分布</h2><div class="sp" /><button class="btn ghost sm" @click="go('tags')">管理标签</button></div>
              <div class="card-body">
                <div v-for="t in stats?.tags || []" :key="t.id" class="dist-row">
                  <span class="dot" :style="{ background: t.color }" />
                  <span class="nm">{{ t.name }}</span>
                  <span class="dist-bar"><i :style="{ width: ((t.count || 0) / Math.max(1, stats?.total || 1)) * 100 + '%', background: t.color }" /></span>
                  <span class="ct">{{ t.count ?? 0 }}</span>
                </div>
                <div v-if="!(stats?.tags || []).length" class="empty">暂无标签</div>
              </div>
            </div>
          </div>

          <div class="card" style="margin-top:14px">
            <div class="card-head"><h2>最近整理</h2><div class="sp" /><button class="btn ghost sm" @click="go('organize')">整理页</button></div>
            <div class="card-body">
              <div v-for="r in records.slice(0, 5)" :key="r.id" class="rec">
                <span class="dot" style="background:var(--accent)" />
                <div class="rt">
                  <b>{{ fmtTime(r.created_at) }} · 移动 {{ r.files ?? r.count ?? 0 }} 个</b>
                  <span>{{ (r.dirs || []).join(' / ') || r.note || '—' }}</span>
                </div>
                <button v-if="!r.undone" class="btn ghost sm" @click="undo(r.id)">撤销</button>
                <span v-else class="badge">已撤销</span>
              </div>
              <div v-if="!records.length" class="empty">还没有整理记录。打上标签后在整理页执行一次。</div>
            </div>
          </div>
        </template>

        <!-- ================= 视频库 ================= -->
        <template v-else-if="view === 'library'">
          <div class="m-head">
            <div>
              <div class="m-title">视频库</div>
              <div class="m-desc">点卡片进入播放页；勾选后可批量打标签。</div>
            </div>
            <div class="sp" />
            <input ref="fileInput" type="file" accept="video/*" multiple hidden @change="onFiles" />
            <button class="btn primary" @click="pickFiles"><Icon name="upload" :size="15" />上传视频</button>
            <button class="btn ghost" @click="runScan()">
              <Icon name="refresh" :size="15" />扫描
            </button>
          </div>
          <!-- 目标目录不可写：提前提示，避免整理时才知道失败 -->
          <div v-if="showUnw" class="unw-bar">
            <Icon name="warn" :size="15" class="uw-i" />
            <div class="uw-main">
              <div class="uw-t">{{ unwHint }}</div>
              <div v-if="unwOpen" class="uw-list">
                <div v-for="(u, i) in unwritable" :key="u.kind + u.path + i" class="uw-row">
                  <span class="uw-k">{{ u.kind === 'tag' ? '标签目录' : u.kind === 'source' ? '源目录' : u.kind === 'root' ? '整理根目录' : '目录' }}</span>
                  <span class="uw-p" :title="u.path">{{ u.path }}</span>
                  <span class="uw-r">{{ u.reason || '服务用户没有写权限' }}</span>
                </div>
              </div>
            </div>
            <button class="btn ghost sm" @click="unwOpen = !unwOpen">{{ unwOpen ? '收起' : '详情' }}</button>
            <button class="uw-x" title="知道了" @click="dismissUnw"><Icon name="close" :size="13" /></button>
          </div>
          <div class="lib-head">
            <label class="search"><Icon name="search" :size="15" /><input v-model="lib.q" placeholder="搜索文件名" spellcheck="false" /></label>
            <div class="chips">
              <button v-for="c in libChips" :key="c.k" class="chip" :class="{ on: c.on }" @click="chipClick(c)">
                <span v-if="c.color" class="dot" :style="{ background: c.color }" />{{ c.label }}
              </button>
            </div>
            <div class="sp" style="flex:1" />
            <div class="seg">
              <button :class="{ on: lib.mode === 'grid' }" @click="lib.mode = 'grid'">网格</button>
              <button :class="{ on: lib.mode === 'list' }" @click="lib.mode = 'list'">列表</button>
            </div>
          </div>
          <div v-if="uploads.length" class="upl">
            <div class="upl-head">
              <Icon name="upload" :size="14" />
              <b>上传到服务器</b>
              <span>文件会存到「源文件夹 → 上传目录」，手机端与网页端共用同一个目录</span>
              <div class="sp" />
              <button class="btn ghost sm" @click="clearUploads">清空</button>
            </div>
            <div v-for="(u, i) in uploads" :key="i" class="upl-row">
              <span class="nm">{{ u.name }}</span>
              <span class="bar"><i :style="{ width: u.pct + '%' }" :class="{ err: u.state === 'err' }" /></span>
              <span class="st" :class="u.state">{{ u.state === 'ok' ? '完成' : u.state === 'err' ? (u.msg || '失败') : u.pct + '%' }}</span>
            </div>
          </div>
          <div class="card" style="margin-bottom:14px">
              <div class="card-head">
                <h2>源文件夹</h2><div class="sp" /><span class="badge">{{ sources.length }} 个</span>
                <button class="btn ghost sm" @click="runScan()">
                  <Icon name="refresh" :size="14" />扫描
                </button>
              </div>
              <div class="card-body">
                <div v-for="s in sources" :key="s.id" class="src-row">
                  <Icon :name="s.kind === 'upload' ? 'upload' : 'folder'" :size="17" :style="{ color: s.kind === 'upload' ? 'var(--accent)' : 'var(--muted-2)' }" />
                  <div class="src-path">
                    <div class="p">
                      {{ s.path }}
                      <span v-if="s.kind === 'upload'" class="up-badge">上传目录</span>
                    </div>
                    <div class="s">
                      {{ s.count ?? 0 }} 个视频 · 上次扫描 {{ s.last_scan_at ? fmtTime(s.last_scan_at) : '从未' }}<template v-if="s.last_scan && shortScanResult(s.last_scan)"> · {{ shortScanResult(s.last_scan) }}</template>
                      <template v-if="s.kind === 'upload'"> · 手机/网页上传都存到这里，可改路径不可删除</template>
                    </div>
                  </div>
                  <button v-if="s.deletable !== false" class="icon-act dg" title="移除" @click="removeSource(s.id)"><Icon name="close" :size="15" /></button>
                </div>
                <div v-if="!sources.length" class="empty">还没有源文件夹，添加一个包含视频的目录。</div>
                <div style="display:flex;gap:8px;margin-top:12px">
                  <input v-model="newSource" class="field" placeholder="/vol1/videos/未整理" spellcheck="false" @keyup.enter="addSource" />
                  <button class="btn ghost dir-btn" title="选择文件夹" @click="chooseDir({ kind: 'source' })">
                    <Icon name="folder" :size="15" /><span class="dir-btn-lbl">选择</span>
                  </button>
                  <button class="btn" @click="addSource">添加</button>
                </div>
                <div class="m-desc" style="font-size:11.5px;margin-top:10px">
                  扫描会同时遍历上面的源文件夹，以及「标签管理」里每个标签的目标文件夹（整理过的视频就存放在那里）。
                </div>
                <div v-if="scan.running || scan.percent > 0 || queueHint()" class="scanbar">
                  <div class="track"><i :style="{ width: scan.percent + '%' }" /></div>
                  <span style="font-size:11.5px;color:var(--muted-2);min-width:120px">{{ scan.text }}</span>
                  <span v-if="queueHint()" class="queue-hint">{{ queueHint() }}</span>
                </div>
              </div>
            </div>
          <div v-for="g in libGroups" :key="g.k" class="lib-group">
            <div class="lib-group-head">
              <span class="ico"><Icon :name="g.icon" :size="14" /></span>
              <b>{{ g.title }}</b>
              <span class="cnt">{{ g.items.length }}<template v-if="g.items.length !== g.total"> / {{ g.total }}</template></span>
              <span class="sub">{{ g.desc }}</span>
              <div class="sp" />
            </div>
            <div v-if="g.opts.length > 1" class="lib-filters">
              <button
                v-for="o in g.opts"
                :key="String(o.k)"
                class="chip sm"
                :class="{ on: libPick[g.k] === o.k }"
                :title="o.title || ''"
                @click="pickLibFilter(g.k, o.k)"
              >
                <span v-if="o.color" class="dot" :style="{ background: o.color }" />{{ o.label }}<span class="n">{{ o.n }}</span>
              </button>
            </div>
            <div
              v-if="g.items.length"
              class="lib-body"
              :ref="(el) => bindLibBody(g.k, el)"
              :style="libBodyStyle(g.k, g.total)"
              @scroll.passive="onLibScroll(g.k, $event)"
            >
              <div
                class="grid"
                :class="{ 'as-list': lib.mode === 'list' }"
                :style="{ paddingTop: libViews[g.k].pad + 'px', minHeight: libViews[g.k].totalH ? libViews[g.k].totalH + 'px' : undefined }"
              >
              <div v-for="v in libViews[g.k].items" :key="v.id" class="vcard" :class="{ sel: sel.has(v.id) }" @click="openVideo(v)">
              <div class="vthumb" :style="v.thumb_url ? { backgroundImage: `url(${mediaUrl(v.thumb_url)})` } : {}">
                <span class="pick" @click.stop="toggleSel(v.id)"><Icon name="check" :size="12" /></span>
                <a class="dl" :href="withBase(`/api/videos/${v.id}/raw?download=1`)" :download="v.filename" title="下载到本机" @click.stop>
                  <Icon name="download" :size="14" />
                </a>
                <button class="del" title="删除" @click.stop="openDelVideo([v.id], [v.filename])">
                  <Icon name="trash" :size="14" />
                </button>
                <span class="dur">{{ fmtDur(v.duration) }}</span>
              </div>
              <div class="vinfo">
                <div class="vname">{{ v.filename }}</div>
                <div class="vmeta">
                  <span>{{ fmtSize(v.size) }}</span>
                  <span v-if="v.tag_name" class="tag" :style="{ '--c': v.tag_color || '#8d98a8' }">{{ v.tag_name }}</span>
                  <span v-else class="badge gray">未打标签</span>
                  <span
                    v-if="v.transcode"
                    class="tc-chip"
                    :title="v.transcode_reason || '这个视频需要转码才能播放'"
                  >转码</span>
                  <span v-if="v.organized" class="badge green" style="margin-left:auto">已整理</span>
                </div>
              </div>
            </div>
              </div>
            </div>
            <div v-else class="lib-empty">{{ g.total ? '这个筛选下没有视频' : '这个分组里还没有视频' }}</div>
          </div>
          <div v-if="!videos.length && !libLoading" class="empty">没有符合条件的视频</div>
          <div v-if="sel.size" class="bulk">
            <Icon name="check" :size="15" style="color:var(--accent)" />
            <b>已选 {{ sel.size }} 个</b>
            <div class="sp" />
            <span style="font-size:12px;color:var(--muted-2)">批量打标签：</span>
            <button v-for="t in tags" :key="t.id" class="chip" @click="bulkTag(t.id)">
              <span class="dot" :style="{ background: t.color }" />{{ t.name }}
            </button>
            <button class="btn danger sm" @click="openDelVideo([...sel], videos.filter((v) => sel.has(v.id)).map((v) => v.filename))">
              <Icon name="trash" :size="14" />删除
            </button>
            <button class="btn ghost sm" @click="sel.clear()">取消</button>
          </div>
        </template>

        <!-- ================= 标签管理 ================= -->
        <template v-else-if="view === 'tags'">
          <div class="m-head">
            <div>
              <div class="m-title">标签管理</div>
              <div class="m-desc">每个标签对应一个目的文件夹；不填则默认在源目录下建同名文件夹。点「扫描」可同时扫描源文件夹与这些标签文件夹。</div>
            </div>
            <div class="sp" />
            <button class="btn ghost" title="同时扫描源文件夹与各标签的目标文件夹" @click="runScan()">
              <Icon name="refresh" :size="15" />扫描
            </button>
            <button class="btn primary" @click="openTag()"><Icon name="plus" :size="15" />新建标签</button>
          </div>
          <div class="rows">
            <div v-for="t in tags" :key="t.id" class="trow" :data-tag-id="t.id" :class="['st-' + (tagState[t.id] || 'idle'), { dragging: drag.on && drag.id === t.id }]">
              <button
                class="drag-handle"
                :class="{ on: drag.on && drag.id === t.id }"
                title="按住拖动可调整标签顺序"
                aria-label="拖动排序"
                @pointerdown="onDragHandleDown($event, t.id)"
              >
                <Icon name="grip" :size="16" />
              </button>
              <input class="inline-name" v-model="draftOf(t).name" spellcheck="false" title="标签名称" @input="queueSave(t.id)" @keyup.enter="saveTagInline(t.id)" />
              <button class="tag-color" :style="{ background: draftOf(t).color }" :title="`颜色 ${draftOf(t).color}（点击修改）`" @click.stop="toggleColorPop(t.id)" />
              <span class="ct">{{ t.count ?? 0 }} 个视频</span>
              <span
                class="ct scan-time"
                :title="t.last_scan_at ? `上次扫描：${fmtTime(t.last_scan_at)}${t.last_scan ? '\n发现 ' + t.last_scan.found + ' 个，新增 ' + t.last_scan.added + '，更新 ' + t.last_scan.updated + '，未变化 ' + t.last_scan.skipped + (t.last_scan.failed ? '，失败 ' + t.last_scan.failed : '') : ''}` : '还没扫过这个文件夹'"
              >{{ t.last_scan_at ? '扫于 ' + fmtTime(t.last_scan_at) : '未扫描' }}<template v-if="t.last_scan && shortScanResult(t.last_scan)"> · {{ shortScanResult(t.last_scan) }}</template></span>
              <input class="inline-dir" v-model="draftOf(t).dir_path" :placeholder="t.effective_dir" :title="t.dir_path || t.effective_dir" spellcheck="false" @input="queueSave(t.id)" @keyup.enter="saveTagInline(t.id)" />
              <button class="icon-act" title="选择目标文件夹" @click="chooseDir({ kind: 'tag', id: t.id })"><Icon name="folder" :size="15" /></button>
              <span class="save-hint">
                <span v-if="tagState[t.id] === 'saving'">保存中…</span>
                <span v-else-if="tagState[t.id] === 'err'" class="err">保存失败</span>
              </span>
              <button class="icon-act" title="扫描这个标签的文件夹" @click="scanTag(t.id)"><Icon name="refresh" :size="15" /></button>
              <button class="icon-act dg" title="删除" @click="delTag.tag = t; delTag.show = true"><Icon name="trash" :size="15" /></button>

              <div v-if="colorPop.id === t.id" class="color-pop" @click.stop>
                <div class="cp-grid">
                  <button v-for="c in TAG_COLORS" :key="c" class="swatch" :class="{ on: draftOf(t).color.toLowerCase() === c.toLowerCase() }" :style="{ background: c }" @click="setColor(t.id, c)" />
                </div>
                <div class="cp-custom">
                  <label>自定义</label>
                  <input type="color" :value="normalizeHex(draftOf(t).color) || '#8d98a8'" @input="onColorPicker(t.id, $event)" />
                  <input class="cp-hex" :value="draftOf(t).color" maxlength="7" spellcheck="false" @input="onHexInput(t.id, $event)" />
                </div>
              </div>
            </div>
            <div v-if="!tags.length" class="empty">还没有标签</div>
          </div>
        </template>

        <!-- ================= 整理 ================= -->
        <template v-else-if="view === 'organize'">
          <div class="m-head">
            <div>
              <div class="m-title">整理</div>
              <div class="m-desc">把打过标签的视频移动到对应文件夹。播放页的「整理」页签也能做同样的事。</div>
            </div>
            <div class="sp" />
            <button class="btn ghost" :disabled="planLoading" @click="loadPlan"><Icon name="refresh" :size="15" />刷新预览</button>
          </div>
          <div class="org-wrap">
            <div>
              <div v-for="g in planGroups" :key="g.tag_id" class="group">
                <div class="group-head">
                  <span class="cbx" :class="{ on: selTags.has(g.tag_id) }" @click="toggleTag(g.tag_id)"><Icon name="check" :size="12" /></span>
                  <span class="dot" :style="{ background: g.color }" />
                  <span class="nm">{{ g.name }}</span>
                  <span class="ct">{{ g.items.length }} 个 · {{ fmtSize(g.items.reduce((a, b) => a + (b.size || 0), 0)) }}</span>
                  <span class="dir" :title="g.dir">→ {{ g.dir }}</span>
                </div>
                <div class="files">
                  <div v-for="f in g.items" :key="f.video_id" class="frow">
                    <span class="fn">{{ f.name }}</span>
                    <span v-if="f.renamed" class="rn">重名自动改名</span>
                    <span class="fp">{{ fmtSize(f.size) }}</span>
                  </div>
                </div>
              </div>
              <div v-if="!planGroups.length" class="empty">没有需要整理的视频。先给视频打标签（需要先扫描源文件夹）。</div>
            </div>
            <div class="org-side">
              <div class="card">
                <div class="card-head"><h2>执行</h2></div>
                <div class="card-body">
                  <div class="kv"><span class="k">已选视频</span><span class="v">{{ selItems.length }} 个</span></div>
                  <div class="kv"><span class="k">目标文件夹</span><span class="v">{{ planDirs }} 个</span></div>
                  <div class="kv"><span class="k">总大小</span><span class="v">{{ fmtSize(selBytes) }}</span></div>
                  <div v-if="planBlocked" class="kv"><span class="k">整理不了</span><span class="v" style="color:var(--warn)">{{ planBlocked }} 个（目标目录不可写）</span></div>
                  <div style="display:flex;gap:8px;margin-top:12px">
                    <button class="btn ghost sm" @click="selectAll(true)">全选</button>
                    <button class="btn ghost sm" @click="selectAll(false)">全不选</button>
                  </div>
                  <button class="btn primary" style="width:100%;margin-top:10px" :disabled="!selItems.length || orgRun.running" @click="runOrganize">
                    <Icon name="move" :size="15" />{{ orgRun.running ? '正在移动…' : `移动到标签文件夹（${selItems.length}）` }}
                  </button>
                  <div v-if="orgRun.running || orgRun.percent > 0" class="scanbar">
                    <div class="track"><i :style="{ width: orgRun.percent + '%' }" /></div>
                    <span style="font-size:11.5px;color:var(--muted-2);min-width:110px">{{ orgRun.text }}</span>
                  </div>
                  <!-- 上次整理的结果：失败原因 / 跳过明细 -->
                  <div v-if="orgRun.errText || orgRun.failed.length || orgRun.skipReasons.length || orgRun.moved" class="org-out" :class="{ bad: !!orgRun.errText || orgRun.failed.length > 0 || orgRun.skipReasons.length > 0 }">
                    <div class="oo-head" @click="orgRun.detailOpen = !orgRun.detailOpen">
                      <Icon :name="orgRun.errText || orgRun.failed.length ? 'warn' : 'check'" :size="14" />
                      <span class="oo-t">{{ orgRun.errText || `上次整理：移动 ${orgRun.moved} 个` }}</span>
                      <span class="oo-c">{{ orgRun.moved }} 成功 / {{ orgRun.failed.length }} 失败<template v-if="orgRun.skipped"> / {{ orgRun.skipped }} 跳过</template></span>
                      <Icon :name="orgRun.detailOpen ? 'chevron-up' : 'chevron-down'" :size="13" />
                    </div>
                    <div v-if="orgRun.detailOpen" class="oo-body">
                      <div v-for="(f, i) in orgRun.failed" :key="'f' + i" class="oo-row">
                        <span class="oo-n" :title="f.name">{{ f.name }}</span>
                        <span class="oo-e">{{ f.error }}</span>
                      </div>
                      <div v-for="(p, i) in orgRun.skipReasons" :key="'s' + i" class="oo-row skip">
                        <span class="oo-n">跳过 {{ p.count }} 个</span>
                        <span class="oo-e">{{ p.path }} —— {{ p.reason || '不可写' }}</span>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
              <div class="card" style="margin-top:14px">
                <div class="card-head"><h2>整理记录</h2></div>
                <div class="card-body">
                  <div v-for="r in records" :key="r.id" class="rec">
                    <div class="rt">
                      <b>{{ fmtTime(r.created_at) }} · {{ r.files ?? r.count ?? 0 }} 个</b>
                      <span>{{ (r.dirs || []).join(' / ') || '—' }}</span>
                    </div>
                    <button v-if="!r.undone" class="btn ghost sm" @click="undo(r.id)">撤销</button>
                    <span v-else class="badge">已撤销</span>
                  </div>
                  <div v-if="!records.length" class="empty">暂无记录</div>
                </div>
              </div>
            </div>
          </div>
        </template>

        <!-- ================= 播放历史 ================= -->
        <template v-else-if="view === 'history'">
          <div class="m-head">
            <div>
              <div class="m-title">播放历史</div>
              <div class="m-desc">看过的视频都在这里，点卡片继续看。右下角的 × 可以删掉这条记录。</div>
            </div>
            <div class="sp" />
            <button class="btn ghost" :disabled="!history.length" @click="clearHist"><Icon name="trash" :size="15" />清空历史</button>
          </div>
          <div class="grid">
            <div v-for="h in history" :key="h.id" class="vcard" @click="router.push({ path: '/', query: { v: String(h.id) } })">
              <div class="vthumb" :style="h.thumb_url ? { backgroundImage: `url(${mediaUrl(h.thumb_url)})` } : {}">
                <button class="vdel" title="删除这条记录" @click.stop="delHist(h.id)"><Icon name="close" :size="13" /></button>
                <span class="vwhen">{{ h.watched_at ? fmtTime(h.watched_at) : '—' }}</span>
                <span class="prog"><i :style="{ width: histPct(h) + '%' }" /></span>
              </div>
              <div class="vinfo">
                <div class="vname">{{ h.filename }}</div>
                <div class="vmeta">
                  <span>{{ fmtDur(h.duration) }}</span>
                  <span v-if="h.tag_name" class="tag" :style="{ '--c': h.tag_color || '#8d98a8' }">{{ h.tag_name }}</span>
                  <span
                    v-if="h.transcode"
                    class="tc-chip"
                    :title="h.transcode_reason || '这个视频需要转码才能播放'"
                  >转码</span>
                  <span style="margin-left:auto">{{ histPct(h) }}%</span>
                </div>
              </div>
            </div>
          </div>
          <div v-if="!history.length" class="hist-empty">还没有播放记录</div>
        </template>

        <!-- ================= 登录管理 ================= -->
        <template v-else-if="view === 'account'">
          <div class="m-head">
            <div>
              <div class="m-title">登录管理</div>
              <div class="m-desc">修改用户名与密码。修改密码后其他设备需要重新登录。</div>
            </div>
          </div>
          <div class="split">
            <div class="card">
              <div class="card-head"><h2>用户名</h2></div>
              <div class="card-body">
                <div class="form-row"><label>用户名（至少 2 个字符）</label>
                  <input v-model="acc.username" class="field" spellcheck="false" />
                </div>
                <button class="btn primary" @click="saveUsername">保存用户名</button>
              </div>
            </div>
            <div class="card">
              <div class="card-head"><h2>修改密码</h2></div>
              <div class="card-body">
                <div class="form-row"><label>当前密码</label>
                  <div class="input-wrap"><input v-model="acc.oldPass" class="field" :type="acc.showPass ? 'text' : 'password'" />
                    <button class="eye" @click="acc.showPass = !acc.showPass"><Icon :name="acc.showPass ? 'eye-off' : 'eye'" :size="15" /></button>
                  </div>
                </div>
                <div class="form-row"><label>新密码（至少 6 位）</label>
                  <input v-model="acc.newPass" class="field" :type="acc.showPass ? 'text' : 'password'" />
                </div>
                <div class="form-row"><label>确认新密码</label>
                  <input v-model="acc.newPass2" class="field" :type="acc.showPass ? 'text' : 'password'" />
                </div>
                <button class="btn primary" :disabled="accSaving" @click="savePassword">修改密码</button>
              </div>
            </div>
          </div>
          <div class="card" style="margin-top:14px">
            <div class="card-head"><h2>已登录的设备</h2><div class="sp" /><button class="btn ghost sm" :disabled="sessions.length < 2" @click="revokeOthers">退出其它设备</button></div>
            <div class="card-body">
              <div v-for="(s, i) in sessions" :key="i" class="sess">
                <Icon name="shield" :size="15" style="color:var(--muted-2)" />
                <span style="flex:1">
                  {{ deviceLabel(s.user_agent) }}
                  <span v-if="s.current" class="cur-tag">当前</span>
                  <span style="color:var(--muted-2)"> · 登录于 {{ fmtTime(s.created_at) }}</span>
                </span>
                <span style="color:var(--muted-2);font-size:11.5px">最近使用 {{ s.last_used_at ? fmtTime(s.last_used_at) : '—' }}</span>
              </div>
              <div v-if="!sessions.length" class="empty">暂无其它会话</div>
              <div class="sess-note">同一个浏览器重复登录只会保留一条；30 天没动过的记录会自动清掉。</div>
            </div>
          </div>
        </template>

        <!-- ================= 设置 ================= -->
        <template v-else-if="view === 'settings'">
          <div class="m-head">
            <div>
              <div class="m-title">设置</div>
              <div class="m-desc">整理相关的选项都能在这里改；端口、监听地址这类启动参数仍需改配置文件后重启。</div>
            </div>
            <div class="sp" />
            <button class="btn ghost" @click="openOnboarding"><Icon name="info" :size="15" />使用流程</button>
            <button class="btn ghost" :disabled="setLoading" @click="loadSettings"><Icon name="refresh" :size="15" />重新读取</button>
            <button class="btn primary" :disabled="setSaving" @click="saveSettingsAll">
              <Icon name="check" :size="15" />{{ setSaving ? '保存中…' : '保存设置' }}
            </button>
          </div>

          <div v-if="setRestart" class="set-warn">有改动需要重启服务后生效。</div>

          <div class="set-grid">
          <div class="set-col">
            <!-- 左列：目录 → 转码 → 备份与恢复（从“视频在哪 / 怎么转 / 怎么带走”的顺序读下来） -->
              <!-- 1. 目录：视频从哪儿来、扫到哪儿去 -->
              <div class="card">
                <div class="card-head"><h2>目录</h2></div>
                <div class="card-body">
                  <div class="form-row"><label>整理根目录（留空则跟随各标签自己的设置）</label>
                    <div class="dir-line">
                      <input v-model="setForm.root_dir" class="field" placeholder="/vol1/videos" spellcheck="false" />
                      <button class="btn ghost dir-btn" title="选择文件夹" @click="chooseDir({ kind: 'setting', key: 'root_dir' })">
                        <Icon name="folder" :size="15" /><span class="dir-btn-lbl">选择</span>
                      </button>
                    </div>
                  </div>
                  <div class="form-row"><label>上传目录（手机/网页上传的视频存到这里）</label>
                    <div class="dir-line">
                      <input v-model="setForm.upload_dir" class="field" :placeholder="info?.upload_dir || '默认：源目录/手机上传'" spellcheck="false" />
                      <button class="btn ghost dir-btn" title="选择文件夹" @click="chooseDir({ kind: 'setting', key: 'upload_dir' })">
                        <Icon name="folder" :size="15" /><span class="dir-btn-lbl">选择</span>
                      </button>
                    </div>
                  </div>
                  <div class="set-note">上传目录同时也是一条源文件夹，扫描时会一起遍历。上传目录可以改路径，但不能删除。</div>
                </div>
              </div>
              <!-- 3. 转码：播不了怎么办 -->
              <div class="card">
                <div class="card-head"><h2>转码</h2></div>
                <div class="card-body">
                  <label class="chk-row"><input v-model="setForm.transcode" type="checkbox" /><span>浏览器不能直放的格式自动转码（HLS）</span></label>
                  <label class="chk-row"><input :checked="setForm.transcode_gpu" type="checkbox"
                      @change="setGpu(($event.target as HTMLInputElement).checked)" /><span>使用 GPU 转码（有显卡时自动用显卡编码）</span></label>
                  <div v-if="setForm.transcode_gpu" class="form-row"><label>转码编码器</label>
                    <select v-model="setForm.transcode_encoder" class="field">
                      <option v-for="e in encoderOptions" :key="e.name" :value="e.name">{{ e.label }}</option>
                    </select>
                  </div>
                  <div class="kv"><span class="k">当前使用</span>
                    <span class="v">{{ encNow }}</span>
                  </div>
                  <div class="form-row" :class="{ muted: setForm.transcode_gpu }"><label>转码预设（仅 CPU 编码时生效）</label>
                    <select v-model="setForm.transcode_preset" class="field" :disabled="setForm.transcode_gpu">
                      <option v-for="p in TRANSCODE_PRESETS" :key="p.v" :value="p.v">{{ p.label }}</option>
                    </select>
                  </div>
                  <div class="form-row"><label>同时转码任务数</label>
                    <select v-model.number="setForm.transcode_jobs" class="field">
                      <option v-for="n in TRANSCODE_JOBS" :key="n.v" :value="n.v">{{ n.label }}</option>
                    </select>
                  </div>
                  <div class="set-note">开 GPU 时优先用显卡编码：CPU 占用低、能同时转更多路；没驱动或没权限会自动回落 CPU，不会转码失败。关掉 GPU 则只用 CPU 编码：功耗低、体积更小。手机 App 能直解的格式（MKV / HEVC / AC3 等）不转码，直接播原文件。同时转码任务数用来限并发：一路 1080p CPU 编码就能吃满四核，机器弱或有核显时建议调高。</div>
                </div>
              </div>
              <!-- 6. 备份与恢复：和发现并排，两个都短，不留空 -->
              <div class="card set-backup">
                <div class="card-head">
                  <h2>备份与恢复</h2>
                  <div class="spacer" />
                  <button class="btn ghost sm" @click="backupSettings"><Icon name="download" :size="14" />完整备份</button>
                  <button class="btn ghost sm" :disabled="importing" @click="pickImportFile">
                    <Icon name="upload" :size="14" />{{ importing ? '导入中…' : '导入' }}
                  </button>
                  <input ref="importInput" type="file" accept=".json,application/json" hidden @change="onImportFile" />
                </div>
                <div class="card-body">
                  <div class="set-note">完整备份 = 设置 + 源文件夹 + 标签 + 视频库（每个视频的标签、播放进度、加入时间）+ 整理历史。恢复完会自动扫一次全库，把标签和进度贴回视频上；只补空的，不会盖掉你已经改过的标签。只想搬配置可以<a href="#" @click.prevent="backupSettingsOnly">仅导出配置</a>。</div>
                  <div v-if="importIssues.length" class="set-warn">
                    <strong>{{ importIssues.length }} 个标签名重复，没有导入：</strong>
                    <div v-for="it in importIssues" :key="it.name">「{{ it.name }}」：备份指向 {{ it.backup }}，本机指向 {{ it.local }} —— 改掉其中一个名字再导一次。</div>
                  </div>
                </div>
              </div>
          </div>
          <div class="set-col">
            <!-- 右列：扫描与主题 → 缓存 → 局域网发现（都是“跑起来之后”的调参） -->
              <!-- 2. 扫描与主题：怎么扫、长什么样 -->
              <div class="card">
                <div class="card-head"><h2>扫描与主题</h2></div>
                <div class="card-body">
                  <div class="form-row"><label>扫描线程数（1–16）</label>
                    <input v-model.number="setForm.scan_workers" class="field" type="number" min="1" max="16" />
                  </div>
                  <div class="form-row"><label>封面取第几秒的画面</label>
                    <input v-model.number="setForm.thumb_position" class="field" type="number" step="0.5" min="0" />
                  </div>
                  <div class="form-row"><label>主题</label>
                    <div class="seg">
                      <button v-for="t in THEME_OPTIONS" :key="t.v" :class="{ on: themeKeyPreview === t.v }" @click="pickTheme(t.v)">{{ t.label }}</button>
                    </div>
                  </div>
                  <div class="set-note">线程数越大扫描越快，但 ffprobe 也吃 CPU；机械盘建议 3 左右。</div>
                </div>
              </div>
              <!-- 4. 缓存：转码产物占多少、怎么清（和转码是一件事的两面，放同一行） -->
              <div class="card">
                <div class="card-head"><h2>缓存</h2></div>
                <div class="card-body">
                  <div class="cache-usage">
                    <div class="cu-top">
                      <span class="cu-lbl">转码缓存</span>
                      <span class="cu-val" :class="{ over: cacheOver }">{{ cacheUsageText }}</span>
                    </div>
                    <div class="cu-track">
                      <i :class="{ over: cacheOver, off: !setForm.hls_cache_limit_mb }" :style="{ width: (setForm.hls_cache_limit_mb ? Math.max(cachePct, cacheOver ? 100 : 2) : 0) + '%' }" />
                    </div>
                  </div>
                  <div class="form-row"><label>缓存上限</label>
                    <select v-model.number="setForm.hls_cache_limit_mb" class="field">
                      <option v-for="o in HLS_LIMITS" :key="o.v" :value="o.v">{{ o.label }}</option>
                    </select>
                  </div>
                  <div class="form-row"><label>多久没看就清理</label>
                    <select v-model.number="setForm.hls_cache_max_age_hours" class="field" :disabled="!setForm.hls_cache_limit_mb">
                      <option v-for="o in HLS_MAX_AGE" :key="o.v" :value="o.v">{{ o.label }}</option>
                    </select>
                  </div>
                  <div class="row-btns">
                    <button class="btn ghost sm" :disabled="sweeping || cacheLoading" @click="sweepCache">
                      <Icon name="refresh" :size="14" />{{ sweeping ? '清理中…' : '立即清理超额缓存' }}
                    </button>
                  </div>
                  <div class="set-note">转码出来的 HLS 分片一直占着数据盘，超过上限时按最久没看的先清。上限选「不自动清理」时缓存会一直增长，需要自己定期点上面的按钮。清理只删转码分片，原视频和封面不受影响；正在看的视频不会被删。</div>
                </div>
              </div>
              <!-- 5. 局域网发现：手机怎么找到这台机器 -->
              <div class="card">
                <div class="card-head"><h2>局域网发现</h2></div>
                <div class="card-body">
                  <label class="chk-row"><input v-model="setForm.discovery" type="checkbox" /><span>广播服务器地址，手机 App 能自动发现</span></label>
                  <div class="form-row"><label>发现端口（UDP）</label>
                    <input v-model.number="setForm.discovery_port" class="field" type="number" min="1" max="65535" />
                  </div>
                  <div class="kv"><span class="k">当前监听</span><span class="v">{{ setForm.host }}:{{ setForm.port }}</span></div>
                  <div class="set-note">关掉后手机 App 只能手动填地址。</div>
                </div>
              </div>
          </div>
        </div>

        </template>

        <!-- ================= 关于 ================= -->
        <template v-else>
          <div class="about-hero">
            <div class="about-logo"><Icon name="folder" :size="24" /></div>
            <div>
              <div style="font-size:17px;font-weight:700">视频整理</div>
              <div style="font-size:12.5px;color:var(--muted);margin-top:3px">VideoSorter · 自托管的视频扫描与标签整理工具</div>
              <a class="repo-link" href="https://github.com/mdjbn/video-sorter" target="_blank" rel="noopener">
                github.com/mdjbn/video-sorter ↗
              </a>
            </div>
          </div>
          <div class="split">
            <div class="card">
              <div class="card-head"><h2>项目信息</h2></div>
              <div class="card-body">
                <div class="kv"><span class="k">版本</span><span class="v">{{ info?.version || '1.5.3' }}</span></div>
                <div class="kv"><span class="k">项目仓库</span><span class="v"><a class="repo-a" href="https://github.com/mdjbn/video-sorter" target="_blank" rel="noopener">mdjbn/video-sorter</a></span></div>
                <div class="kv"><span class="k">问题反馈</span><span class="v"><a class="repo-a" href="https://github.com/mdjbn/video-sorter/issues" target="_blank" rel="noopener">GitHub Issues</a></span></div>
                <div class="kv"><span class="k">开源许可</span><span class="v">MIT</span></div>
                <div class="kv"><span class="k">网页端</span><span class="v">Vue 3 + Vite + TypeScript</span></div>
                <div class="kv"><span class="k">服务端</span><span class="v">Python + FastAPI + SQLite</span></div>
                <div class="kv"><span class="k">手机端</span><span class="v">Kotlin + Compose + Media3</span></div>
                <div class="kv"><span class="k">数据目录</span><span class="v">{{ info?.data_dir || '—' }}</span></div>
                <div class="kv"><span class="k">整理根目录</span><span class="v">{{ info?.root_dir || '（跟随标签设置）' }}</span></div>
              </div>
            </div>
            <div class="card">
              <div class="card-head"><h2>运行环境</h2></div>
              <div class="card-body">
                <div class="kv"><span class="k">平台</span><span class="v">{{ info?.platform || '—' }}</span></div>
                <div class="kv"><span class="k">Python</span><span class="v">{{ info?.python || '—' }}</span></div>
                <div class="kv"><span class="k">ffmpeg</span><span class="v">{{ info?.media_ready ? '已就绪' : '未找到（无法生成封面/转码）' }}</span></div>
                <div class="kv"><span class="k">ffmpeg 路径</span><span class="v">{{ info?.ffmpeg || '—' }}</span></div>
                <div class="kv"><span class="k">ffprobe 路径</span><span class="v">{{ info?.ffprobe || '—' }}</span></div>
              </div>
            </div>
          </div>
          <div class="card" style="margin-top:14px">
            <div class="card-head"><h2>更新日志</h2></div>
            <div class="card-body">
              <div v-for="l in recentLogs" :key="l.v" class="log-item"><span class="dt">{{ l.v }}</span><span>{{ l.text }}</span></div>
              <a class="more-logs" href="https://github.com/mdjbn/video-sorter/releases" target="_blank" rel="noopener">查看完整更新日志 ↗</a>
            </div>
          </div>
        </template>
      </div>
    </main>

    <!-- 目录选择器（非 fnOS 宿主时用它；fnOS 里用系统目录选择器） -->
    <DirPicker v-model:open="picker.open" :start="picker.start" @pick="onDirPicked" />

    <!-- 标签弹窗 -->
    <div v-if="tagModal.show" class="modal-mask show" @click.self="tagModal.show = false">
      <div class="modal">
        <h3>{{ tagModal.id ? '编辑标签' : '新建标签' }}</h3>
        <p>标签名将作为整理时的文件夹名（也可在下面指定绝对路径）。</p>
        <div class="form-row" style="margin-top:14px"><label>标签名称</label>
          <input v-model="tagModal.name" class="field" placeholder="例如：旅行 / 宠物" spellcheck="false" @keyup.enter="saveTag" />
        </div>
        <div class="form-row"><label>颜色</label>
          <div class="swatches">
            <button v-for="c in TAG_COLORS" :key="c" class="swatch" :class="{ on: tagModal.color === c }" :style="{ background: c }" @click="tagModal.color = c" />
          </div>
        </div>
        <div class="form-row"><label>目的文件夹（留空则自动）</label>
          <div style="display:flex;gap:8px">
            <input v-model="tagModal.dir" class="field" placeholder="/vol1/videos/整理/旅行" spellcheck="false" />
            <button class="btn ghost" title="选择文件夹" @click="chooseDir({ kind: 'tagModal' })">
              <Icon name="folder" :size="15" /><span class="dir-btn-lbl">选择</span>
            </button>
          </div>
        </div>
        <div class="modal-actions">
          <button class="btn ghost" @click="tagModal.show = false">取消</button>
          <button class="btn primary" :disabled="tagModal.saving" @click="saveTag">保存</button>
        </div>
      </div>
    </div>

    <!-- 下载手机 App -->
    <div v-if="appDl.show" class="modal-mask show" @click.self="appDl.show = false">
      <div class="modal app-dl">
        <h3>下载手机 App</h3>
        <p>安卓 App 支持上下滑刷视频、长按加速、上传下载；装好后会自动发现局域网里的服务器（也可以手动填地址）。</p>
        <div v-if="appDl.loading" class="app-dl-loading">正在查询安装包…</div>
        <template v-else-if="appDl.apps.length">
          <a
            v-for="a in appDl.apps"
            :key="a.name"
            class="app-dl-row"
            :href="withBase(a.url)"
            :download="a.name"
          >
            <span class="ico"><Icon name="download" :size="16" /></span>
            <span class="txt">
              <b>{{ a.abi === 'arm64-v8a' ? '安卓版（64 位，推荐）' : a.abi === 'armeabi-v7a' ? '安卓版（32 位，老机型）' : '安卓版' }}</b>
              <i>{{ a.name }} · {{ fmtSize(a.size) }}</i>
            </span>
            <span class="go">下载</span>
          </a>
          <p class="app-dl-tip">下载后点开安装；若提示「未知来源」，在系统设置里允许浏览器安装应用即可。</p>
        </template>
        <p v-else class="app-dl-empty">服务器上还没有放安装包。可以到 GitHub Releases 下载，或把 APK 放进数据目录的 <code>apk/</code> 文件夹。</p>
        <div class="app-dl-foot">
          <a class="btn ghost" :href="appDl.releases" target="_blank" rel="noopener">GitHub Releases</a>
          <button class="btn primary" @click="appDl.show = false">关闭</button>
        </div>
      </div>
    </div>

    <!-- 删除标签确认 -->
    <div v-if="delTag.show" class="modal-mask show" @click.self="delTag.show = false">
      <div class="modal">
        <h3>删除标签「{{ delTag.tag?.name }}」？</h3>
        <p>只删除标签本身，视频文件不会动；这些视频会变成未打标签状态。</p>
        <div class="modal-actions">
          <button class="btn ghost" @click="delTag.show = false">取消</button>
          <button class="btn danger" @click="doDelTag">删除</button>
        </div>
      </div>
    </div>

    <!-- 删除视频确认 -->
    <div v-if="delVideo.show" class="modal-mask show" @click.self="delVideo.show = false">
      <div class="modal">
        <h3>
          {{ delVideo.ids.length > 1 ? `删除选中的 ${delVideo.ids.length} 个视频？` : `删除「${delVideo.names[0]}」？` }}
        </h3>
        <p v-if="delVideo.ids.length > 1" class="mono" style="font-size:11.5px;color:var(--muted-2);max-height:90px;overflow:auto">
          {{ delVideo.names.join('、') }}
        </p>
        <label class="chk-row">
          <input v-model="delFile" type="checkbox" />
          <span>同时删除服务器上的文件（不可恢复）</span>
        </label>
        <p style="font-size:11.5px;color:var(--muted-2)">
          不勾选只从视频库里删掉这条记录，磁盘文件保留；勾选后文件也会被删除。
        </p>
        <div class="modal-actions">
          <button class="btn ghost" @click="delVideo.show = false">取消</button>
          <button class="btn danger" @click="doDelVideo">{{ delFile ? '删除记录和文件' : '仅删除记录' }}</button>
        </div>
      </div>
    </div>

    <!-- 退出登录确认 -->
    <div v-if="logoutModal" class="modal-mask show" @click.self="logoutModal = false">
      <div class="modal">
        <h3>退出登录？</h3>
        <p>退出后需要重新输入用户名和密码。</p>
        <div class="modal-actions">
          <button class="btn ghost" @click="logoutModal = false">取消</button>
          <button class="btn danger" @click="doLogout">退出登录</button>
        </div>
      </div>
    </div>
    <GrantAccess
      :open="grantOpen"
      :items="grantItems"
      @update:open="grantOpen = $event"
      @refresh="onGrantRefresh"
      @toast="(m: string, bad?: boolean) => toast(m, bad)"
    />
  </div>
</template>
