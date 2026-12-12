import { test } from 'node:test'
import assert from 'node:assert/strict'
import { useAsync } from '../../composables/useAsync.js'
import { FLOW_PERIODS, FLOW_PERIODS_WITH_CUSTOM, NORTH_PERIODS } from '../../constants/periods.js'
import { dirText, SEVERITY_LABEL } from '../../constants/labels.js'
import { axisLabel, tooltip } from '../../charts/theme.js'

function deferred() {
  let resolve, reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

test('useAsync：成功写 data，失败给统一文案（ARC-06）', async () => {
  const ok = useAsync(async () => 42)
  await ok.run()
  assert.equal(ok.data.value, 42)
  assert.equal(ok.loading.value, false)

  const bad = useAsync(
    async () => {
      throw { response: { status: 500, data: '' } }
    },
    { errorText: '加载失败' },
  )
  await bad.run()
  assert.match(bad.error.value, /加载失败/)
  assert.equal(bad.data.value, null)
})

test('useAsync：新请求取消旧请求，旧响应晚到不覆盖', async () => {
  const calls = []
  const s = useAsync(({ signal }) => {
    const d = deferred()
    calls.push({ d, signal })
    return d.promise
  })
  const first = s.run()
  const second = s.run()
  assert.ok(calls[0].signal.aborted)
  calls[1].d.resolve('new')
  await second
  calls[0].d.resolve('old')
  await first
  assert.equal(s.data.value, 'new')
  assert.equal(s.loading.value, false)
})

test('useAsync：KeepAlive 切出中止后，切回时以原参数自动重拉（M16）', async () => {
  const hooks = {}
  const calls = []
  const s = useAsync(
    ({ signal }, arg) => {
      const d = deferred()
      calls.push({ d, signal, arg })
      return d.promise
    },
    {
      lifecycle: {
        onDeactivated: (fn) => (hooks.deactivated = fn),
        onActivated: (fn) => (hooks.activated = fn),
        onUnmounted: (fn) => (hooks.unmounted = fn),
      },
    },
  )

  const p1 = s.run('3m')
  assert.equal(s.loading.value, true)
  hooks.deactivated()
  assert.ok(calls[0].signal.aborted)
  assert.equal(s.loading.value, false)
  calls[0].d.reject({ name: 'CanceledError' })
  await p1

  hooks.activated()
  assert.equal(calls.length, 2)
  assert.equal(calls[1].arg, '3m')
  calls[1].d.resolve({ period: '3m' })
  await calls[1].d.promise
  await new Promise((r) => setTimeout(r, 0))
  assert.deepEqual(s.data.value, { period: '3m' })
  assert.equal(s.loading.value, false)

  // 已加载完成后再切出切回，不重复发请求
  hooks.deactivated()
  hooks.activated()
  assert.equal(calls.length, 2)
})

test('区间选项与标签常量', () => {
  assert.equal(FLOW_PERIODS.at(-1)[0], 'ytd')
  assert.equal(FLOW_PERIODS_WITH_CUSTOM.at(-1)[0], 'custom')
  assert.deepEqual(NORTH_PERIODS.map((p) => p[0]).slice(-2), ['1y', 'ytd'])
  assert.equal(SEVERITY_LABEL.high, '高')
  assert.equal(dirText('down'), '↓')
  assert.equal(tooltip({ trigger: 'axis' }).trigger, 'axis')
  assert.equal(axisLabel({ fontSize: 10 }).fontSize, 10)
})
