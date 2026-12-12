/** L3 跨资产 ETF 配置页面选项与格式化工具 */

export const LOOKBACK_OPTIONS = [
  [20, '20日'],
  [25, '25日'],
  [40, '40日'],
]

export const MA_OPTIONS = [
  [120, 'MA120'],
  [200, 'MA200'],
  [60, 'MA60'],
  [0, '无均线过滤'],
]

export const REBAL_OPTIONS = [
  ['W', '周频'],
  ['2W', '双周'],
  ['M', '月频'],
]

export const TOP_K_OPTIONS = [
  [1, 'Top 1'],
  [2, 'Top 2'],
]

export function fmtTurnover(value) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return `${Number(value).toFixed(1)}x`
}

export function fmtRatio(value, digits = 2) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return Number(value).toFixed(digits)
}

export function maStatusText(aboveMa, maDays) {
  if (!maDays) return '已关闭'
  if (aboveMa === true) return '均线上方'
  if (aboveMa === false) return '均线下方'
  return '-'
}
