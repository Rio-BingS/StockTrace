<script setup>
import { ref, computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { BarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import MarketSubNav from '../components/MarketSubNav.vue'
import MarketDataStatus from '../components/MarketDataStatus.vue'
import EtfDetailPanel from '../components/EtfDetailPanel.vue'
import PeriodPicker from '../components/PeriodPicker.vue'
import { marketApi } from '../api/stocks.js'
import { formatPct, formatNum, formatRate, pctClass } from '../utils/format.js'
import { formatAmount, formatShare } from '../utils/marketFormat.js'
import { errorMessage } from '../utils/errorMessage.js'
import { useAsync } from '../composables/useAsync.js'
import { FLOW_PERIODS_WITH_CUSTOM as FLOW_PERIODS } from '../constants/periods.js'
import { AXIS_LABEL_COLOR, TEXT, tooltip } from '../charts/theme.js'
import { escapeHtml } from '../utils/escapeHtml.js'
import { onActivateKey } from '../utils/a11y.js'
import { trendColor } from '../constants/colors.js'
import { parseNationalEtfQuery } from '../utils/routeQuery.js'
import { useRouteQuery } from '../composables/useRouteQuery.js'

// 显式组件名：App.vue 的 KeepAlive include 按它匹配，不依赖文件名推断（FEF-15）
defineOptions({ name: 'MarketNationalEtf' })

use([BarChart, GridComponent, TooltipComponent, CanvasRenderer])

const route = useRoute(),
  router = useRouter()
const loading = ref(false),
  error = ref(''),
  data = ref(null)
const selectedCode = ref(parseNationalEtfQuery(route.query).selectedCode)
// 前进/后退切换选中的 ETF（FEF-15）
useRouteQuery('MarketNationalEtf', { selectedCode }, parseNationalEtfQuery, () => {})
const items = computed(() => data.value?.items || [])
const summary = computed(() => data.value?.summary || {})
const signals = computed(() => data.value?.signals || null)

const verdictText = computed(() => {
  const s = signals.value
  if (!s?.available) return ''
  if (s.signal === 'sync_in') return '同步净申购信号'
  if (s.signal === 'sync_out') return '同步净赎回信号'
  if (s.signal === 'mixed') return '申赎两向均显著'
  return '无显著异动'
})

async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = (await marketApi.getNationalEtf()).data
  } catch (e) {
    error.value = errorMessage(e, '加载观察名单失败')
  } finally {
    loading.value = false
  }
}
function select(row) {
  selectedCode.value = row.code
  router.replace({ query: { code: row.code } })
}

// ── 区间资金流向（历史每日主力净流入聚合） ──────────────
const flowPeriod = ref('3m')
const flowCustomStart = ref('')
const flowCustomEnd = ref('')
const flowItems = computed(() => flowData.value?.items || [])
const flowSummary = computed(() => flowData.value?.summary || {})

// 区间请求较慢（冷启动可达数十秒），切换区间时取消旧请求、丢弃旧响应；样板由 useAsync 统一（ARC-06）
const {
  data: flowData,
  loading: flowLoading,
  error: flowError,
  run: loadFlow,
} = useAsync(
  async ({ signal }) => {
    const params =
      flowPeriod.value === 'custom'
        ? { start: flowCustomStart.value, end: flowCustomEnd.value }
        : { period: flowPeriod.value }
    return (await marketApi.getNationalEtfFlow(params, { signal })).data
  },
  { errorText: '加载区间资金流向失败' },
)
function setFlowPeriod(p) {
  if (flowPeriod.value === p && flowData.value && !flowError.value && !flowLoading.value) return
  flowPeriod.value = p
  if (p !== 'custom') loadFlow()
}
function applyCustomFlow() {
  if (!flowCustomStart.value && !flowCustomEnd.value) return
  loadFlow()
}

