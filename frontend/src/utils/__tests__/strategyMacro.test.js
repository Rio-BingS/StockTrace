import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  STRATEGY_TABS,
  clampPct,
  erpZoneClass,
  fmtNum,
  fmtPct,
  fmtSignedPct,
  normalizeStrategyTab,
  returnToneClass,
} from '../strategyMacro.js'

test('normalizeStrategyTab：仅认白名单 tab，其余回退 macro', () => {
  assert.equal(STRATEGY_TABS.length, 4)
  assert.equal(normalizeStrategyTab('macro'), 'macro')
  assert.equal(normalizeStrategyTab('etf'), 'etf')
  assert.equal(normalizeStrategyTab('unknown'), 'macro')
  assert.equal(normalizeStrategyTab(undefined), 'macro')
})

test('erpZoneClass：五档水位正确映射样式类', () => {
  assert.equal(erpZoneClass('very_cheap'), 'zone-very-cheap')
  assert.equal(erpZoneClass('cheap'), 'zone-cheap')
  assert.equal(erpZoneClass('neutral_high'), 'zone-neutral')
  assert.equal(erpZoneClass('expensive'), 'zone-expensive')
  assert.equal(erpZoneClass('other'), 'zone-unknown')
})

test('数值与百分比格式化：空值返回短横线，不伪装 0', () => {
  assert.equal(fmtPct(null), '-')
  assert.equal(fmtPct(6.432, 2), '6.43%')
  assert.equal(fmtSignedPct(15.14, 1), '+15.1%')
  assert.equal(fmtSignedPct(-14.7, 1), '-14.7%')
  assert.equal(fmtSignedPct(0, 1), '0.0%')
  assert.equal(fmtSignedPct(undefined), '-')
  assert.equal(fmtNum(12.583, 2), '12.58')
  assert.equal(fmtNum(null), '-')
  assert.equal(clampPct(-5), 0)
  assert.equal(clampPct(120), 100)
  assert.equal(clampPct(54.1), 54.1)
  assert.equal(returnToneClass(3.2), 'up')
  assert.equal(returnToneClass(-1.1), 'down')
  assert.equal(returnToneClass(0), 'flat')
  assert.equal(returnToneClass(null), '')
})
