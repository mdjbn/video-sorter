<script setup lang="ts">
import Icon from './Icon.vue'
import { closeOnboarding, onboardingOpen } from '../onboard'

const steps = [
  { t: '添加视频源', d: '管理 → 视频库 → 添加源文件夹，选一个存储空间里的文件夹（里面的视频会被扫进来）。' },
  { t: '建标签', d: '管理 → 标签管理 → 新建标签。每个标签对应一个目标文件夹，整理时视频会被移过去。' },
  { t: '分类', d: '在播放页看视频，点视频下方的标签给它分类；一个视频只归一个标签。' },
  { t: '整理', d: '管理 → 整理 → 取消这次不想动的标签 → 点「开始整理」。' },
  { t: '反悔就撤销', d: '整理完在「整理记录」里点撤销，文件会搬回原处。' },
]
</script>

<template>
  <div v-if="onboardingOpen" class="modal-mask show ob-mask">
    <div class="modal ob">
      <h3>怎么用「视频整理」</h3>
      <p>五步就够：先告诉它视频在哪，再定几个标签，然后边看边分类，最后一键归位。</p>
      <ol class="ob-list">
        <li v-for="(s, i) in steps" :key="i">
          <span class="ob-n">{{ i + 1 }}</span>
          <div>
            <b>{{ s.t }}</b>
            <span class="ob-d">{{ s.d }}</span>
          </div>
        </li>
      </ol>
      <div class="modal-actions">
        <button class="btn primary" @click="closeOnboarding">
          <Icon name="check" :size="15" />知道了
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 比目录选择器（90）更高，比 toast（120）低 */
.ob-mask {
  z-index: 110;
}
.ob {
  max-width: 520px;
}
.ob-list {
  list-style: none;
  margin: 12px 0 4px;
  padding: 0;
  display: grid;
  gap: 10px;
}
.ob-list li {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}
.ob-n {
  flex: 0 0 auto;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--accent, #5b8cff);
  color: #fff;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1;
  font-variant-numeric: tabular-nums;
  display: grid;
  place-items: center;
  margin-top: 1px;
}
.ob-list b {
  display: block;
  font-size: 13px;
  color: var(--text, #e8edf6);
}
/* 只作用于说明文字：不能用 .ob-list span，那会把 .ob-n 圆标也一起改掉（数字会跑到左上角） */
.ob-d {
  display: block;
  margin-top: 2px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--muted, #b6c0cf);
}
</style>