const flowBarOption = computed(() => {
  const rows = flowItems.value
    .filter((r) => r.available && r.total_main_net != null)
    .slice()
    .sort((a, b) => a.total_main_net - b.total_main_net)
  if (!rows.length) return {}
  return {
    backgroundColor: 'transparent',
    tooltip: {
      ...tooltip({ trigger: 'item' }),
      formatter: (p) => {
        const row = rows[p.dataIndex]
        // ETF 名称来自第三方数据源，拼 HTML 前转义（SEC-09）
        return (
          `${escapeHtml(row.name)}（${escapeHtml(row.code)}）<br/>区间主力净流入 ${formatAmount(row.total_main_net, { signed: true })}` +
          `<br/>净流入 ${row.up_days} 天 / 净流出 ${row.down_days} 天` +
          `<br/>最新收盘 ${formatNum(row.last_close)}（区间 ${formatPct(row.window_change_pct)}）`
        )
      },
    },
    grid: { left: 8, right: 78, top: 6, bottom: 6, containLabel: true },
    xAxis: { type: 'value', axisLabel: { show: false }, splitLine: { show: false } },
    yAxis: {
      type: 'category',
      data: rows.map((r) => r.name),
      axisLabel: { color: AXIS_LABEL_COLOR, fontSize: 11 },
      axisLine: { show: false },
      axisTick: { show: false },
    },
    series: [
      {
        type: 'bar',
        barWidth: 10,
        data: rows.map((r) => ({
          value: Math.round(r.total_main_net),
          itemStyle: { color: trendColor(r.total_main_net), borderRadius: 3 },
        })),
        label: {
          show: true,
          position: 'right',
          fontSize: 10,
          color: TEXT.muted,
          formatter: (p) => formatAmount(p.value, { signed: true }),
        },
      },
    ],
  }
})

onMounted(() => {
  load()
  loadFlow()
})
</script>

