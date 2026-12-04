<script setup lang="ts">
/**
 * 「恢复备份后需要授权」的引导弹窗。
 *
 * 为什么需要：飞牛的文件授权是按应用授予的 ACL，不在设置备份里；卸载重装或换机器后
 * 恢复备份，路径回来了但应用读不到那些目录。后端 `/api/settings/import` 会顺手探测
 * 每个目录的可读可写（fsguard.probe_access），这里把没权限的列出来，并提供一键/逐个
 * 「向飞牛申请权限」——桌面窗口里是飞牛的原生授权面板，浏览器里是 /app-auth 确认页。
 */
import { computed, ref, watch } from 'vue'
import { api, type AccessItem } from '../api'
import { isFnosHost, startAuthorizePath } from '../fnos'

const props = defineProps<{ open: boolean; items: AccessItem[] }>()
const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'refresh', items: AccessItem[]): void
  (e: 'toast', msg: string, bad?: boolean): void
}>()

const rows = ref<AccessItem[]>([])
const busy = ref('')
const lastErr = ref('')
const hostMode = isFnosHost()

watch(
  () => props.open,
  (v) => {
    if (v) {
      rows.value = props.items.map((i) => ({ ...i }))
      lastErr.value = ''
      busy.value = ''
    }
  },
  { immediate: true },
)

/** 需要申请授权的：读不到、或者读得到但写不进去。missing 会自己创建，invalid 是路径问题，都不在列。 */
const needAuth = computed(() => rows.value.filter((r) => r.status === 'denied' || r.status === 'readonly'))
const other = computed(() => rows.value.filter((r) => !needAuth.value.includes(r)))
const remaining = computed(() => needAuth.value.length)
const title = computed(() => (remaining.value ? `有 ${remaining.value} 个目录需要授权` : '目录权限已就绪'))

const badge: Record<string, { text: string; cls: string }> = {
  ok: { text: '可读写', cls: 'ok' },
  readonly: { text: '只读', cls: 'warn' },
  denied: { text: '没有权限', cls: 'bad' },
  missing: { text: '待创建', cls: 'mute' },
  blocked: { text: '无法创建', cls: 'bad' },
  invalid: { text: '路径无效', cls: 'bad' },
}

function close() {
  emit('update:open', false)
}

async function refreshRows() {
  try {
    const r = await api.fsAccess(rows.value.map((i) => ({ path: i.path, kind: i.kind, label: i.label })))
    const byPath = new Map(r.items.map((i) => [i.path, i]))
    rows.value = rows.value.map((i) => byPath.get(i.path) || i)
    emit('refresh', rows.value)
  } catch {
    /* 复查失败不影响已经拿到的授权 */
  }
}

async function askOne(path: string): Promise<boolean> {
  busy.value = path
  lastErr.value = ''
  try {
    const res = await startAuthorizePath(path)
    if (res && res.status === 'success') return true
    if (res && res.error) lastErr.value = res.error
    return false
  } catch (e: any) {
    lastErr.value = e?.message || '申请权限失败'
    return false
  } finally {
    busy.value = ''
  }
}

/** 逐个申请：浏览器里每次开弹窗都必须由用户手势触发，所以一次只走一个。 */
async function askNext() {
  const first = needAuth.value[0]
  if (!first) return
  const ok = await askOne(first.path)
  await refreshRows()
  if (ok) emit('toast', '已授权，目录现在可以访问了')
  if (needAuth.value.length) {
    emit('toast', ok ? `还剩 ${needAuth.value.length} 个目录，继续点一下` : '这个目录没有授权成功，可以再试一次')
  }
}

/** 桌面窗口里有宿主桥接，飞牛弹原生面板，不需要用户手势，可以连续走完。 */
async function askAll() {
  let done = 0
  for (const item of [...needAuth.value]) {
    if (await askOne(item.path)) done += 1
    await refreshRows()
  }
  emit('toast', done ? `已授权 ${done} 个目录` : '授权没有成功，可以逐个再试', !done)
}

