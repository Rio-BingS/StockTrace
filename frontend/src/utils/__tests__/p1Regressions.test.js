import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { netToneLabel } from '../sectorFlow.js'
import { cellClass } from '../screenerColumns.js'

const SRC = fileURLToPath(new URL('../../', import.meta.url))
const read = (rel) => readFileSync(join(SRC, rel), 'utf-8')

test('FE-H4：netToneLabel 空值返回「暂无数据」而不是「资金平衡」', () => {
  assert.equal(netToneLabel(null), '暂无数据')
  assert.equal(netToneLabel(undefined), '暂无数据')
  assert.equal(netToneLabel(0), '资金平衡')
  assert.equal(netToneLabel(100), '净流入')
  assert.equal(netToneLabel(-50), '净流出')
})

test('FE-H4：cellClass 仅对有方向涨跌/MACD 指标着色，非方向指标不染上涨红', () => {
  assert.equal(cellClass({ pct_5d: 3.2 }, { key: 'pct_5d', bool: false }), 'up')
  assert.equal(cellClass({ pct_5d: -1.5 }, { key: 'pct_5d', bool: false }), 'down')
  assert.equal(cellClass({ macd_hist: 0.2 }, { key: 'macd_hist', bool: false }), 'up')
  for (const key of ['pe_ttm', 'pb', 'turnover_rate', 'float_mv', 'rsi_6', 'up_days']) {
    assert.equal(cellClass({ [key]: 25 }, { key, bool: false }), '')
  }
})

test('FE-H4：SectorFlowStage 正确映射 20d 且 SectorInsights/MarketSectors 用 formatRate', () => {
  const stage = read('components/SectorFlowStage.vue')
  assert.match(stage, /'20d':\s*'20日累计'/)
  const insights = read('components/SectorInsights.vue')
  assert.match(insights, /summary\.breadth_pct == null/)
  assert.match(insights, /formatRate\(summary\.breadth_pct\)/)
  const sectors = read('views/MarketSectors.vue')
  assert.match(sectors, /formatRate\(summary\.breadth_pct\)/)
})

test('FE-H5：useAsync/DetectorSignalDetail/AlertPanel/StockDetail/Screener 接入请求守卫与取消', () => {
  assert.match(read('composables/useAsync.js'), /onDeactivated/)
  assert.match(read('components/DetectorSignalDetail.vue'), /createRequestGuard/)
  assert.match(read('components/AlertPanel.vue'), /createRequestGuard/)
  assert.match(read('views/StockDetail.vue'), /createRequestGuard/)
  assert.match(read('views/Screener.vue'), /manualGuard/)
})
