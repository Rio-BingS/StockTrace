<script setup>
// L3 跨资产 ETF 配置面板：全天候逆波动率核心底仓 + 双动量卫星参考 + 无前视历史回测对照。
import { computed, onActivated, onMounted, onUnmounted, reactive, ref } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { LineChart } from 'echarts/charts'
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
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
  SERIES_PALETTE,
  SPLIT_LINE_COLOR,
  TEXT,
  axisLabel,
  tooltip,
} from '../charts/theme.js'
import { clampPct, fmtNum, fmtPct, fmtSignedPct, returnToneClass } from '../utils/strategyMacro.js'
import {
  LOOKBACK_OPTIONS,
  MA_OPTIONS,
  REBAL_OPTIONS,
  TOP_K_OPTIONS,
  fmtRatio,
  fmtTurnover,
  maStatusText,
} from '../utils/strategyEtf.js'

use([
  LineChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  CanvasRenderer,
])

const loading = ref(false)
const error = ref('')
const data = ref(null)
let abortedOnDeactivate = false

const form = reactive({
  pool: 'domestic',
  vol_window: 60,
  lookback: 25,
  ma_days: 120,
  top_k: 1,
  rebal: 'W',
})

const guard = createRequestGuard()

async function load({ force = false } = {}) {
  const req = guard.next()
  loading.value = true
  error.value = ''
  abortedOnDeactivate = false
  try {
    const params = { ...form }
    if (force) params.force = 1
    const res = await strategyApi.getEtfAllocation(params, { signal: req.signal })
    if (req.isLatest()) data.value = res.data
  } catch (e) {
    if (req.isLatest() && !isCanceled(e)) {
      error.value = errorMessage(e, '加载 ETF 配置与回测数据失败')
    }
  } finally {
    if (req.isLatest()) loading.value = false
  }
}

function setParam(key, value) {
  if (form[key] === value) return
  form[key] = value
  load()
}

const rec = computed(() => data.value?.recommendation || null)
const curves = computed(() => data.value?.curves || null)