<template>
  <div class="page">
    <MarketSubNav />
    <div class="page-header">
      <div>
        <div class="title-line">
          <h1 class="page-title">国家队相关 ETF 观察</h1>
          <span>观察名单 · 非官方持仓</span>
          <span v-if="data?.meta?.source_data_date" class="date-chip"
            >数据截至 {{ data.meta.source_data_date }}</span
          >
        </div>
        <p class="page-sub">宽基与政策相关 ETF 的行情、份额与资金快照</p>
      </div>
      <button class="btn btn-primary" @click="load" :disabled="loading">
        {{ loading ? '加载中...' : '刷新' }}
      </button>
    </div>
    <div v-if="error" class="error-box">{{ error }}</div>
    <div class="warning">
      <b>数据边界</b> {{ data?.disclaimer || '该页面是研究观察名单，不代表任何机构的官方持仓。' }}
    </div>
    <div v-if="data?.watchlist_definition" class="definition">
      <span><b>名单维护：</b>{{ data.watchlist_definition.maintained_by }}</span>
      <span><b>筛选依据：</b>{{ data.watchlist_definition.basis }}</span>
      <span
        ><b>官方持仓：</b>{{ data.watchlist_definition.is_official_holding ? '是' : '否' }}</span
      >
    </div>
    <div class="summary-grid">
      <div>
        <label>有行情标的</label><b>{{ summary.count ?? '-' }} 只</b>
      </div>
      <div>
        <label>合计主力净流入</label
        ><b :class="pctClass(summary.total_main_net)">{{
          formatAmount(summary.total_main_net, { signed: true })
        }}</b>
      </div>
      <div>
        <label>合计最新份额</label><b>{{ formatShare(summary.total_share) }}</b>
      </div>
      <div>
        <label>合计市场规模</label><b>{{ formatAmount(summary.total_market_cap) }}</b>
      </div>
    </div>
    <section v-if="signals" class="signal-card">
      <div class="signal-head">
        <h2>份额异动信号（宽基）</h2>
        <small v-if="signals.available"
          >{{ signals.prev_date }} → {{ signals.date }} 收盘对比</small
        >
      </div>
      <template v-if="signals.available">
        <div class="signal-verdict">
          <b :class="signals.signal">{{ verdictText }}</b>
          <span>
            净申购 {{ signals.in_count ?? 0 }} 只<template v-if="signals.in_total_chg != null"
              >（合计 {{ formatShare(signals.in_total_chg, { signed: true }) }}）</template
            >
            · 净赎回 {{ signals.out_count ?? 0 }} 只<template v-if="signals.out_total_chg != null"
              >（合计 {{ formatShare(signals.out_total_chg, { signed: true }) }}）</template
            >
          </span>
        </div>
        <div v-if="signals.in_items?.length || signals.out_items?.length" class="signal-lists">
          <div v-if="signals.in_items?.length" class="signal-col">
            <label>份额显著增加</label>
            <div v-for="row in signals.in_items" :key="row.code" class="signal-row">
              <span class="code">{{ row.code }}</span
              ><span class="name">{{ row.name }}</span>
              <b :class="pctClass(row.share_chg)">{{
                formatShare(row.share_chg, { signed: true })
              }}</b>
              <b :class="pctClass(row.share_chg_pct)">{{ formatPct(row.share_chg_pct) }}</b>
              <b :class="pctClass(row.est_amount)">{{
                formatAmount(row.est_amount, { signed: true })
              }}</b>
            </div>
          </div>
          <div v-if="signals.out_items?.length" class="signal-col">
            <label>份额显著减少</label>
            <div v-for="row in signals.out_items" :key="row.code" class="signal-row">
              <span class="code">{{ row.code }}</span
              ><span class="name">{{ row.name }}</span>
              <b :class="pctClass(row.share_chg)">{{
                formatShare(row.share_chg, { signed: true })
              }}</b>
              <b :class="pctClass(row.share_chg_pct)">{{ formatPct(row.share_chg_pct) }}</b>
              <b :class="pctClass(row.est_amount)">{{
                formatAmount(row.est_amount, { signed: true })
              }}</b>
            </div>
          </div>
        </div>
        <p v-else class="signal-note">今日无达到阈值的宽基份额异动。</p>
        <p class="signal-note">{{ signals.message }}</p>
      </template>
      <p v-else class="signal-note">{{ signals.message }}</p>
    </section>
    <div class="workbench">
      <section class="table-card">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>代码</th>
                <th>ETF 名称</th>
                <th>最新价</th>
                <th>涨跌幅</th>
                <th>主力净流入</th>
                <th>最新份额</th>
                <th>总市值</th>
                <th>换手</th>
                <th>折溢价</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(row, i) in items"
                :key="row.code"
                :class="{ selected: selectedCode === row.code, muted: !row.listed }"
                :tabindex="row.listed ? 0 : -1"
                @click="row.listed && select(row)"
                @keydown="row.listed && onActivateKey($event, () => select(row))"
              >
                <td>{{ i + 1 }}</td>
                <td class="code">{{ row.code }}</td>
                <td class="name">{{ row.name }} <small v-if="!row.listed">暂无行情</small></td>
                <td>{{ formatNum(row.price) }}</td>
                <td :class="pctClass(row.change_pct)">{{ formatPct(row.change_pct) }}</td>
                <td :class="pctClass(row.main_net)">
                  {{ formatAmount(row.main_net, { signed: true }) }}
                </td>
                <td>{{ formatShare(row.share) }}</td>
                <td>{{ formatAmount(row.market_cap) }}</td>
                <td>{{ formatRate(row.turnover_rate) }}</td>
                <td :class="pctClass(row.discount_rate)">{{ formatPct(row.discount_rate) }}</td>
              </tr>
            </tbody>
          </table>
          <div v-if="!items.length && !loading && !error" class="empty-state">暂无观察数据</div>
        </div>
      </section>
      <EtfDetailPanel :code="selectedCode" />
    </div>

    <section class="flow-panel">
      <div class="flow-head">
        <div>
          <h2>区间资金流向（主力净流入合计）</h2>
          <small>上游仅提供最近约 120 个交易日历史；为当日资金快照口径，不代表真实持仓变化</small>
        </div>
        <div class="flow-tabs-wrap">
          <PeriodPicker
            :model-value="flowPeriod"
            :options="FLOW_PERIODS"
            :loading="flowLoading"
            @update:model-value="setFlowPeriod"
          />
          <div v-if="flowPeriod === 'custom'" class="custom-range">
            <input v-model="flowCustomStart" type="date" aria-label="开始日期" />
            <span>至</span>
            <input v-model="flowCustomEnd" type="date" aria-label="结束日期" />
            <button
              type="button"
              class="btn btn-sm btn-primary"
              :disabled="flowLoading"
              @click="applyCustomFlow"
            >
              查询
            </button>
          </div>
        </div>
      </div>
      <div v-if="flowError" class="error-box">{{ flowError }}</div>
      <div v-if="flowData?.note" class="flow-note">{{ flowData.note }}</div>
      <div v-if="flowData?.summary" class="flow-summary">
        <div>
          <label>区间合计净流入</label
          ><b :class="pctClass(flowSummary.total_main_net)">{{
            formatAmount(flowSummary.total_main_net, { signed: true })
          }}</b>
        </div>
        <div>
          <label>净流入 / 流出家数</label
          ><b>{{ flowSummary.inflow_count ?? '-' }} / {{ flowSummary.outflow_count ?? '-' }}</b>
        </div>
        <div>
          <label>覆盖区间</label
          ><b>{{ flowData.coverage_start || '-' }} ~ {{ flowData.end || '-' }}</b>
        </div>
        <div>
          <label>数据截至交易日</label><b>{{ flowData.meta?.data_as_of || flowData.end || '-' }}</b>
        </div>
      </div>
      <div v-if="flowData?.failed_codes?.length" class="flow-note">
        拉取失败：{{ flowData.failed_codes.join('、') }}，合计值不含这些标的，可稍后点时间段重新加载
      </div>
      <div v-if="flowLoading" class="flow-loading">
        正在逐只拉取 18 只 ETF 的历史资金流，首次约 30–90 秒...
      </div>
      <v-chart
        v-else-if="flowBarOption.series"
        :option="flowBarOption"
        autoresize
        style="height: 540px; width: 100%"
      />
      <div v-else-if="!flowError" class="flow-loading">暂无区间资金流数据</div>
    </section>

    <MarketDataStatus :meta="data?.meta" :fallback="data?.disclaimer" />
  </div>
