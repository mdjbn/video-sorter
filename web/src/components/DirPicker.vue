<script setup lang="ts">
import { ref, watch } from 'vue'
import Icon from './Icon.vue'
import { api, type DirEntry } from '../api'
import {
  appAuthBase,
  hostPickerReady,
  lastAuthorizedDir,
  pickDirFromHost,
  setAppAuthBase,
  startAppAuthPick,
} from '../fnos'

const props = defineProps<{ open: boolean; start?: string; title?: string }>()
const emit = defineEmits<{
  (e: 'update:open', v: boolean): void
  (e: 'pick', path: string): void
}>()

const cur = ref('')
const parent = ref<string | null>(null)
const dirs = ref<DirEntry[]>([])
const jump = ref('')
const loading = ref(false)
const err = ref('')
const denied = ref(false)
// 停在入口列表时不能再往上（path 为空）；进到任意一层都能回上一级，
// 存储池根目录的上一级就是入口列表（parent 为空字符串），所以这里不能只看 parent。
const canUp = ref(false)
// 飞牛宿主里才有系统文件选择器；它有「选择并授权」的能力，是访问用户自己文件夹的唯一正路
const hostOk = ref(false)
const hostBusy = ref(false)
// 浏览器直连时没有宿主桥接，改跳飞牛系统的 /app-auth 授权页（选完系统给应用授权）
const authBase = ref(appAuthBase())
const showAuthBase = ref(false)
// 最近一次授权到的目录，放在最上面方便直接复用
const lastAuth = ref('')
/**
 * 飞牛只授权「用户选中的那一个目录」，它的父目录仍然是不可读的。
 * 所以把授权目录当作浏览的顶：到这一层就不再给「上一级」，
 * 否则点上去必然是一句「没有读取权限」。
 */
const authRoot = ref('')

async function load(path?: string) {
  loading.value = true
  err.value = ''
  denied.value = false
  try {
    const r = await api.browse(path)
    cur.value = r.path
    parent.value = r.parent
    dirs.value = r.dirs
    denied.value = !!(r as any).denied
    jump.value = r.path
    canUp.value = !!r.path && r.path !== authRoot.value
  } catch (e: any) {
    err.value = e?.message || '读取目录失败'
    dirs.value = []
    canUp.value = false
  } finally {
    loading.value = false
  }
}

// 打开时优先落到当前值；如果那个目录不在允许范围内（比如老配置里的路径），
// 退回「存储池入口」列表，而不是把用户卡在一个红字错误上。
async function openAt(start?: string) {
  const s = (start || '').trim()
  if (s) {
    await load(s)
    if (!err.value) return
  }
  await load('')
}

watch(
  () => props.open,
  (v) => {
    if (!v) return
    openAt(props.start)
    lastAuth.value = lastAuthorizedDir()
    authRoot.value = lastAuth.value
    void hostPickerReady().then((ok) => {
      hostOk.value = ok
    })
  },
)

/**
 * 「用飞牛文件选择器选择」。
 * - 飞牛桌面里：调宿主桥接，选完立刻拿到路径（同时飞牛把目录授权给应用）
 * - 浏览器直连：开一个弹窗到飞牛系统的授权页，选完飞牛跳回本站的
 *   `fnos-auth-callback.html`，那个页面把结果 postMessage/localStorage 交回来，
 *   由 `awaitAppAuth` 收口（弹窗不会把用户正在填的表单冲掉）
 */
async function hostPick() {
  hostBusy.value = true
  err.value = ''
  try {
    if (hostOk.value) {
      const picked = await pickDirFromHost({ title: props.title || '选择文件夹' })
      if (picked !== undefined) {
        if (!picked) return
        authRoot.value = picked
        emit('pick', picked)
        emit('update:open', false)
        return
      }
      // 桥接没应答：退化到授权页，不再反复白等
      hostOk.value = false
    }
    const out = await startAppAuthPick()
    if (out.status === 'cancelled') return
    if (out.status === 'success' && out.path) {
      lastAuth.value = out.path
      authRoot.value = out.path
      emit('pick', out.path)
      emit('update:open', false)
      return
    }
    if (out.status !== 'cancel') err.value = out.error || '授权没有完成，请重试'
  } finally {
    hostBusy.value = false
  }
}

function saveAuthBase() {
  setAppAuthBase(authBase.value)
  authBase.value = appAuthBase()
  showAuthBase.value = false
}

/** 用上次授权到的目录（浏览器直连时选完回来，目录已在授权名单里，可直接进）。 */
function useLastAuth() {
  const p = lastAuth.value
  if (!p) return
  emit('pick', p)
  emit('update:open', false)
}

function enter(path: string) {
  load(path)
}
function up() {
  if (!canUp.value) return
  // parent 为空字符串表示「回到入口列表」，不能拿它当空值跳过。
  load(parent.value || '')
}
function go() {
  const p = jump.value.trim()
  if (p) load(p)
}
function choose() {
  if (!cur.value) return
  emit('pick', cur.value)
  emit('update:open', false)
}
function close() {
  emit('update:open', false)
}
</script>

