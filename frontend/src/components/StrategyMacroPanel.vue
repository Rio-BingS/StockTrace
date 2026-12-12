<script setup>
// L1 宏观水位：股债性价比（ERP = 100/PE_TTM - 10Y国债收益率）+ 宽基估值温度计 + 历史前瞻赔率。
import { computed, onActivated, onMounted, onUnmounted, ref } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TooltipComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import MarketDataStatus from './MarketDataStatus.vue'
import { strategyApi } from '../api/stocks.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { onActivateKey } from '../utils/a11y.js'
import {
  ACCENT,
  AXIS_LINE_COLOR,
  INFO,
  SPLIT_LINE_COLOR,
  TEXT,
  axisLabel,
  tooltip,
} from '../charts/theme.js'
import {
  clampPct,
  erpZoneClass,
  fmtNum,
  fmtPct,
  fmtSignedPct,
  returnToneClass,
} from '../utils/strategyMacro.js'

use([
  LineChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  MarkLineComponent,
  DataZoomComponent,
  CanvasRenderer,
])

const loading = ref(false)
const error = ref('')
const data = ref(null)
const selectedIndex = ref('沪深300')
let abortedOnDeactivate = false

const guard = createRequestGuard()

async function load({ force = false } = {}) {
  const req = guard.next()
  loading.value = true
  error.value = ''
  abortedOnDeactivate = false
  try {
    const params = { index: selectedIndex.value }
    if (force) params.force = 1
    const res = await strategyApi.getMacro(params, { signal: req.signal })
    if (req.isLatest()) {
      data.value = res.data
      if (res.data?.selected_index) selectedIndex.value = res.data.selected_index
    }
  } catch (e) {
    if (req.isLatest() && !isCanceled(e)) {
      error.value = errorMessage(e, '加载宏观水位（ERP）失败')
    }
  } finally {
    if (req.isLatest()) loading.value = false
  }
}

function selectIndex(name) {
  if (selectedIndex.value === name && data.value?.selected?.name === name) return
  selectedIndex.value = name
  load()
}

const selected = computed(() => data.value?.selected || null)
const bond = computed(() => data.value?.bond || null)
const marketPe = computed(() => data.value?.market_pe || null)

const chartOption = computed(() => {
  const rows = selected.value?.series || []
  if (!rows.length) return null
  const dates = rows.map((r) => r.date)
  const erps = rows.map((r) => r.erp)
  const closes = rows.map((r) => r.close)
  const bands = selected.value?.bands_5y || {}
  const markLines = []
  if (bands.p80 != null) {
    markLines.push({
      yAxis: bands.p80,
      name: '5年80%分位',
      lineStyle: { color: '#5eead4', type: 'dashed', width: 1 },
      label: { formatter: `80%分位 ${bands.p80}%`, color: '#5eead4', fontSize: 10 },
    })
  }
  if (bands.p50 != null) {
    markLines.push({
      yAxis: bands.p50,
      name: '5年中位',
      lineStyle: { color: TEXT.muted, type: 'dotted', width: 1 },
      label: { formatter: `中位 ${bands.p50}%`, color: TEXT.muted, fontSize: 10 },
    })
  }
  if (bands.p20 != null) {
    markLines.push({
      yAxis: bands.p20,
      name: '5年20%分位',
      lineStyle: { color: '#ff8a65', type: 'dashed', width: 1 },
      label: { formatter: `20%分位 ${bands.p20}%`, color: '#ff8a65', fontSize: 10 },
    })
  }

  return {
    backgroundColor: 'transparent',
    tooltip: tooltip({
      trigger: 'axis',
      axisPointer: { type: 'cross' },
    }),
    legend: {
      top: 0,
      right: 8,
      textStyle: { color: TEXT.secondary, fontSize: 11 },
    },
    grid: { left: 10, right: 12, top: 32, bottom: 52, containLabel: true },
    xAxis: {
      type: 'category',
      data: dates,
      axisLine: { lineStyle: { color: AXIS_LINE_COLOR } },
      axisLabel: axisLabel({ fontSize: 11 }),
      axisTick: { show: false },
    },
    yAxis: [
      {
        type: 'value',
        name: 'ERP (%)',
        nameTextStyle: { color: TEXT.muted, fontSize: 11 },
        splitLine: { lineStyle: { color: SPLIT_LINE_COLOR } },
        axisLabel: axisLabel({ formatter: '{value}%' }),
      },
      {
        type: 'value',
        name: '指数点位',
        nameTextStyle: { color: TEXT.muted, fontSize: 11 },
        splitLine: { show: false },
        axisLabel: axisLabel(),
        scale: true,
      },
    ],
    dataZoom: [
      { type: 'inside', start: 35, end: 100 },
      {
        type: 'slider',
        height: 18,
        bottom: 6,
        start: 35,
        end: 100,
        borderColor: SPLIT_LINE_COLOR,
        textStyle: { color: TEXT.muted, fontSize: 10 },
      },
    ],
    series: [
      {
        name: `${selected.value.name} ERP (%)`,
        type: 'line',
        yAxisIndex: 0,
        data: erps,
        symbol: 'none',
        smooth: false,
        lineStyle: { color: ACCENT, width: 2 },
        markLine: {
          silent: true,
          symbol: 'none',
          data: markLines,
        },
      },
      {
        name: `${selected.value.name} 点位`,
        type: 'line',
        yAxisIndex: 1,
        data: closes,
        symbol: 'none',
        smooth: false,
        lineStyle: { color: INFO, width: 1.4, opacity: 0.75 },
      },
    ],
  }
})

