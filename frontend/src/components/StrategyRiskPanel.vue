<script setup>
// L2 中观风控面板：市场宽度（新高新低曲线）+ 行业成交额拥挤度榜 + 宽基 ETF 份额异动联动。
import { computed, onActivated, onMounted, onUnmounted, ref } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import {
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
import {
  ACCENT,
  AXIS_LINE_COLOR,
  INFO,
  SPLIT_LINE_COLOR,
  TEXT,
  axisLabel,
  tooltip,
} from '../charts/theme.js'
import { clampPct, fmtPct, fmtSignedPct, returnToneClass } from '../utils/strategyMacro.js'
import {
  breadthZoneClass,
  crowdLevelClass,
  etfSignalMeta,
  fmtYi,
  fmtYiFromYuan,
} from '../utils/strategyRisk.js'

use([
  LineChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  MarkLineComponent,
  CanvasRenderer,
])

const loading = ref(false)
const error = ref('')
const data = ref(null)
let abortedOnDeactivate = false

const guard = createRequestGuard()

async function load({ force = false } = {}) {
  const req = guard.next()
  loading.value = true
  error.value = ''
  abortedOnDeactivate = false
  try {
    const params = force ? { force: 1 } : {}
    const res = await strategyApi.getRisk(params, { signal: req.signal })
    if (req.isLatest()) data.value = res.data
  } catch (e) {
    if (req.isLatest() && !isCanceled(e)) {
      error.value = errorMessage(e, '加载中观风控数据失败')
    }
  } finally {
    if (req.isLatest()) loading.value = false
  }
}

const breadth = computed(() => data.value?.breadth || null)
const crowding = computed(() => data.value?.crowding || null)
const etfSignals = computed(() => data.value?.etf_signals || null)
const etfMeta = computed(() => etfSignalMeta(etfSignals.value))

const breadthChartOption = computed(() => {
  const rows = breadth.value?.series || []
  if (!rows.length) return null
  return {
    backgroundColor: 'transparent',
    tooltip: tooltip({ trigger: 'axis' }),
    legend: {
      top: 0,
      right: 8,
      textStyle: { color: TEXT.secondary, fontSize: 11 },
    },
    grid: { left: 10, right: 12, top: 32, bottom: 24, containLabel: true },
    xAxis: {
      type: 'category',
      data: rows.map((r) => r.date.slice(5)),
      axisLine: { lineStyle: { color: AXIS_LINE_COLOR } },
      axisLabel: axisLabel({ fontSize: 11 }),
      axisTick: { show: false },
    },
    yAxis: [
      {
        type: 'value',
        name: '新高占比 (%)',
        min: 0,
        max: 100,
        nameTextStyle: { color: TEXT.muted, fontSize: 11 },
        splitLine: { lineStyle: { color: SPLIT_LINE_COLOR } },
        axisLabel: axisLabel({ formatter: '{value}%' }),
      },
      {
        type: 'value',
        name: '指数',
        nameTextStyle: { color: TEXT.muted, fontSize: 11 },
        splitLine: { show: false },
        axisLabel: axisLabel(),
        scale: true,
      },
    ],
    series: [
      {
        name: '60日新高占比 (%)',
        type: 'line',
        yAxisIndex: 0,
        data: rows.map((r) => r.hl60_ratio),
        symbol: 'none',
        lineStyle: { color: ACCENT, width: 2 },
        markLine: {
          silent: true,
          symbol: 'none',
          data: [
            {
              yAxis: 85,
              lineStyle: { color: '#ff8a65', type: 'dashed', width: 1 },
              label: { formatter: '过热线 85%', color: '#ff8a65', fontSize: 10 },
            },
            {
              yAxis: 20,
              lineStyle: { color: '#5eead4', type: 'dashed', width: 1 },
              label: { formatter: '极冷线 20%', color: '#5eead4', fontSize: 10 },
            },
          ],
        },
      },
      {
        name: '20日新高占比 (%)',
        type: 'line',
        yAxisIndex: 0,
        data: rows.map((r) => r.hl20_ratio),
        symbol: 'none',
        lineStyle: { color: '#ffbd6b', width: 1.4, opacity: 0.85 },
      },
      {
        name: '参考指数',
        type: 'line',
        yAxisIndex: 1,
        data: rows.map((r) => r.close),
        symbol: 'none',
        lineStyle: { color: INFO, width: 1.2, opacity: 0.65 },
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
  <div class="risk-panel">
    <div class="toolbar">
      <p class="sub">
        风控刹车片：通过<b>市场宽度（新高新低）</b>、<b>行业成交额抱团拥挤度</b>与<b
          >宽基 ETF 份额异动</b
        >识别过热踩踏与极冷左侧区，不做短线涨跌预测。
      </p>
      <button class="btn btn-sm" :disabled="loading" @click="load({ force: true })">
        {{ loading ? '刷新中...' : '强制刷新' }}
      </button>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>
    <MarketDataStatus
      :meta="data?.meta"
      fallback="中观风控指标用于辅助控制追高风险与观察极冷区。"
    />

    <!-- 四维风控摘要条 -->
    <div v-if="data" class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-head">
          <label>市场宽度（新高占比）</label>
          <span class="pill" :class="breadthZoneClass(breadth?.latest?.zone?.code)">
            {{ breadth?.latest?.zone?.label || '暂无' }}
          </span>
        </div>
        <b>{{ fmtPct(breadth?.latest?.hl60_ratio, 1) }}</b>
        <small>
          60日新高 {{ breadth?.latest?.high60 ?? '-' }} / 新低 {{ breadth?.latest?.low60 ?? '-' }} ·
          20日 {{ fmtPct(breadth?.latest?.hl20_ratio, 1) }}
        </small>
      </div>

      <div class="kpi-card">
        <div class="kpi-head">
          <label>当日涨跌广度</label>
          <span class="pill tone-muted">{{ crowding?.summary?.industry_count ?? '-' }} 行业</span>
        </div>
        <b>{{ fmtPct(crowding?.summary?.market_up_ratio, 1) }}</b>
        <small>
          上涨 {{ crowding?.summary?.total_up ?? '-' }} 家 / 下跌
          {{ crowding?.summary?.total_down ?? '-' }} 家
        </small>
      </div>

      <div class="kpi-card">
        <div class="kpi-head">
          <label>Top 5 行业成交占比</label>
          <span
            class="pill"
            :class="crowding?.summary?.concentration_alert ? 'tone-danger' : 'tone-accent'"
          >
            {{ crowding?.summary?.concentration_label || '暂无' }}
          </span>
        </div>
        <b>{{ fmtPct(crowding?.summary?.top5_share, 1) }}</b>
        <small>
          Top10 {{ fmtPct(crowding?.summary?.top10_share, 1) }} · 高拥挤行业
          {{ crowding?.summary?.crowded_count ?? 0 }} 个
        </small>
      </div>

      <div class="kpi-card">
        <div class="kpi-head">
          <label>宽基 ETF 份额异动</label>
          <span class="pill" :class="etfMeta.tone">{{ etfMeta.label }}</span>
        </div>
        <b>
          <template v-if="etfSignals?.available">
            申 {{ etfSignals.in_count }} / 赎 {{ etfSignals.out_count }}
          </template>
          <template v-else>-</template>
        </b>
        <small>{{
          etfSignals?.available ? `对比 ${etfSignals.prev_date} → ${etfSignals.date}` : etfMeta.hint
        }}</small>
      </div>
    </div>

    <!-- 宽度状态解读提示 -->
    <div v-if="breadth?.latest?.zone?.hint" class="callout">
      <b>宽度提示：</b>{{ breadth.latest.zone.hint }}
      <template v-if="crowding?.crowded_items?.length">
        ｜ <b>高拥挤防追高：</b>
        {{
          crowding.crowded_items
            .slice(0, 4)
            .map((i) => `${i.name}(${i.turnover_share}%)`)
            .join('、')
        }}
      </template>
    </div>

    <!-- 市场宽度历史曲线 -->
    <section v-if="breadthChartOption" class="card">
      <div class="card-head">
        <div>
          <h2>全 A 股市场宽度趋势（近 {{ breadth.series.length }} 个交易日）</h2>
          <p class="card-sub">
            新高占比 = 创新高家数 / (创新高 + 创新低家数)；跌破 20% 常见恐慌出清，冲上 85%
            警惕短期过热。
          </p>
        </div>
        <div class="meta-inline">
          <span
            >60日宽度近1年分位 <b>{{ fmtPct(breadth.latest?.hl60_pct_1y, 1) }}</b></span
          >
          <span
            >120日新高占比 <b>{{ fmtPct(breadth.latest?.hl120_ratio, 1) }}</b></span
          >
        </div>
      </div>
      <v-chart :option="breadthChartOption" autoresize style="height: 290px; width: 100%" />
    </section>

    <!-- 行业成交额拥挤度表 -->
    <section v-if="crowding?.available" class="card">
      <div class="card-head">
        <div>
          <h2>行业成交额拥挤度与内部广度（前 {{ crowding.items.length }} 活跃行业）</h2>
          <p class="card-sub">
            总成交额 {{ fmtYi(crowding.summary?.total_turnover, 0) }} · HHI 集中度
            {{ crowding.summary?.hhi }}；单行业成交占比 ≥8%（或前三
            ≥6%）亮「高拥挤」红灯，提示慎防抱团瓦解。
          </p>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>行业</th>
              <th>状态</th>
              <th>成交额占比</th>
              <th>成交额</th>
              <th>涨跌幅</th>
              <th>行业内上涨占比</th>
              <th>净流入</th>
              <th>领涨股</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in crowding.items"
              :key="row.name"
              :class="{ crowded: row.crowd_level === 'crowded' }"
            >
              <td>{{ row.rank }}</td>
              <td class="name">{{ row.name }}</td>
              <td>
                <span class="pill" :class="crowdLevelClass(row.crowd_level)">{{
                  row.crowd_label
                }}</span>
              </td>
              <td>
                <div class="share-cell">
                  <div class="share-track">
                    <div
                      class="share-fill"
                      :class="crowdLevelClass(row.crowd_level)"
                      :style="{ width: clampPct(row.turnover_share * 8) + '%' }"
                    />
                  </div>
                  <span>{{ fmtPct(row.turnover_share, 2) }}</span>
                </div>
              </td>
              <td>{{ fmtYi(row.turnover, 1) }}</td>
              <td :class="returnToneClass(row.change_pct)">
                {{ fmtSignedPct(row.change_pct, 2) }}
              </td>
              <td>
                {{ fmtPct(row.up_ratio, 0) }}
                <small class="muted">({{ row.up_count ?? '-' }}/{{ row.down_count ?? '-' }})</small>
              </td>
              <td :class="returnToneClass(row.net_flow)">{{ fmtYi(row.net_flow, 1) }}</td>
              <td class="muted">{{ row.leader || '-' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 宽基 ETF 份额异动明细 -->
    <section v-if="etfSignals" class="card">
      <div class="card-head">
        <div>
          <h2>宽基 ETF 单日份额异动（复用本站官方/东财收盘快照）</h2>
          <p class="card-sub">{{ etfSignals.message }}</p>
        </div>
        <span class="pill" :class="etfMeta.tone">{{ etfMeta.label }}</span>
      </div>
      <div
        v-if="etfSignals.available && (etfSignals.in_items?.length || etfSignals.out_items?.length)"
        class="etf-cols"
      >
        <div>
          <h3>大额净申购（{{ etfSignals.in_count }} 只）</h3>
          <div v-if="etfSignals.in_items?.length" class="mini-list">
            <div v-for="it in etfSignals.in_items" :key="'in-' + it.code" class="mini-row">
              <span class="name"
                >{{ it.name }} <small>{{ it.code }}</small></span
              >
              <span class="up">
                {{ fmtSignedPct(it.share_chg_pct, 1) }}
                <template v-if="it.est_amount != null">
                  · 约 {{ fmtYiFromYuan(it.est_amount, 1) }}</template
                >
              </span>
            </div>
          </div>
          <p v-else class="muted">无触发阈值的净申购宽基</p>
        </div>
        <div>
          <h3>大额净赎回（{{ etfSignals.out_count }} 只）</h3>
          <div v-if="etfSignals.out_items?.length" class="mini-list">
            <div v-for="it in etfSignals.out_items" :key="'out-' + it.code" class="mini-row">
              <span class="name"
                >{{ it.name }} <small>{{ it.code }}</small></span
              >
              <span class="down">
                {{ fmtSignedPct(it.share_chg_pct, 1) }}
                <template v-if="it.est_amount != null">
                  · 约 {{ fmtYiFromYuan(it.est_amount, 1) }}</template
                >
              </span>
            </div>
          </div>
          <p v-else class="muted">无触发阈值的净赎回宽基</p>
        </div>
      </div>
      <div v-else class="empty-inline">
        {{
          etfSignals.available
            ? '最近两个交易日无宽基 ETF 触及大额份额异动阈值。'
            : etfSignals.message
        }}
      </div>
    </section>
  </div>
</template>

<style scoped>
.risk-panel {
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
.kpi-grid {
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
.kpi-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
}
.kpi-card label {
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
  margin-top: 3px;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.pill {
  border-radius: var(--radius-xs);
  padding: 2px 7px;
  font-size: var(--fs-xs);
  white-space: nowrap;
}
.tone-ok {
  color: var(--ok);
  background: var(--ok-bg);
}
.tone-accent {
  color: var(--accent);
  background: var(--accent-soft);
}
.tone-warn {
  color: var(--warn);
  background: var(--warn-bg);
}
.tone-danger {
  color: var(--danger);
  background: var(--danger-bg);
}
.tone-muted {
  color: var(--text-muted);
  background: var(--surface-inset);
}
.callout {
  background: var(--surface-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: var(--space-2) var(--space-3);
  font-size: var(--fs-xs);
  color: var(--text-secondary);
  line-height: 1.6;
}
.callout b {
  color: var(--text-primary);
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
  margin-top: 3px;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.meta-inline {
  display: flex;
  gap: var(--space-3);
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.meta-inline b {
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
th:nth-child(-n + 3),
td:nth-child(-n + 3) {
  text-align: left;
}
.name {
  color: var(--text-primary);
}
.name small {
  color: var(--text-muted);
  margin-left: 4px;
}
.muted {
  color: var(--text-muted);
}
tbody tr.crowded {
  background: var(--danger-bg);
}
.share-cell {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.share-track {
  width: 56px;
  height: 6px;
  border-radius: var(--radius-pill);
  background: var(--surface-inset);
  overflow: hidden;
}
.share-fill {
  height: 100%;
  border-radius: var(--radius-pill);
  background: var(--accent);
}
.share-fill.tone-danger {
  background: var(--danger);
}
.share-fill.tone-warn {
  background: var(--warn);
}
.etf-cols {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-3);
}
.etf-cols h3 {
  font-size: var(--fs-sm);
  color: var(--text-primary);
  margin-bottom: var(--space-2);
}
.mini-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}
.mini-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px var(--space-2);
  border-radius: var(--radius-xs);
  background: var(--surface-inset);
  font-size: var(--fs-xs);
}
.empty-inline {
  font-size: var(--fs-xs);
  color: var(--text-muted);
  padding: var(--space-2) 0;
}
@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
@media (max-width: 640px) {
  .kpi-grid,
  .etf-cols {
    grid-template-columns: 1fr;
  }
}
</style>
