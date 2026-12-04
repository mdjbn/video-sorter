/** 首次使用的引导弹层状态：只存在浏览器本地，不落服务端。 */
import { ref } from 'vue'

const KEY = 'vs_onboard_v1'

export const onboardingOpen = ref(false)

export function hasSeenOnboarding(): boolean {
  try {
    return localStorage.getItem(KEY) === '1'
  } catch {
    // 隐私模式拿不到 localStorage：当成看过，别每次打开都弹
    return true
  }
}

export function openOnboarding() {
  onboardingOpen.value = true
}

export function closeOnboarding() {
  onboardingOpen.value = false
  try {
    localStorage.setItem(KEY, '1')
  } catch {
    /* 忽略 */
  }
}

/** 登录后调用：没看过就弹一次。 */
export function maybeOpenOnboarding() {
  if (!hasSeenOnboarding()) onboardingOpen.value = true
}
