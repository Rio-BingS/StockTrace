import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

const SRC = fileURLToPath(new URL('../../', import.meta.url))
const read = (rel) => readFileSync(join(SRC, rel), 'utf-8')

test('FE-C1：StockTable 更新分组字段必须为 group（与 StockSerializer 一致）', () => {
  const src = read('components/StockTable.vue')
  assert.doesNotMatch(src, /stockApi\.update\([^)]*group_id\s*:/)
  assert.match(src, /stockApi\.update\([^)]*\bgroup\s*:/)
})

test('FE-H1：EtfDetailPanel 自定义结束日期 :max 不得绑定 customEnd 自身', () => {
  const src = read('components/EtfDetailPanel.vue')
  assert.doesNotMatch(src, /v-model="customEnd"[^>]*:max="customEnd"/)
  assert.match(src, /v-model="customEnd"[^>]*:max="beijingToday\(\)"/)
})

test('FE-H2：EtfDetailPanel 价格历史空态独立于 shareHistory 条件链', () => {
  const src = read('components/EtfDetailPanel.vue')
  const emptyIdx = src.indexOf('class="history-empty"')
  const shareIdx = src.indexOf('shareHistory?.available')
  assert.ok(emptyIdx > 0 && shareIdx > 0 && emptyIdx < shareIdx)
  assert.doesNotMatch(src, /\?\?\s*'-'\s*\}\}%/)
})

test('FE-H3：Settings 弹窗表单错误渲染在 Teleport 弹窗内部而非遮罩后', () => {
  const src = read('views/Settings.vue')
  const modalStart = src.indexOf('class="modal"')
  const modalEnd = src.indexOf('</Teleport>')
  const modalHtml = src.slice(modalStart, modalEnd)
  assert.match(modalHtml, /v-if="formError"/)
})