</template>

<style scoped>
.page {
  color: var(--text-primary);
}

/* 标题 + 右侧操作：沿用全局 .page-header / .page-title / .page-sub */
.page-header {
  align-items: flex-start;
}

.title-line {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}

.title-line span {
  color: var(--warn);
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  border-radius: var(--radius-sm);
  padding: 3px 7px;
  font-size: var(--fs-xs);
}

.title-line span.date-chip {
  color: var(--accent);
  background: var(--surface-inset);
  border-color: var(--border-strong);
}

.error-box {
  background: var(--danger-bg);
  color: var(--danger);
  padding: 10px;
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-3);
}

.warning {
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  color: var(--text-secondary);
  padding: 10px 12px;
  border-radius: var(--radius-md);
  font-size: var(--fs-xs);
  margin-bottom: var(--space-3);
  line-height: 1.5;
}

.warning b {
  color: var(--warn);
  margin-right: 6px;
}

.definition {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) 18px;
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 9px 11px;
  margin-bottom: var(--space-3);
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.definition b {
  color: var(--text-secondary);
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 9px;
  margin-bottom: var(--space-3);
}

.summary-grid > div {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: 11px;
}

.summary-grid label {
  display: block;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.summary-grid b {
  display: block;
  margin-top: 5px;
  font-size: var(--fs-md);
}

.signal-card {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: 12px 14px;
  margin-bottom: var(--space-3);
}

.signal-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 10px;
  margin-bottom: 9px;
}

.signal-head h2 {
  margin: 0;
  font-size: var(--fs-md);
  color: var(--text-primary);
}

