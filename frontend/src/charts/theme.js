/**
 * 图表公共样式与调色板（ARC-06）：tooltip / 坐标轴原来在十余个组件里各写一份，
 * 色值还有两三套。现在所有图表颜色都从这里取，改主题只改这一处。
 *
 * ECharts 配置里不能直接写 CSS 变量，所以这里用十六进制；
 * 取值与 style.css 的 :root token 保持一致（改 token 时记得同步这里）。
 */

/** 表面层级：页面底 / 卡片 / 卡片内悬浮 / 内嵌面板 */
export const SURFACE = {
  page: '#0f0f1a',
  card: '#16213e',
  raised: '#1a2744',
  inset: '#111d34',
}

/** 文字：主要 / 次要 / 弱化（弱化色在卡片底上对比度 ≥4.5） */
export const TEXT = {
  primary: '#eeeeee',
  secondary: '#c5cddb',
  muted: '#9aa3b2',
}

/** 描边：常规 / 强调 */
export const BORDER = {
  subtle: '#22304d',
  strong: '#2f4a7a',
}

/** 品牌强调色（与 constants/colors.js 的 ACCENT 同值） */
export const ACCENT = '#5b9bff'

/** 信息态系列色：非涨跌语义（如探测器维度曲线），不用红绿 */
export const INFO = '#79c7ff'

/** 多系列对比调色板：首色为品牌蓝，其余为区分色，均避开涨跌红绿（FEX-01） */
export const SERIES_PALETTE = [ACCENT, '#ffb74d', '#ba68c8', '#4fc3f7', '#f06292']

/** 分时图标注色：现价/收盘（金）、阶段峰（橙）、阶段谷（浅蓝） */
export const INTRADAY = {
  current: '#ffd700',
  peak: '#ff9800',
  valley: '#4fc3f7',
}

/** 探测器热力图中段色：红=向上微变、绿=向下微变，中段深色=接近 0 */
export const HEAT = {
  up: '#3d1e2b',
  down: '#0f3d2e',
}

/** ETF 详情：成交额柱（蓝灰）与份额线（琥珀），均非涨跌语义 */
export const ETF_SERIES = {
  turnover: '#315e8c',
  share: '#d6a13c',
  shareAxis: '#9a8a5c',
}

export const TOOLTIP_STYLE = {
  backgroundColor: SURFACE.inset,
  borderColor: BORDER.strong,
  textStyle: { color: TEXT.secondary, fontSize: 12 },
}

/** 坐标轴文字（与 --text-muted 一致，对比度 ≥4.5）与轴线、分割线颜色 */
export const AXIS_LABEL_COLOR = TEXT.muted
export const AXIS_LINE_COLOR = BORDER.strong
export const SPLIT_LINE_COLOR = SURFACE.raised

export function tooltip(extra = {}) {
  return {
    ...TOOLTIP_STYLE,
    ...extra,
    textStyle: { ...TOOLTIP_STYLE.textStyle, ...(extra.textStyle || {}) },
  }
}

export function axisLabel(extra = {}) {
  return { color: AXIS_LABEL_COLOR, fontSize: 11, ...extra }
}

export const axisLine = { lineStyle: { color: AXIS_LINE_COLOR } }
export const splitLine = { lineStyle: { color: SPLIT_LINE_COLOR } }
