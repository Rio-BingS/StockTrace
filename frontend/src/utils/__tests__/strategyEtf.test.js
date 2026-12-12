import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  LOOKBACK_OPTIONS,
  MA_OPTIONS,
  REBAL_OPTIONS,
  TOP_K_OPTIONS,
  fmtRatio,
  fmtTurnover,
  maStatusText,
} from '../strategyEtf.js'

test('ETF 配置参数选项完整', () => {
  assert.deepEqual(
    LOOKBACK_OPTIONS.map((o) => o[0]),
    [20, 25, 40],
  )
  assert.deepEqual(
    MA_OPTIONS.map((o) => o[0]),
    [120, 200, 60, 0],
  )
  assert.deepEqual(
    REBAL_OPTIONS.map((o) => o[0]),
    ['W', '2W', 'M'],
  )
  assert.deepEqual(
    TOP_K_OPTIONS.map((o) => o[0]),
    [1, 2],
  )
})

test('ETF 配置格式化工具：空值返回短横线', () => {
  assert.equal(fmtTurnover(null), '-')
  assert.equal(fmtTurnover(0.54), '0.5x')
  assert.equal(fmtRatio(null), '-')
  assert.equal(fmtRatio(1.096, 2), '1.10')
  assert.equal(maStatusText(true, 120), '均线上方')
  assert.equal(maStatusText(false, 120), '均线下方')
  assert.equal(maStatusText(true, 0), '已关闭')
  assert.equal(maStatusText(null, 120), '-')
})
