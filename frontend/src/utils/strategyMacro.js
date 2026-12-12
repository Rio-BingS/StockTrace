/** 策略中心与 L1 宏观水位（ERP）纯展示格式化工具 */

export const STRATEGY_TABS = [
  { key: 'macro', label: '宏观水位 (ERP)', ready: true, desc: '股债性价比与宽基估值温度计' },
  {
    key: 'risk',
    label: '中观风控',
    ready: true,
    desc: '市场宽度、行业拥挤度与 ETF 异动',
  },
  {
    key: 'etf',
    label: 'ETF 配置',
    ready: true,
    desc: '全天候逆波动率底仓与双动量参考',
  },
  {
    key: 'pead',
    label: '业绩超预期',
    ready: true,
    desc: '财报季 PEAD 筛选、质量排雷与 AI 公告拆解',
  },
]

export const VALID_TAB_KEYS = new Set(STRATEGY_TABS.map((t) => t.key))

export function normalizeStrategyTab(raw) {
  return VALID_TAB_KEYS.has(raw) ? raw : 'macro'
}

export function erpZoneClass(code) {
  switch (code) {
    case 'very_cheap':
      return 'zone-very-cheap'
    case 'cheap':
      return 'zone-cheap'
    case 'neutral_high':
      return 'zone-neutral'
    case 'expensive':
      return 'zone-expensive'
    default:
      return 'zone-unknown'
  }
}

export function fmtPct(value, digits = 2) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return `${Number(value).toFixed(digits)}%`
}

export function fmtSignedPct(value, digits = 1) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  const n = Number(value)
  const sign = n > 0 ? '+' : ''
  return `${sign}${n.toFixed(digits)}%`
}

export function fmtNum(value, digits = 2) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return Number(value).toFixed(digits)
}

export function clampPct(value) {
  if (value == null || Number.isNaN(Number(value))) return 0
  return Math.max(0, Math.min(100, Number(value)))
}

export function returnToneClass(value) {
  if (value == null || Number.isNaN(Number(value))) return ''
  const n = Number(value)
  if (n > 0) return 'up'
  if (n < 0) return 'down'
  return 'flat'
}
