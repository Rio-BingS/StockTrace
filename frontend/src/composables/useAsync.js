import { getCurrentInstance, onActivated, onDeactivated, onUnmounted, ref } from 'vue'
import { createRequestGuard } from '../utils/requestGuard.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'

/**
 * 异步加载样板（ARC-06）：loading / error / data 三件套 + 竞态守卫（FEF-06 的 createRequestGuard）。
 * - fetcher({ signal }, ...args) 返回要放进 data 的值
 * - 新一次 run 会取消上一次；过期或主动取消的响应不写 data、不报错、不改 loading
 * - 在组件 setup 中调用时：卸载时取消；KeepAlive 切出时若正在加载则取消并记 interrupted，
 *   切回（onActivated）时自动以原参数重拉，避免假空态与区间/数据错配。
 */
export function useAsync(
  fetcher,
  { errorText = '加载失败', initial = null, onError, lifecycle = null } = {},
) {
  const data = ref(initial)
  const loading = ref(false)
  const error = ref('')
  const guard = createRequestGuard()
  let interrupted = false
  let lastArgs = []

  function abort() {
    guard.abort()
    loading.value = false
  }

  function handleDeactivated() {
    if (loading.value) {
      interrupted = true
      abort()
    }
  }

  function handleActivated() {
    if (interrupted) {
      interrupted = false
      run(...lastArgs)
    }
  }

  async function run(...args) {
    lastArgs = args
    interrupted = false
    const req = guard.next()
    loading.value = true
    error.value = ''
    try {
      const value = await fetcher({ signal: req.signal }, ...args)
      if (req.isLatest()) data.value = value
      return value
    } catch (e) {
      if (req.isLatest() && !isCanceled(e)) {
        error.value = errorMessage(e, errorText)
        onError?.(e)
      }
      return undefined
    } finally {
      if (req.isLatest()) loading.value = false
    }
  }

  if (lifecycle) {
    lifecycle.onUnmounted?.(abort)
    lifecycle.onDeactivated?.(handleDeactivated)
    lifecycle.onActivated?.(handleActivated)
  } else if (getCurrentInstance()) {
    onUnmounted(abort)
    onDeactivated(handleDeactivated)
    onActivated(handleActivated)
  }

  return { data, loading, error, run, abort }
}