function askAllOrNext() {
  if (hostMode) void askAll()
  else void askNext()
}
</script>

<template>
  <div class="modal-mask" :class="{ show: open }" @click.self="close">
    <div class="modal ga" style="width: min(560px, calc(100vw - 40px))">
      <h3>{{ title }}</h3>
      <p>
        备份文件里只有目录路径，没有飞牛给本应用的访问授权。下面这些目录现在读不到
        （或写不进去），授权之后扫描和整理才能正常工作。
      </p>

      <div v-if="needAuth.length" class="ga-list">
        <div v-for="r in needAuth" :key="r.path" class="ga-row">
          <div class="ga-info">
            <b>{{ r.label || '目录' }}</b>
            <code>{{ r.path }}</code>
            <span class="ga-why">{{ r.reason || '' }}</span>
          </div>
          <span class="ga-badge" :class="badge[r.status]?.cls">{{ badge[r.status]?.text }}</span>
        </div>
      </div>

      <div v-else class="ga-done">这些目录都已经可以访问，不需要再授权。</div>

      <details v-if="other.length" class="ga-other">
        <summary>其它 {{ other.length }} 个目录</summary>
        <div v-for="r in other" :key="r.path" class="ga-row">
          <div class="ga-info">
            <b>{{ r.label || '目录' }}</b>
            <code>{{ r.path }}</code>
            <span class="ga-why">{{ r.reason || '' }}</span>
          </div>
          <span class="ga-badge" :class="badge[r.status]?.cls">{{ badge[r.status]?.text }}</span>
        </div>
      </details>

      <div v-if="lastErr" class="err">{{ lastErr }}</div>
      <div v-if="!hostMode && remaining" class="ga-hint">
        浏览器会拦截连续弹窗，所以一次申请一个；点完回到这个窗口继续点下一个。
      </div>

      <div class="modal-actions">
        <button class="btn" :disabled="!!busy" @click="close">稍后再说</button>
        <button v-if="remaining" class="btn primary" :disabled="!!busy" @click="askAllOrNext">
          {{ busy ? '正在申请…' : hostMode ? `全部申请（${remaining}）` : `请求权限（${remaining}）` }}
        </button>
        <button v-else class="btn primary" @click="close">知道了</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ga-list { margin-top: 16px; display: flex; flex-direction: column; gap: 10px; max-height: 46vh; overflow: auto; }
.ga-row { display: flex; align-items: flex-start; gap: 10px; padding: 11px 12px; border: 1px solid var(--line-2);
  border-radius: 12px; background: var(--panel-2); }
.ga-info { min-width: 0; flex: 1; display: flex; flex-direction: column; gap: 3px; }
.ga-info b { font-size: 12.5px; font-weight: 600; color: var(--text); }
.ga-info code { font-size: 11.5px; color: var(--muted); word-break: break-all; }
.ga-why { font-size: 11.5px; color: var(--muted-2); }
.ga-badge { flex: none; font-size: 11px; padding: 3px 8px; border-radius: 999px; border: 1px solid var(--line-2); }
.ga-badge.ok { color: var(--accent); border-color: rgba(74, 222, 128, .35); }
.ga-badge.warn { color: #f4c05a; border-color: rgba(244, 192, 90, .35); }
.ga-badge.bad { color: var(--danger); border-color: rgba(255, 107, 107, .35); }
.ga-badge.mute { color: var(--muted-2); }
.ga-done { margin-top: 16px; padding: 12px; border-radius: 12px; background: var(--accent-dim);
  color: var(--text); font-size: 12.5px; }
.ga-other { margin-top: 14px; }
.ga-other summary { font-size: 12px; color: var(--muted); cursor: pointer; }
.ga-other .ga-row { margin-top: 8px; }
.ga-hint { margin-top: 10px; font-size: 11.5px; color: var(--muted-2); line-height: 1.6; }
</style>
