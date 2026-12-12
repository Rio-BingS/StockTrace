/** L2 中观风控展示映射与格式化工具 */

export function breadthZoneClass(code) {
  switch (code) {
    case 'ice':
      return 'tone-ok'
    case 'healthy':
      return 'tone-accent'
    case 'weak':
      return 'tone-warn'
    case 'overheat':
      return 'tone-danger'
    default:
      return 'tone-muted'
  }
}

export function crowdLevelClass(level) {
  switch (level) {
    case 'crowded':
      return 'tone-danger'
    case 'warm':
      return 'tone-warn'
    default:
      return 'tone-muted'
  }
}

const ETF_SIGNAL_META = {
  sync_in: {
    label: '同步大额净申购',
    tone: 'tone-ok',
    hint: '多只宽基 ETF 同日大额净申购，常见于左侧托底或机构配置',
  },
  sync_out: {
    label: '同步大额净赎回',
    tone: 'tone-danger',
    hint: '多只宽基 ETF 同日大额净赎回，注意高位降温或套利赎回',
  },
  mixed: {
    label: '多空分化异动',
    tone: 'tone-warn',
    hint: '部分宽基大额净申购、部分大额净赎回，结构调仓为主',
  },
  none: {
    label: '无同步异动',
    tone: 'tone-muted',
    hint: '宽基 ETF 单日份额变化未触及同步异动阈值',
  },
}

export function etfSignalMeta(signals) {
  if (!signals || !signals.available) {
    return {
      label: '待积累快照',
      tone: 'tone-muted',
      hint: signals?.message || '宽基 ETF 份额快照不足两日，收盘积累后自动显示',
    }
  }
  return ETF_SIGNAL_META[signals.signal] || ETF_SIGNAL_META.none
}

export function fmtYi(value, digits = 1) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  return `${Number(value).toFixed(digits)}亿`
}

export function fmtYiFromYuan(value, digits = 1) {
  if (value == null || Number.isNaN(Number(value))) return '-'
  const yi = Number(value) / 1e8
  const sign = yi > 0 ? '+' : ''
  return `${sign}${yi.toFixed(digits)}亿`
}
