/** L4 业绩超预期（PEAD）+ 质量滤网纯展示与参数构建工具 */

export const PEAD_MODES = [
  {
    key: 'forecast',
    label: '业绩预告 + 质量滤网',
    hint: '第一时间捕捉预增/扭亏公告，叠加财报底表排雷',
  },
  { key: 'report', label: '正式财报高增', hint: '全市场正式季报/年报，同比+环比双增且现金流扎实' },
]

export const PEAD_SORT_OPTIONS = [
  { key: 'announce_date', label: '最新公告日期' },
  { key: 'growth', label: '净利润增速' },
  { key: 'roe', label: 'ROE 高低' },
]

export function forecastTypeClass(type) {
  switch (type) {
    case '预增':
    case '扭亏':
      return 'tone-up'
    case '略增':
    case '续盈':
    case '正式财报':
      return 'tone-info'
    case '预减':
    case '略减':
    case '首亏':
    case '增亏':
      return 'tone-down'
    default:
      return 'tone-neutral'
  }
}

export function flagBadgeClass(level) {
  switch (level) {
    case 'danger':
      return 'flag-danger'
    case 'warn':
      return 'flag-warn'
    case 'ok':
      return 'flag-ok'
    default:
      return 'flag-neutral'
  }
}

export function fmtYiNullable(value, digits = 2) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return `${Number(value).toFixed(digits)}亿`
}

export function fmtRatio(value, digits = 2) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return `${Number(value).toFixed(digits)}x`
}

export function buildPeadQuery(filters, { force = false } = {}) {
  const params = {
    mode: filters.mode || 'forecast',
    min_growth: filters.minGrowth,
    min_roe: filters.minRoe,
    require_positive_ocf: filters.requirePositiveOcf ? 1 : 0,
    exclude_st: filters.excludeSt ? 1 : 0,
    sort_by: filters.sortBy || 'announce_date',
  }
  if (filters.period) params.period = filters.period
  if (filters.mode === 'forecast') {
    params.only_positive = filters.onlyPositive ? 1 : 0
    params.require_deducted_ok = filters.requireDeductedOk ? 1 : 0
  } else {
    params.require_qoq = filters.requireQoq ? 1 : 0
  }
  const q = (filters.search || '').trim()
  if (q) params.q = q
  if (force) params.force = 1
  return params
}
