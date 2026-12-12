import test from 'node:test'
import assert from 'node:assert/strict'
import {
  PEAD_MODES,
  PEAD_SORT_OPTIONS,
  buildPeadQuery,
  flagBadgeClass,
  fmtRatio,
  fmtYiNullable,
  forecastTypeClass,
} from '../strategyPead.js'

test('PEAD 常量与标签映射', () => {
  assert.deepEqual(
    PEAD_MODES.map((m) => m.key),
    ['forecast', 'report'],
  )
  assert.deepEqual(
    PEAD_SORT_OPTIONS.map((s) => s.key),
    ['announce_date', 'growth', 'roe'],
  )
  assert.equal(forecastTypeClass('预增'), 'tone-up')
  assert.equal(forecastTypeClass('扭亏'), 'tone-up')
  assert.equal(forecastTypeClass('正式财报'), 'tone-info')
  assert.equal(forecastTypeClass('首亏'), 'tone-down')
  assert.equal(forecastTypeClass('不确定'), 'tone-neutral')

  assert.equal(flagBadgeClass('danger'), 'flag-danger')
  assert.equal(flagBadgeClass('warn'), 'flag-warn')
  assert.equal(flagBadgeClass('ok'), 'flag-ok')
  assert.equal(flagBadgeClass('other'), 'flag-neutral')
})

test('数值格式化保留空值语义（不伪造 0）', () => {
  assert.equal(fmtYiNullable(null), '-')
  assert.equal(fmtYiNullable(undefined), '-')
  assert.equal(fmtYiNullable(4.756), '4.76亿')
  assert.equal(fmtRatio(null), '-')
  assert.equal(fmtRatio(1.125), '1.13x')
})

test('buildPeadQuery 按模式组装参数', () => {
  const f = buildPeadQuery(
    {
      mode: 'forecast',
      period: '20260930',
      minGrowth: 30,
      minRoe: 5,
      onlyPositive: true,
      requirePositiveOcf: true,
      requireDeductedOk: true,
      excludeSt: true,
      sortBy: 'growth',
      search: ' 600001 ',
    },
    { force: true },
  )
  assert.deepEqual(f, {
    mode: 'forecast',
    period: '20260930',
    min_growth: 30,
    min_roe: 5,
    only_positive: 1,
    require_positive_ocf: 1,
    require_deducted_ok: 1,
    exclude_st: 1,
    sort_by: 'growth',
    q: '600001',
    force: 1,
  })

  const r = buildPeadQuery({
    mode: 'report',
    period: '',
    minGrowth: 20,
    minRoe: 8,
    requirePositiveOcf: false,
    requireQoq: true,
    excludeSt: true,
    sortBy: 'roe',
    search: '',
  })
  assert.equal(r.mode, 'report')
  assert.equal(r.require_qoq, 1)
  assert.equal(r.require_positive_ocf, 0)
  assert.equal('period' in r, false)
  assert.equal('only_positive' in r, false)
  assert.equal('force' in r, false)
})