const navOption = computed(() => {
  const c = curves.value
  if (!c?.dates?.length) return null
  return {
    backgroundColor: 'transparent',
    tooltip: tooltip({
      trigger: 'axis',
      valueFormatter: (v) => (v == null ? '-' : Number(v).toFixed(3)),
    }),
    legend: {
      top: 0,
      right: 8,
      textStyle: { color: TEXT.secondary, fontSize: 11 },
    },
    grid: { left: 10, right: 14, top: 34, bottom: 52, containLabel: true },
    xAxis: {
      type: 'category',
      data: c.dates,
      axisLine: { lineStyle: { color: AXIS_LINE_COLOR } },
      axisLabel: axisLabel({ fontSize: 11 }),
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      name: '净值',
      nameTextStyle: { color: TEXT.muted, fontSize: 11 },
      splitLine: { lineStyle: { color: SPLIT_LINE_COLOR } },
      axisLabel: axisLabel(),
      scale: true,
    },
    dataZoom: [
      { type: 'inside', start: 0, end: 100 },
      {
        type: 'slider',
        height: 18,
        bottom: 6,
        start: 0,
        end: 100,
        borderColor: SPLIT_LINE_COLOR,
        textStyle: { color: TEXT.muted, fontSize: 10 },
      },
    ],
    series: [
      {
        name: '全天候逆波动率（核心底仓）',
        type: 'line',
        data: c.all_weather,
        symbol: 'none',
        lineStyle: { color: '#5eead4', width: 2.2 },
      },
      {
        name: '双动量轮动（卫星参考）',
        type: 'line',
        data: c.dual_momentum,
        symbol: 'none',
        lineStyle: { color: ACCENT, width: 1.8 },
      },
      {
        name: '资产池等权（月频）',
        type: 'line',
        data: c.equal_weight,
        symbol: 'none',
        lineStyle: { color: SERIES_PALETTE[1], width: 1.5, type: 'dashed' },
      },
      {
        name: '沪深300ETF 买入持有',
        type: 'line',
        data: c.benchmark,
        symbol: 'none',
        lineStyle: { color: TEXT.muted, width: 1.3, opacity: 0.8 },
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
  <div class="etf-panel">
    <!-- 顶部控制条：资产池 + 动量参数敏感性切换 -->
    <div class="controls card">
      <div class="control-row">
        <div class="control-group">
          <label>资产池</label>
          <div class="chips">
            <button
              v-for="p in data?.supported_pools || [
                { key: 'domestic', label: '纯国内 5 资产（免 QDII 溢价）' },
                { key: 'global', label: '含海外 6 资产（+ 纳指 ETF）' },
              ]"
              :key="p.key"
              type="button"
              class="chip"
              :class="{ active: form.pool === p.key }"
              @click="setParam('pool', p.key)"
            >
              {{ p.label }}
            </button>
          </div>
        </div>
        <button class="btn btn-sm" :disabled="loading" @click="load({ force: true })">
          {{ loading ? '计算中...' : '强制刷新' }}
        </button>
      </div>

      <div class="control-row sub-controls">
        <div class="control-group">
          <label>动量窗口</label>
          <div class="chips">
            <button
              v-for="[v, label] in LOOKBACK_OPTIONS"
              :key="'lb' + v"
              type="button"
              class="chip"
              :class="{ active: form.lookback === v }"
              @click="setParam('lookback', v)"
            >
              {{ label }}
            </button>
          </div>
        </div>
        <div class="control-group">
          <label>绝对动量风控</label>
          <div class="chips">
            <button
              v-for="[v, label] in MA_OPTIONS"
              :key="'ma' + v"
              type="button"
              class="chip"
              :class="{ active: form.ma_days === v }"
              @click="setParam('ma_days', v)"
            >
              {{ label }}
            </button>
          </div>
        </div>
        <div class="control-group">
          <label>调仓频次</label>
          <div class="chips">
            <button
              v-for="[v, label] in REBAL_OPTIONS"
              :key="'rb' + v"
              type="button"
              class="chip"
              :class="{ active: form.rebal === v }"
              @click="setParam('rebal', v)"
            >
              {{ label }}
            </button>
          </div>
        </div>
        <div class="control-group">
          <label>卫星持仓</label>
          <div class="chips">
            <button
              v-for="[v, label] in TOP_K_OPTIONS"
              :key="'tk' + v"
              type="button"
              class="chip"
              :class="{ active: form.top_k === v }"
              @click="setParam('top_k', v)"
            >
              {{ label }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>
    <MarketDataStatus :meta="data?.meta" fallback="基于腾讯前复权日线测算，不含未来函数。" />
    <p v-if="data?.message" class="warn-note">{{ data.message }}</p>

    <!-- 双轨配置摘要：核心底仓 + 卫星参考 -->
    <div v-if="rec" class="dual-grid">
      <section class="card plan-card">
        <div class="plan-head">
          <div>
            <h2>核心底仓 · 全天候逆波动率</h2>
            <p class="plan-sub">{{ rec.core_summary }}（实证低波动、低换手主力）</p>
          </div>
          <span class="badge ok">稳健主力</span>
        </div>
        <div class="weight-list">
          <div v-for="w in rec.core_weights" :key="w.code" class="weight-item">
            <div class="weight-meta">
              <span class="w-name">
                {{ w.name }} <small>{{ w.code }} · {{ w.role }}</small>
              </span>
              <b>{{ fmtPct(w.weight, 1) }}</b>
            </div>
            <div class="bar-track">
              <div class="bar-fill core" :style="{ width: clampPct(w.weight) + '%' }" />
            </div>
          </div>
        </div>
      </section>

      <section class="card plan-card">
        <div class="plan-head">
          <div>
            <h2>卫星参考 · 双动量轮动</h2>
            <p class="plan-sub">
              加权对数斜率 × R² 选优，未过绝对动量（&gt;0 且站上均线）时自动切回防守国债
            </p>
          </div>
          <span class="badge" :class="rec.satellite_defensive ? 'warn' : 'accent'">
            {{ rec.satellite_defensive ? '防守切债' : '进攻持仓' }}
          </span>
        </div>
        <div class="sat-picks">
          <div v-for="p in rec.satellite_picks" :key="p.code" class="sat-chip">
            <div class="sat-title">
              <b>{{ p.name }}</b>
              <small>{{ p.code }}</small>
            </div>
            <div class="sat-nums">
              <span
                >目标权重 <b>{{ fmtPct(p.weight, 0) }}</b></span
              >
              <span v-if="p.dm_score != null"
                >动量分 <b>{{ fmtSignedPct(p.dm_score, 1) }}</b></span
              >
              <span v-else>防守资产</span>
            </div>
          </div>
        </div>
        <p class="sat-caveat">
          提示：可切换上方「动量窗口 / 均线 /
          频次」观察参数敏感性；双动量波动与换手明显高于全天候，建议仅作为小仓位卫星参考。
        </p>
      </section>
    </div>

    <!-- 资产池明细表 -->
    <section v-if="data?.assets?.length" class="card">
      <div class="card-head">
        <h2>资产池实时状态与评分明细（截至 {{ data.as_of }}）</h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ETF</th>
              <th>角色</th>
              <th>前复权价</th>
              <th>近20日涨跌</th>
              <th>60日年化波动</th>
              <th>均线状态</th>
              <th>全天候权重</th>
              <th>动量得分</th>
              <th>趋势纯净度 R²</th>
              <th>卫星状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in data.assets" :key="row.symbol" :class="{ selected: row.dm_selected }">
              <td class="name">
                {{ row.name }} <small>{{ row.code }}</small>
              </td>
              <td>{{ row.role }}</td>
              <td>{{ fmtNum(row.close, 3) }}</td>
              <td :class="returnToneClass(row.ret_20d)">{{ fmtSignedPct(row.ret_20d, 2) }}</td>
              <td>{{ fmtPct(row.ann_vol, 2) }}</td>
              <td>
                <span
                  class="tag"
                  :class="row.above_ma === true ? 'ok' : row.above_ma === false ? 'danger' : ''"
                >
                  {{ maStatusText(row.above_ma, form.ma_days) }}
                </span>
              </td>
              <td>
                <b>{{ fmtPct(row.aw_weight, 1) }}</b>
              </td>
              <td :class="returnToneClass(row.dm_score)">
                {{ row.is_safe ? '防守基准' : fmtSignedPct(row.dm_score, 1) }}
              </td>
              <td>{{ row.is_safe ? '-' : fmtRatio(row.dm_r2, 2) }}</td>
              <td>
                <span v-if="row.dm_selected" class="tag accent">
                  入选 {{ fmtPct(row.dm_weight, 0) }}
                </span>
                <span v-else class="muted-text">
                  {{ row.dm_rank ? `第 ${row.dm_rank} 名` : '备选防守' }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 四策略历史净值曲线 -->
    <section v-if="navOption" class="card">
      <div class="card-head">
        <div>
          <h2>历史回测净值对比（{{ curves.start_date }} ~ {{ curves.end_date }}）</h2>
          <p class="card-sub">
            严格无前视：T 日收盘计算信号、T+1 日开盘成交，计单边万五佣金滑点；周频抽样绘制。
          </p>
        </div>
      </div>
      <v-chart :option="navOption" autoresize style="height: 320px; width: 100%" />
    </section>

    <!-- 四策略核心绩效对照表 -->
    <section v-if="data?.comparison?.length" class="card">
      <div class="card-head">
        <h2>策略绩效与风控对照</h2>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>策略</th>
              <th>定位</th>
              <th>累计收益</th>
              <th>年化收益</th>
              <th>年化波动</th>
              <th>最大回撤</th>
              <th>夏普比率</th>
              <th>卡玛比率</th>
              <th>年均换手</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in data.comparison"
              :key="row.key"
              :class="{ highlight: row.key === 'all_weather' }"
            >
              <td class="name">{{ row.label }}</td>
              <td>
                <span class="tag">{{ row.tag }}</span>
              </td>
              <td :class="returnToneClass(row.total_return)">
                {{ fmtSignedPct(row.total_return, 1) }}
              </td>
              <td :class="returnToneClass(row.cagr)">{{ fmtSignedPct(row.cagr, 2) }}</td>
              <td>{{ fmtPct(row.volatility, 2) }}</td>
              <td class="down">{{ fmtSignedPct(row.max_drawdown, 2) }}</td>
              <td>
                <b>{{ fmtRatio(row.sharpe, 2) }}</b>
              </td>
              <td>{{ fmtRatio(row.calmar, 2) }}</td>
              <td>{{ fmtTurnover(row.annual_turnover) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <div v-if="!loading && !error && !data?.available" class="empty-state">
      {{ data?.message || '暂无 ETF 配置数据，请稍后重试。' }}
    </div>
  </div>
</template>

<style scoped>
.etf-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.controls {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.control-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--space-3);
}
.sub-controls {
  justify-content: flex-start;
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.control-group {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.control-group label {
  font-size: var(--fs-xs);
  color: var(--text-muted);
  white-space: nowrap;
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}
.error-box {
  background: var(--danger-bg);
  color: var(--danger);
  border: 1px solid var(--danger-border);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
}
.warn-note {
  color: var(--warn);
  font-size: var(--fs-xs);
}
.dual-grid {
  display: grid;
  grid-template-columns: 1.25fr 1fr;
  gap: var(--space-3);
}
.plan-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.plan-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-2);
}
.plan-head h2 {
  font-size: var(--fs-md);
  color: var(--text-primary);
}
.plan-sub {
  margin-top: 3px;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.badge,
.tag {
  border-radius: var(--radius-xs);
  padding: 2px 7px;
  font-size: var(--fs-xs);
  white-space: nowrap;
  background: var(--surface-inset);
  color: var(--text-secondary);
}
.badge.ok,
.tag.ok {
  color: var(--ok);
  background: var(--ok-bg);
}
.badge.accent,
.tag.accent {
  color: var(--accent);
  background: var(--accent-soft);
}
.badge.warn {
  color: var(--warn);
  background: var(--warn-bg);
}
.tag.danger {
  color: var(--danger);
  background: var(--danger-bg);
}
.weight-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.weight-meta {
  display: flex;
  justify-content: space-between;
  font-size: var(--fs-xs);
  margin-bottom: 4px;
}
.w-name {
  color: var(--text-primary);
}
.w-name small {
  color: var(--text-muted);
  margin-left: 4px;
}
.weight-meta b {
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.bar-track {
  height: 6px;
  background: var(--surface-inset);
  border-radius: var(--radius-pill);
  overflow: hidden;
}
.bar-fill.core {
  height: 100%;
  background: var(--ok);
  border-radius: var(--radius-pill);
}
.sat-picks {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.sat-chip {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: var(--space-3);
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.sat-title b {
  color: var(--text-primary);
  font-size: var(--fs-base);
}
.sat-title small {
  color: var(--text-muted);
  margin-left: 6px;
  font-size: var(--fs-xs);
}
.sat-nums {
  display: flex;
  gap: var(--space-3);
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.sat-nums b {
  color: var(--text-primary);
  margin-left: 3px;
}
.sat-caveat {
  font-size: var(--fs-xs);
  color: var(--text-muted);
  line-height: 1.6;
  margin-top: auto;
}
.card-head {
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
.name {
  color: var(--text-primary);
}
.name small {
  color: var(--text-muted);
  margin-left: 4px;
}
tbody tr.selected {
  background: var(--accent-soft);
}
tbody tr.highlight {
  background: var(--ok-bg);
}
.muted-text {
  color: var(--text-muted);
}
@media (max-width: 960px) {
  .dual-grid {
    grid-template-columns: 1fr;
  }
}
</style>