<template>
  <div v-if="open" class="modal-mask show dp-mask" @click.self="close">
    <div class="modal dirp">
      <h3>{{ title || '选择文件夹' }}</h3>
      <p>点文件夹进到下一级，最后点「选择这个文件夹」。</p>

      <div class="dp-host">
        <button class="btn ghost sm" :disabled="hostBusy" @click="hostPick">
          <Icon name="folder" :size="14" />{{ hostBusy ? '正在打开…' : '用飞牛文件选择器选择（自动授权）' }}
        </button>
        <div class="dp-host-tip">
          <template v-if="hostOk">
            选自己的文件夹请用这个：飞牛会把该文件夹的访问权限授予本应用，选完就能在这里进去浏览。
          </template>
          <template v-else>
            当前是直接用浏览器打开的，飞牛不会自动把用户目录的权限给应用。点上面的按钮会跳到飞牛系统的授权页，
            选好文件夹后飞牛会授权给本应用，然后自动跳回来（地址是
            <a href="#" class="dp-link" @click.prevent="showAuthBase = !showAuthBase">飞牛系统地址：{{ authBase }}</a>）。
          </template>
        </div>
        <div v-if="!hostOk && showAuthBase" class="dp-authbase">
          <input v-model="authBase" class="field" spellcheck="false" placeholder="例如 http://192.168.5.100:5666" />
          <button class="btn ghost sm" @click="saveAuthBase">保存</button>
        </div>
        <button v-if="lastAuth" class="btn ghost sm dp-last" :title="lastAuth" @click="useLastAuth">
          <Icon name="check" :size="14" />使用上次授权的目录：{{ lastAuth }}
        </button>
      </div>

      <div v-if="authRoot && cur === authRoot" class="dp-hint dp-root">
        飞牛只授权了你选中的这一个文件夹，它的上一层还没有授权，所以「上一级」暂时不可用。
        想往上浏览，请重新点「用飞牛文件选择器选择」，这次选它的上一级目录。
      </div>
      <div class="dp-bar">
        <button class="btn ghost sm" :disabled="!canUp" title="上一级" @click="up">
          <Icon name="chevron-left" :size="14" />上一级
        </button>
        <input v-model="jump" class="field" spellcheck="false" placeholder="也可以直接输入路径" @keyup.enter="go" />
        <button class="btn ghost sm" @click="go">前往</button>
        <button class="btn ghost sm" title="重新读取当前目录" @click="load(cur)">刷新</button>
      </div>

      <div class="dp-list">
        <button v-for="d in dirs" :key="d.path" class="dp-row" :title="d.path" @click="enter(d.path)">
          <Icon name="folder" :size="15" />
          <span class="nm">{{ d.name }}</span>
          <Icon name="chevron-right" :size="14" />
        </button>
        <div v-if="loading" class="dp-hint">读取中…</div>
        <div v-else-if="err" class="dp-hint err">{{ err }}</div>
        <div v-else-if="denied" class="dp-hint">
          这个文件夹当前没有读取权限（可以点「上一级」返回）。<br />
          <template v-if="hostOk">
            要访问自己的文件夹，请用上面的「用飞牛文件选择器选择」，选完系统会给应用授权。
          </template>
          <template v-else>
            要访问自己的文件夹，请用上面的「用飞牛文件选择器选择」——会跳到飞牛系统的授权页，
            选完系统会给应用授权（也可以改用手机 App 上传，视频会落在应用自己的上传目录里）。
          </template>
        </div>
        <div v-else-if="!dirs.length" class="dp-hint">这个文件夹下没有子文件夹</div>
      </div>

      <div class="dp-cur" :title="cur">当前：<b>{{ cur || '存储空间（入口）' }}</b></div>
      <div class="modal-actions">
        <button class="btn ghost" @click="close">取消</button>
        <button class="btn primary" :disabled="!cur" @click="choose">
          <Icon name="check" :size="15" />选择这个文件夹
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 目录选择器经常是从别的弹窗里点开的（比如「新建标签」），而弹窗都是 z-index: 60。
   同层级时后渲染的压上面，标签弹窗在 DOM 里排在选择器之后，于是选择器会被盖住。
   这里单独抬到 90（toast 是 120，仍在最上）。 */
.dp-mask {
  z-index: 90;
}
.dirp {
  max-width: 560px;
}
.dp-host {
  margin: 8px 0 2px;
}
.dp-host .btn {
  width: 100%;
  justify-content: center;
}
.dp-host-tip {
  margin-top: 6px;
  font-size: 11.5px;
  line-height: 1.5;
  color: var(--muted-2, #8d98a8);
}
.dp-link {
  color: var(--accent, #4cc9f0);
  text-decoration: underline;
  text-underline-offset: 2px;
}
.dp-authbase {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.dp-authbase .field {
  flex: 1;
  min-width: 0;
}
.dp-last {
  width: 100%;
  justify-content: center;
  margin-top: 8px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.dp-bar {
  display: flex;
  gap: 8px;
  margin: 10px 0;
}
.dp-bar .field {
  flex: 1;
  min-width: 0;
}
.dp-list {
  max-height: 300px;
  overflow: auto;
  border: 1px solid var(--line, rgba(140, 155, 180, 0.22));
  border-radius: 10px;
  padding: 4px;
}
.dp-row {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}
.dp-row:hover {
  background: var(--hover, rgba(140, 155, 180, 0.14));
}
.dp-row .nm {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dp-hint {
  padding: 14px 10px;
  font-size: 12.5px;
  color: var(--muted-2, #8d98a8);
  text-align: center;
}
  .dp-root { margin: 0 0 8px; padding: 8px 10px; border-radius: 8px; background: rgba(255, 193, 7, .12); color: var(--text); }

.dp-hint.err {
  color: var(--danger, #f2705e);
}
.dp-cur {
  margin-top: 10px;
  font-size: 11.5px;
  color: var(--muted-2, #8d98a8);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.dp-cur b {
  color: var(--muted, #b6c0cf);
  font-weight: 600;
}
</style>
