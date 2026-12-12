import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  breadthZoneClass,
  crowdLevelClass,
  etfSignalMeta,
  fmtYi,
  fmtYiFromYuan,
} from '../strategyRisk.js'

test('中观风控状态样式映射', () => {
  assert.equal(breadthZoneClass('ice'), 'tone-ok')
  assert.equal(breadthZoneClass('overheat'), 'tone-danger')
  assert.equal(breadthZoneClass('unknown'), 'tone-muted')
  assert.equal(crowdLevelClass('crowded'), 'tone-danger')
  assert.equal(crowdLevelClass('warm'), 'tone-warn')
  assert.equal(crowdLevelClass('normal'), 'tone-muted')
})

test('ETF 份额异动状态与金额格式化', () => {
  assert.equal(etfSignalMeta(null).label, '待积累快照')
  assert.equal(etfSignalMeta({ available: true, signal: 'sync_in' }).tone, 'tone-ok')
  assert.equal(etfSignalMeta({ available: true, signal: 'sync_out' }).tone, 'tone-danger')
  assert.equal(fmtYi(null), '-')
  assert.equal(fmtYi(181.64, 1), '181.6亿')
  assert.equal(fmtYiFromYuan(2.92e9, 1), '+29.2亿')
  assert.equal(fmtYiFromYuan(-5e8, 1), '-5.0亿')
  assert.equal(fmtYiFromYuan(null), '-')
})