onMounted(() => load())
onActivated(() => {
  if (abortedOnDeactivate || !data.value) load()
})
onUnmounted(() => {
  abortedOnDeactivate = loading.value
  guard.abort()
})
</script>

<template>
  <div class="macro-panel">
    <div class="toolbar">
      <p class="sub">
        用
        <b>100 / PE_TTM − 10年期国债收益率</b>
        衡量股票相对无风险利率的赔率水位，辅助管理中长期仓位与定投倍率。
      </p>
      <button class="btn btn-sm" :disabled="loading" @click="load({ force: true })">
        {{ loading ? '刷新中...' : '强制刷新' }}
      </button>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>
    <MarketDataStatus :meta="data?.meta" fallback="宏观水位数据来自公开利率与宽基估值接口。" />

    <!-- 利率与全 A 估值概览条 -->
    <div v-if="bond || marketPe" class="kpi-strip">
      <div class="kpi-card">
        <label>中国 10Y 国债</label>
        <b>{{ fmtPct(bond?.cn_10y, 2) }}</b>
        <small>{{ bond?.date || '-' }}</small>
      </div>
      <div class="kpi-card">
        <label>10Y − 2Y 期限利差</label>
        <b>{{ fmtPct(bond?.spread_10_2, 2) }}</b>
        <small>2Y {{ fmtPct(bond?.cn_2y, 2) }} · 30Y {{ fmtPct(bond?.cn_30y, 2) }}</small>
      </div>
      <div class="kpi-card">
        <label>美国 10Y 国债</label>
        <b>{{ fmtPct(bond?.us_10y, 2) }}</b>
        <small>中美利差 {{ fmtSignedPct(bond?.spread_cn_us, 2) }}</small>
      </div>
      <div class="kpi-card">
        <label>全 A 中位 PE-TTM</label>
        <b>{{ fmtNum(marketPe?.middle_pe_ttm, 2) }}</b>
        <small>
          近10年分位 {{ fmtPct(marketPe?.quantile_10y, 1) }} · 全史
          {{ fmtPct(marketPe?.quantile_all, 1) }}
        </small>
      </div>
    </div>

    <!-- 4 只宽基指数 ERP 水位卡片 -->
    <section v-if="data?.indices?.length" class="index-grid">
      <article
        v-for="item in data.indices"
        :key="item.name"
        class="index-card"
        :class="{ active: selectedIndex === item.name }"
        tabindex="0"
        role="button"
        :aria-pressed="selectedIndex === item.name ? 'true' : 'false'"
        @click="selectIndex(item.name)"
        @keydown="onActivateKey($event, () => selectIndex(item.name))"
      >
        <div class="index-head">
          <span class="index-name">{{ item.name }}</span>
          <span class="zone-pill" :class="erpZoneClass(item.zone?.code)">{{
            item.zone?.label || '-'
          }}</span>
        </div>
        <div class="erp-main">
          <span class="erp-val">{{ fmtPct(item.erp, 2) }}</span>
          <span class="erp-meta">PE {{ fmtNum(item.pe, 2) }}</span>
        </div>
        <div class="pct-bar-wrap">
          <div class="pct-label">
            <span>5年无前视分位</span>
            <b>{{ fmtPct(item.erp_pct_5y, 1) }}</b>
          </div>
          <div class="pct-track">
            <div
              class="pct-fill"
              :class="erpZoneClass(item.zone?.code)"
              :style="{ width: clampPct(item.erp_pct_5y) + '%' }"
            />
          </div>
        </div>
        <div class="hint-row">
          <span
            >参考权益仓位：<b>{{ item.zone?.position_hint }}</b></span
          >
          <span
            >定投参考：<b>{{ item.zone?.dca_hint }}</b></span
          >
        </div>
      </article>
    </section>

    <div v-else-if="!loading && !error" class="empty-state">
      {{ data?.message || '暂无宏观水位数据，请稍后重试。' }}
    </div>

    <!-- 选中指数：ERP 历史双轴走势图 -->
    <section v-if="selected && chartOption" class="card">
      <div class="card-head">
        <div>
          <h2>{{ selected.name }} 股债性价比（ERP）历史走势</h2>
          <p class="card-sub">
            覆盖 {{ selected.latest?.start_date }} 至今（共 {{ selected.latest?.history_count }}
            个月度观测点）；虚线为近 5 年 80% / 50% / 20% 分位线。
          </p>
        </div>
        <div class="latest-tags">
          <span
            >最新 ERP <b>{{ fmtPct(selected.latest?.erp, 2) }}</b></span
          >
          <span
            >全史分位 <b>{{ fmtPct(selected.latest?.erp_pct_all, 1) }}</b></span
          >
        </div>
      </div>
      <v-chart :option="chartOption" autoresize style="height: 320px; width: 100%" />
    </section>

    <!-- 历史前瞻赔率实证对照表 -->
    <section v-if="selected?.payoff_stats?.length" class="card">
      <div class="card-head">
        <div>
          <h2>{{ selected.name }} 历史各 ERP 区间前瞻赔率（严格无前视）</h2>
          <p class="card-sub">
            每个历史月份仅使用当时及之前的 5 年数据计算分位，再统计其后 6 个月 / 12
            个月指数真实涨跌幅（仅纳入已走完窗口的历史月份）。
          </p>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ERP 5年分位区间</th>
              <th>水位定义</th>
              <th>历史月数</th>
              <th>未来6M均值</th>
              <th>6M胜率</th>
              <th>未来12M均值</th>
              <th>12M胜率</th>
              <th>12M最差回撤</th>
              <th>参考仓位</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in selected.payoff_stats"
              :key="row.code"
              :class="{ current: selected.latest?.zone?.code === row.code }"
            >
              <td>{{ row.range_label }}</td>
              <td>
                <span class="zone-pill" :class="erpZoneClass(row.code)">{{ row.label }}</span>
              </td>
              <td>{{ row.months }}</td>
              <td :class="returnToneClass(row.avg_6m)">{{ fmtSignedPct(row.avg_6m, 1) }}</td>
              <td>{{ fmtPct(row.win_6m, 0) }}</td>
              <td :class="returnToneClass(row.avg_12m)">{{ fmtSignedPct(row.avg_12m, 1) }}</td>
              <td>{{ fmtPct(row.win_12m, 0) }}</td>
              <td :class="returnToneClass(row.worst_12m)">{{ fmtSignedPct(row.worst_12m, 1) }}</td>
              <td>{{ row.position_hint }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="caveat">
        风险提示：ERP 是中长期赔率温度计，不是精准抄底逃顶信号。当经济下行或无风险利率快速走低时，高
        ERP 可能长期钝化，请分批执行并配合大类资产分散。
      </p>
    </section>
  </div>
</template>

<style scoped>
.macro-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.sub {
  color: var(--text-muted);
  font-size: var(--fs-sm);
}
.sub b {
  color: var(--text-secondary);
}
.error-box {
  background: var(--danger-bg);
  color: var(--danger);
  border: 1px solid var(--danger-border);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
}
.kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-2);
}
.kpi-card {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
}
.kpi-card label {
  display: block;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.kpi-card b {
  display: block;
  margin-top: var(--space-1);
  font-size: var(--fs-lg);
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.kpi-card small {
  display: block;
  margin-top: 2px;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.index-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-3);
}
.index-card {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  cursor: pointer;
  transition:
    border-color var(--ease),
    background var(--ease);
}
.index-card:hover {
  background: var(--surface-2);
  border-color: var(--border-strong);
}
.index-card.active {
  border-color: var(--accent);
  background: var(--surface-2);
  box-shadow: var(--ring);
}
.index-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}
.index-name {
  font-size: var(--fs-base);
  font-weight: 600;
  color: var(--text-primary);
}
.zone-pill {
  border-radius: var(--radius-xs);
  padding: 2px 7px;
  font-size: var(--fs-xs);
  white-space: nowrap;
}
.zone-very-cheap {
  color: var(--ok);
  background: var(--ok-bg);
}
.zone-cheap {
  color: var(--accent);
  background: var(--accent-soft);
}
.zone-neutral {
  color: var(--warn);
  background: var(--warn-bg);
}
.zone-expensive {
  color: var(--danger);
  background: var(--danger-bg);
}
.zone-unknown {
  color: var(--text-muted);
  background: var(--surface-inset);
}
.erp-main {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin: var(--space-2) 0;
}
.erp-val {
  font-size: var(--fs-xl);
  font-weight: 700;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.erp-meta {
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.pct-bar-wrap {
  margin-bottom: var(--space-2);
}
.pct-label {
  display: flex;
  justify-content: space-between;
  font-size: var(--fs-xs);
  color: var(--text-muted);
  margin-bottom: 4px;
}
.pct-label b {
  color: var(--text-secondary);
}
.pct-track {
  height: 6px;
  background: var(--surface-inset);
  border-radius: var(--radius-pill);
  overflow: hidden;
}
.pct-fill {
  height: 100%;
  border-radius: var(--radius-pill);
}
.pct-fill.zone-very-cheap {
  background: var(--ok);
}
.pct-fill.zone-cheap {
  background: var(--accent);
}
.pct-fill.zone-neutral {
  background: var(--warn);
}
.pct-fill.zone-expensive {
  background: var(--danger);
}
.hint-row {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.hint-row b {
  color: var(--text-secondary);
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-bottom: var(--space-3);
}
.card-head h2 {
  font-size: var(--fs-md);
  color: var(--text-primary);
}
.card-sub {
  margin-top: var(--space-1);
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.latest-tags {
  display: flex;
  gap: var(--space-3);
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.latest-tags b {
  color: var(--text-primary);
  margin-left: 4px;
}
.table-wrap {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-xs);
}
th {
  background: var(--surface-inset);
  color: var(--text-muted);
  font-weight: 500;
  text-align: right;
  padding: 9px var(--space-2);
  white-space: nowrap;
}
td {
  padding: var(--space-2);
  border-bottom: 1px solid var(--border-subtle);
  text-align: right;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
th:nth-child(-n + 2),
td:nth-child(-n + 2) {
  text-align: left;
}
tbody tr.current {
  background: var(--accent-soft);
}
.caveat {
  margin-top: var(--space-2);
  font-size: var(--fs-xs);
  color: var(--text-muted);
  line-height: 1.6;
}
@media (max-width: 1100px) {
  .kpi-strip,
  .index-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 640px) {
  .kpi-strip,
  .index-grid {
    grid-template-columns: 1fr;
  }
}
</style>