.signal-head small {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.signal-verdict {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 14px;
  align-items: baseline;
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 10px 12px;
  margin-bottom: 9px;
}

.signal-verdict b {
  font-size: var(--fs-md);
  color: var(--text-secondary);
}

.signal-verdict b.sync_in {
  color: var(--up);
}

.signal-verdict b.sync_out {
  color: var(--down);
}

.signal-verdict b.mixed {
  color: var(--warn);
}

.signal-verdict span {
  color: var(--text-secondary);
  font-size: var(--fs-xs);
}

.signal-lists {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  margin-bottom: 9px;
}

.signal-col {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 9px 11px;
}

.signal-col label {
  display: block;
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-bottom: 6px;
}

.signal-row {
  display: grid;
  grid-template-columns: 64px minmax(0, 1fr) 92px 68px 84px;
  gap: 6px;
  align-items: baseline;
  padding: 4px 0;
  border-top: 1px solid var(--border-subtle);
  font-size: var(--fs-xs);
}

.signal-col .signal-row:first-of-type {
  border-top: 0;
}

.signal-row .code {
  color: var(--accent);
}

.signal-row .name {
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.signal-row b {
  text-align: right;
}

.signal-note {
  margin: 0;
  color: var(--text-muted);
  font-size: var(--fs-xs);
  line-height: 1.5;
}

.workbench {
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(320px, 0.9fr);
  gap: var(--space-3);
  margin-bottom: var(--space-3);
  align-items: start;
}

.table-card {
  min-width: 0;
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

.table-wrap {
  overflow: auto;
  max-height: 720px;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-xs);
}

th {
  position: sticky;
  top: 0;
  background: var(--surface-inset);
  color: var(--text-muted);
  font-weight: 500;
  text-align: right;
  padding: 9px 8px;
  white-space: nowrap;
}

td {
  padding: 8px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  text-align: right;
  white-space: nowrap;
}

th:nth-child(-n + 3),
td:nth-child(-n + 3) {
  text-align: left;
}

tbody tr {
  cursor: pointer;
}

tbody tr:hover {
  background: var(--surface-2);
}

tbody tr.selected {
  background: var(--surface-3);
}

tr.muted {
  opacity: 0.5;
  cursor: not-allowed;
}

.code {
  color: var(--accent);
}

.name {
  color: var(--text-primary);
}

.name small {
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-left: 4px;
}

.flow-panel {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: 12px 14px;
  margin-bottom: var(--space-3);
}

.flow-head {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 10px;
}

.flow-head h2 {
  margin: 0;
  font-size: var(--fs-md);
  color: var(--text-primary);
}

.flow-head small {
  display: block;
  margin-top: 4px;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.flow-tabs-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: flex-end;
}

.custom-range {
  display: flex;
  gap: 6px;
  align-items: center;
  font-size: var(--fs-xs);
  color: var(--text-secondary);
}

.custom-range input {
  background: var(--surface-input);
  border: 1px solid var(--border-strong);
  color: var(--text-primary);
  border-radius: var(--radius-sm);
  padding: 4px 7px;
  color-scheme: dark;
}

.flow-summary {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 9px;
  margin-bottom: 10px;
}

.flow-summary > div {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: 10px;
}

.flow-summary label {
  display: block;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.flow-summary b {
  display: block;
  margin-top: 4px;
  font-size: var(--fs-md);
}

.flow-note {
  border: 1px solid var(--warn-border);
  background: var(--warn-bg);
  color: var(--warn);
  border-radius: var(--radius-sm);
  padding: 8px 10px;
  margin-bottom: 10px;
  font-size: var(--fs-xs);
}

.flow-loading {
  text-align: center;
  padding: 60px 20px;
  color: var(--text-muted);
  font-size: var(--fs-sm);
}

@media (max-width: 1000px) {
  .workbench {
    grid-template-columns: 1fr;
  }
  .summary-grid,
  .flow-summary {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
