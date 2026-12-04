<script setup lang="ts">
import { ref, watch } from 'vue'
import Icon from './Icon.vue'
import { api, type DirEntry } from '../api'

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
    canUp.value = !!r.path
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
  },
)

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

      <div class="dp-bar">
        <button class="btn ghost sm" :disabled="!canUp" title="上一级" @click="up">
          <Icon name="chevron-left" :size="14" />上一级
        </button>
        <input v-model="jump" class="field" spellcheck="false" placeholder="也可以直接输入路径" @keyup.enter="go" />
        <button class="btn ghost sm" @click="go">前往</button>
      </div>

      <div class="dp-list">
        <button v-for="d in dirs" :key="d.path" class="dp-row" :title="d.path" @click="enter(d.path)">
          <Icon name="folder" :size="15" />
          <span class="nm">{{ d.name }}</span>
          <Icon name="chevron-right" :size="14" />
        </button>
        <div v-if="loading" class="dp-hint">读取中…</div>
        <div v-else-if="err" class="dp-hint err">{{ err }}</div>
        <div v-else-if="denied" class="dp-hint">这个文件夹当前没有读取权限（可以点「上一级」返回）</div>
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
