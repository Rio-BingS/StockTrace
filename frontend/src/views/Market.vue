<script setup>
import { ref, computed, onMounted } from 'vue'
import { RouterLink } from 'vue-router'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { BarChart, PieChart } from 'echarts/charts'
import { TooltipComponent, GridComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { marketApi } from '../api/stocks.js'
import PeriodPicker from '../components/PeriodPicker.vue'
import { formatPct, formatNum, formatSigned, pctClass } from '../utils/format.js'
import { formatTurnover, formatAmount } from '../utils/marketFormat.js'
import { errorMessage } from '../utils/errorMessage.js'
import { useAsync } from '../composables/useAsync.js'
import { FLOW_PERIODS } from '../constants/periods.js'
import { usePolling } from '../composables/usePolling.js'
import { buildActivityOption, buildFundFlowOption } from '../charts/marketOptions.js'

// 显式组件名：App.vue 的 KeepAlive include 按它匹配，不依赖文件名推断（FEF-15）
defineOptions({ name: 'Market' })

use([BarChart, PieChart, TooltipComponent, GridComponent, LegendComponent, CanvasRenderer])

const loading = ref(false)
const error = ref('')
const overview = ref(null)

const defaultModules = [
  { key: 'trend', title: '全市场走势', desc: '主要指数归一化对比', path: '/market/trend' },
  { key: 'sectors', title: '板块资金轮动', desc: '行业与概念资金排行', path: '/market/sectors' },
  {
    key: 'institutions',
    title: '机构持仓',
    desc: '国内外机构持股变化与北向',
    path: '/market/institutions',
  },
  {
    key: 'national-etf',
    title: '国家队相关 ETF 观察',
    desc: '非官方持仓的宽基与政策相关 ETF 观察名单',
    path: '/market/national-etf',
  },
  { key: 'etf-radar', title: 'ETF 份额雷达', desc: '份额与主力资金榜', path: '/market/etf-radar' },
]

const indices = computed(() => overview.value?.indices || [])
const valuations = computed(() => overview.value?.valuations || { available: false, items: [] })
const zt = computed(() => overview.value?.zt_sentiment || { available: false })
const margin = computed(() => overview.value?.margin_balance || { available: false })
const fund = computed(() => overview.value?.fund || {})
const activity = computed(() => fund.value.activity || {})
const hsgt = computed(() => fund.value.hsgt || [])
const mainHist = computed(
  () => flowData.value || fund.value.main_hist || { available: false, items: [], message: '' },
)

// ── 大盘资金流区间（/market/market-flow/，未加载时回退 overview 内嵌 30 日视图） ──
const flowPeriod = ref('1m')
// loading/error/竞态取消由 useAsync 统一处理（ARC-06）；快速切换区间时旧响应自动丢弃
const {
  data: flowData,
  loading: flowLoading,
  error: flowError,
  run: loadFlow,
} = useAsync(
  async ({ signal }) =>
    (await marketApi.getMarketFlow({ period: flowPeriod.value }, { signal })).data,
  { errorText: '加载大盘资金流区间失败', onError: (e) => console.error(e) },
)
const flowSummary = computed(() => flowData.value?.summary || {})
const flowNote = computed(() => flowData.value?.note || '')

function setFlowPeriod(p) {
  if (flowPeriod.value === p && flowData.value && !flowError.value && !flowLoading.value) return
  flowPeriod.value = p
  loadFlow()
}
const concept = computed(
  () => fund.value.concept || { available: false, inflow_top: [], outflow_top: [] },
)
const modules = computed(() => overview.value?.modules || defaultModules)
const northNet = computed(() => fund.value.northbound_net_buy)

// 图表配置拼装见 charts/marketOptions（ARC-09）
const fundChartOption = computed(() => buildFundFlowOption(mainHist.value))
const activityChartOption = computed(() => buildActivityOption(activity.value))

async function loadMarket() {
  loading.value = true
  error.value = ''
  try {
    const res = await marketApi.getOverview()
    overview.value = res.data
  } catch (e) {
    console.error(e)
    error.value = errorMessage(e, '加载大盘数据失败')
  } finally {
    loading.value = false
  }
}

// 交易时段 90s 轮询；非交易时段 10 分钟；KeepAlive 切走即停，返回超过 5 分钟静默刷新（FEF-04）
const { refresh: refreshMarket } = usePolling(loadMarket, { interval: 90000 })

onMounted(() => {
  loadFlow()
})
</script>

<template>
  <div class="market-page">
    <div class="page-header">
      <div>
        <h1 class="page-title">市场数据</h1>
        <p class="sub page-sub" v-if="overview?.updated_at">更新时间 {{ overview.updated_at }}</p>
      </div>
      <button class="btn btn-primary" @click="refreshMarket" :disabled="loading">
        {{ loading ? '刷新中...' : '刷新' }}
      </button>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>

    <!-- 二级模块入口 -->
    <section class="section card modules-section">
      <h2>专题模块</h2>
      <div class="module-grid">
        <RouterLink v-for="m in modules" :key="m.key" :to="m.path" class="module-card">
          <div class="mod-title">{{ m.title }}</div>
          <div class="mod-desc">{{ m.desc }}</div>
          <div class="mod-go">进入 →</div>
        </RouterLink>
      </div>
    </section>

    <!-- 主要指数 -->
    <section class="section card">
      <div class="section-head">
        <h2>主要指数</h2>
        <RouterLink class="link-more" to="/market/trend">走势对比 →</RouterLink>
      </div>
      <div class="index-grid">
        <div v-for="item in indices" :key="item.code" class="index-card">
          <div class="idx-name">{{ item.name }}</div>
          <div class="idx-code">{{ item.code }}</div>
          <div class="idx-price" :class="pctClass(item.change_pct)">
            {{ formatNum(item.price) }}
          </div>
          <div class="idx-change" :class="pctClass(item.change_pct)">
            <span>{{ formatSigned(item.change) }}</span>
            <span>{{ formatPct(item.change_pct) }}</span>
          </div>
          <div class="idx-meta">
            <span>开 {{ formatNum(item.open) }}</span>
            <span>高 {{ formatNum(item.high) }}</span>
            <span>低 {{ formatNum(item.low) }}</span>
          </div>
          <div class="idx-meta muted">额 {{ formatTurnover(item.turnover) }}</div>
        </div>
        <div v-if="!indices.length && !loading" class="empty empty-state">暂无指数数据</div>
      </div>
    </section>

    <!-- 宽基指数估值分位 -->
    <section v-if="valuations.items?.length" class="section card">
      <div class="section-head">
        <h2>指数估值（滚动市盈率）</h2>
        <span v-if="valuations.meta?.disclaimer" class="val-note">{{
          valuations.meta.disclaimer
        }}</span>
      </div>
      <div class="val-grid">
        <div v-for="v in valuations.items" :key="v.name" class="val-card">
          <div class="val-head">
            <span class="val-name">{{ v.name }}</span>
            <span class="val-date">截至 {{ v.date }}</span>
          </div>
          <div class="val-pe">
            PE-TTM <b>{{ v.pe }}</b>
          </div>
          <div class="val-bar">
            <div class="val-bar-fill" :style="{ width: v.pe_percentile + '%' }"></div>
            <span class="val-mark" :style="{ left: v.pe_percentile + '%' }"></span>
          </div>
          <div class="val-pct">
            历史分位
            <b :class="v.pe_percentile <= 30 ? 'v-low' : v.pe_percentile >= 70 ? 'v-high' : ''"
              >{{ v.pe_percentile }}%</b
            >
          </div>
          <div class="val-span">
            区间 {{ v.start_date }} ~ {{ v.date }} · {{ v.history_count }} 日
          </div>
        </div>
      </div>
    </section>

    <!-- 资金与情绪摘要 -->
    <section class="section card">
      <div class="section-head">
        <h2>资金与情绪</h2>
        <RouterLink class="link-more" to="/market/sectors">板块轮动 →</RouterLink>
      </div>

      <div class="summary-row">
        <div class="summary-card">
          <div class="slabel">北向资金净买额（合计）</div>
          <div class="svalue" :class="pctClass(northNet)">
            {{ formatAmount(northNet, { unit: '亿', signed: true }) }}
          </div>
          <div class="shint">沪股通 + 深股通</div>
        </div>
        <div class="summary-card">
          <div class="slabel">上涨 / 下跌 / 平盘</div>
          <div class="svalue trio">
            <span class="up">{{ activity.up ?? '-' }}</span>
            <span class="sep">/</span>
            <span class="down">{{ activity.down ?? '-' }}</span>
            <span class="sep">/</span>
            <span>{{ activity.flat ?? '-' }}</span>
          </div>
          <div class="shint">
            涨停 {{ activity.limit_up ?? '-' }} · 跌停 {{ activity.limit_down ?? '-' }}
            <span v-if="activity.activity"> · 活跃度 {{ activity.activity }}</span>
          </div>
        </div>
        <div class="summary-card">
          <div class="slabel">两融余额（沪深）</div>
          <div class="svalue">
            {{ margin.available ? formatAmount(margin.total, { unit: '亿' }) : '-' }}
          </div>
          <div class="shint">
            <span v-if="margin.chg_1d != null" :class="pctClass(margin.chg_1d)">
              日变化 {{ formatAmount(margin.chg_1d, { unit: '亿', signed: true }) }}
            </span>
            <span v-else>日变化 -</span>
            <template v-if="margin.date"> · 截至 {{ margin.date }}</template>
          </div>
          <div v-if="margin.message" class="shint">{{ margin.message }}</div>
        </div>
        <div class="summary-card chart-sm" v-if="activityChartOption.series">
          <v-chart :option="activityChartOption" autoresize style="height: 140px; width: 100%" />
        </div>
      </div>

      <div class="table-wrap" v-if="zt.available">
        <h3>
          涨停池情绪
          <span v-if="zt.date" class="zt-date">
            （{{ zt.date }}{{ zt.is_live ? ' · 盘中实时' : ' · 收盘口径' }}）
          </span>
        </h3>
        <div class="zt-metrics">
          <span
            >涨停 <b class="up">{{ zt.zt_count ?? '-' }}</b></span
          >
          <span
            >炸板 <b>{{ zt.zb_count ?? '-' }}</b></span
          >
          <span
            >跌停 <b class="down">{{ zt.dt_count ?? '-' }}</b></span
          >
          <span
            >封板率 <b>{{ zt.seal_rate != null ? zt.seal_rate + '%' : '-' }}</b></span
          >
          <span
            >最高连板 <b>{{ zt.max_lb != null ? zt.max_lb + ' 板' : '-' }}</b></span
          >
          <span
            >连板家数 <b>{{ zt.lb_count ?? '-' }}</b></span
          >
        </div>
        <table class="data-table" v-if="zt.top?.length">
          <thead>
            <tr>
              <th>代码</th>
              <th>名称</th>
              <th>连板数</th>
              <th>行业</th>
              <th>最新价</th>
              <th>涨跌幅</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in zt.top" :key="row.code">
              <td>{{ row.code }}</td>
              <td>{{ row.name }}</td>
              <td>{{ row.lb }} 板</td>
              <td>{{ row.industry }}</td>
              <td>{{ row.price ?? '-' }}</td>
              <td :class="pctClass(row.pct)">{{ formatPct(row.pct) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="zt.message" class="shint">{{ zt.message }}</div>
      </div>

      <div class="table-wrap">
        <h3>沪深港通</h3>
        <table class="data-table" v-if="hsgt.length">
          <thead>
            <tr>
              <th>日期</th>
              <th>板块</th>
              <th>方向</th>
              <th>成交净买额</th>
              <th>上涨/下跌</th>
              <th>相关指数</th>
              <th>指数涨跌</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, i) in hsgt" :key="i">
              <td>{{ row.trade_date }}</td>
              <td>{{ row.board }}</td>
              <td>{{ row.direction }}</td>
              <td :class="pctClass(row.net_buy)">
                {{ formatAmount(row.net_buy, { unit: '亿', signed: true }) }}
              </td>
              <td>
                <span class="up">{{ row.up_count ?? '-' }}</span>
                /
                <span class="down">{{ row.down_count ?? '-' }}</span>
              </td>
              <td>{{ row.related_index }}</td>
              <td :class="pctClass(row.index_change_pct)">{{ formatPct(row.index_change_pct) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty-inline empty-state">暂无沪深港通数据</div>
      </div>

      <div class="chart-block">
        <div class="section-head">
          <h3>
            大盘主力资金净流入<span v-if="flowData?.window?.label" class="flow-label"
              >（{{ flowData.window.label }}）</span
            >
          </h3>
          <PeriodPicker
            :model-value="flowPeriod"
            :options="FLOW_PERIODS"
            :loading="flowLoading"
            @update:model-value="setFlowPeriod"
          />
        </div>
        <div v-if="flowError" class="error-box sm">{{ flowError }}</div>
        <div class="flow-summary" v-if="flowData?.available && flowSummary.days != null">
          <span
            >区间交易日 <b>{{ flowSummary.days }}</b></span
          >
          <span
            >主力合计
            <b :class="pctClass(flowSummary.total_main_net)">{{
              formatAmount(flowSummary.total_main_net, { signed: true })
            }}</b></span
          >
          <span
            >净流入 <b class="up">{{ flowSummary.inflow_days ?? '-' }} 天</b></span
          >
          <span
            >净流出 <b class="down">{{ flowSummary.outflow_days ?? '-' }} 天</b></span
          >
        </div>
        <p v-if="flowNote" class="flow-note">{{ flowNote }}</p>
        <v-chart
          v-if="mainHist.available && mainHist.items?.length"
          :option="fundChartOption"
          autoresize
          style="height: 280px; width: 100%"
        />
        <div v-else class="empty-inline empty-state">
          {{ mainHist.message || '主力资金历史暂不可用' }}
        </div>
      </div>

      <div class="concept-block" v-if="concept.available">
        <h3>概念资金 TOP（摘要）</h3>
        <div class="concept-grid">
          <div class="concept-col">
            <div class="concept-title up">净流入</div>
            <table class="data-table">
              <thead>
                <tr>
                  <th>板块</th>
                  <th>净额</th>
                  <th>涨跌幅</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, i) in (concept.inflow_top || []).slice(0, 5)" :key="'in' + i">
                  <td>{{ row.name }}</td>
                  <td :class="row.net > 0 ? 'up' : row.net < 0 ? 'down' : ''">
                    {{ formatAmount(row.net, { signed: true }) }}
                  </td>
                  <td :class="pctClass(row.change_pct)">{{ formatPct(row.change_pct) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div class="concept-col">
            <div class="concept-title down">净流出</div>
            <table class="data-table">
              <thead>
                <tr>
                  <th>板块</th>
                  <th>净额</th>
                  <th>涨跌幅</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(row, i) in (concept.outflow_top || []).slice(0, 5)" :key="'out' + i">
                  <td>{{ row.name }}</td>
                  <td :class="row.net > 0 ? 'up' : row.net < 0 ? 'down' : ''">
                    {{ formatAmount(row.net, { signed: true }) }}
                  </td>
                  <td :class="pctClass(row.change_pct)">{{ formatPct(row.change_pct) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.market-page {
  color: var(--text-secondary);
}

/* 指数估值分位 */
.val-note {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
.val-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-3);
}
.val-card {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
}
.val-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
}
.val-name {
  font-size: var(--fs-base);
  color: var(--text-primary);
}
.val-date {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
.val-pe {
  margin-top: var(--space-2);
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
.val-pe b {
  font-size: var(--fs-lg);
  color: var(--text-primary);
  margin-left: 6px;
  font-variant-numeric: tabular-nums;
}
.val-bar {
  position: relative;
  height: 8px;
  background: var(--bg-primary);
  border-radius: var(--radius-xs);
  margin: 10px 0 8px;
  overflow: visible;
}
.val-bar-fill {
  height: 100%;
  border-radius: var(--radius-xs);
  background: var(--accent);
}
.val-mark {
  position: absolute;
  top: -3px;
  width: 2px;
  height: 14px;
  background: var(--text-primary);
}
.val-pct {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
.val-pct b {
  margin-left: var(--space-1);
  font-variant-numeric: tabular-nums;
}
.val-pct b.v-low {
  color: var(--warn);
}
.val-pct b.v-high {
  color: var(--danger);
}
.val-span {
  margin-top: 6px;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
@media (max-width: 1000px) {
  .val-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}

/* 页头用全局 .page-header / .page-title / .page-sub，这里只补副标题间距 */
.sub {
  margin-top: var(--space-1);
}

.error-box {
  background: var(--danger-bg);
  color: var(--danger);
  padding: var(--space-3) var(--space-4);
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-4);
}

/* 面板容器用全局 .card，这里只管外边距 */
.section {
  margin-bottom: var(--space-5);
}

.section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 14px;
  gap: var(--space-3);
}

.section h2 {
  font-size: var(--fs-md);
  color: var(--text-primary);
  margin: 0 0 14px;
}

.section-head h2 {
  margin: 0;
}

.section h3 {
  font-size: var(--fs-base);
  color: var(--text-secondary);
  margin: var(--space-4) 0 10px;
}

.link-more {
  color: var(--accent);
  font-size: var(--fs-sm);
  text-decoration: none;
  white-space: nowrap;
}

.link-more:hover {
  text-decoration: underline;
}

.module-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: var(--space-3);
}

.module-card {
  display: block;
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  text-decoration: none;
  color: inherit;
  transition: border-color var(--ease);
}

.module-card:hover {
  border-color: var(--accent);
}

.mod-title {
  font-size: var(--fs-md);
  font-weight: 700;
  color: var(--text-primary);
  margin-bottom: 6px;
}

.mod-desc {
  font-size: var(--fs-xs);
  color: var(--text-muted);
  line-height: 1.4;
  min-height: 34px;
}

.mod-go {
  margin-top: 10px;
  font-size: var(--fs-sm);
  color: var(--accent);
  font-weight: 600;
}

.index-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: var(--space-3);
}

.index-card {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: var(--space-3) 14px;
}
.idx-name {
  color: var(--text-primary);
  font-weight: 600;
  font-size: var(--fs-base);
}
.idx-code {
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-bottom: 6px;
}
.idx-price {
  font-size: var(--fs-lg);
  font-weight: bold;
  margin: var(--space-1) 0;
  font-variant-numeric: tabular-nums;
}
.idx-change {
  display: flex;
  gap: 10px;
  font-size: var(--fs-sm);
  font-weight: 600;
  margin-bottom: var(--space-2);
  font-variant-numeric: tabular-nums;
}
.idx-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  font-size: var(--fs-xs);
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
.idx-meta.muted {
  margin-top: var(--space-1);
  color: var(--text-muted);
}

.summary-row {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: var(--space-3);
  margin-bottom: var(--space-2);
}

.summary-card {
  background: var(--surface-inset);
  border-radius: var(--radius-sm);
  padding: 14px;
}

.summary-card.chart-sm {
  min-height: 140px;
}
.slabel {
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-bottom: 6px;
}
.svalue {
  font-size: var(--fs-lg);
  font-weight: bold;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.svalue.trio {
  font-size: var(--fs-md);
  display: flex;
  align-items: baseline;
  gap: 6px;
}
.sep {
  color: var(--text-muted);
}
.shint {
  margin-top: 6px;
  font-size: var(--fs-xs);
  color: var(--text-muted);
}

.zt-date {
  color: var(--text-muted);
  font-size: var(--fs-xs);
  font-weight: normal;
}
.zt-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  margin: var(--space-2) 0 10px;
  font-size: var(--fs-sm);
  color: var(--text-secondary);
  font-variant-numeric: tabular-nums;
}
.zt-metrics b {
  color: var(--text-primary);
  margin-left: var(--space-1);
}

.table-wrap {
  overflow-x: auto;
}

.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-sm);
}

.data-table th {
  background: var(--surface-3);
  color: var(--text-secondary);
  font-weight: normal;
  text-align: left;
  padding: var(--space-2) 10px;
  white-space: nowrap;
}

.data-table td {
  padding: var(--space-2) 10px;
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
}

.chart-block {
  margin-top: var(--space-2);
}
.chart-block .section-head {
  margin: 0 0 10px;
}
.chart-block .section-head h3 {
  margin: 0;
}
.flow-label {
  color: var(--text-muted);
  font-weight: normal;
  font-size: var(--fs-xs);
}
.flow-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  align-items: baseline;
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-bottom: var(--space-2);
  font-variant-numeric: tabular-nums;
}
.flow-summary b {
  color: var(--text-primary);
  font-size: var(--fs-sm);
}
.flow-note {
  color: var(--warn);
  font-size: var(--fs-xs);
  margin: 0 0 var(--space-2);
}
.concept-block {
  margin-top: var(--space-3);
}
.concept-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-4);
}
.concept-title {
  font-size: var(--fs-sm);
  font-weight: 600;
  margin-bottom: var(--space-2);
}

/* 空态用全局 .empty-state；行内空态只收紧内边距 */
.empty-inline {
  padding: var(--space-6) var(--space-4);
}

.up {
  color: var(--up);
  font-weight: 600;
}
.down {
  color: var(--down);
  font-weight: 600;
}

@media (max-width: 640px) {
  .page-title {
    font-size: var(--fs-lg);
  }
  .idx-price {
    font-size: var(--fs-md);
  }
  .concept-grid {
    grid-template-columns: 1fr;
  }
}
</style>
