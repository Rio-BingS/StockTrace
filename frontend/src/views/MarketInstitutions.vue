<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { TooltipComponent, GridComponent, LegendComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import MarketSubNav from '../components/MarketSubNav.vue'
import PeriodPicker from '../components/PeriodPicker.vue'
import { marketApi } from '../api/stocks.js'
import { formatNum, formatPct, pctClass } from '../utils/format.js'
import { formatAmount, formatVolume } from '../utils/marketFormat.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import { trendColor } from '../constants/colors.js'
import { NORTH_PERIODS } from '../constants/periods.js'
// 图表 tooltip / 坐标轴配色统一取自 charts/theme.js（ARC-06）
import {
  TOOLTIP_STYLE,
  AXIS_LABEL_COLOR,
  AXIS_LINE_COLOR,
  SPLIT_LINE_COLOR,
} from '../charts/theme.js'

// 显式组件名：App.vue 的 KeepAlive include 按它匹配，不依赖文件名推断（FEF-15）
defineOptions({ name: 'MarketInstitutions' })

use([BarChart, LineChart, TooltipComponent, GridComponent, LegendComponent, CanvasRenderer])

const loading = ref(false)
const detailLoading = ref(false)
const error = ref('')
const data = ref(null)
const tab = ref('stock') // stock | org
const stockCode = ref('')
const stockDetail = ref(null)
const detailError = ref('')

const byStock = computed(() => data.value?.by_stock || {})
const byOrg = computed(() => data.value?.by_institution || {})
const disclaimer = computed(() => data.value?.disclaimer || '')
const stockItems = computed(() => byStock.value.items || [])
const orgItems = computed(() => byOrg.value.items || [])

// ── 北向资金区间（/market/northbound/，未加载时回退 institutions 内嵌 30 日视图） ──
const northPeriod = ref('1m')
const northLoading = ref(false)
const northError = ref('')
const northData = ref(null)
const north = computed(() => northData.value || data.value?.northbound || {})
const northSummary = computed(() => northData.value?.summary || {})

// 切换区间/查询代码时取消旧请求、丢弃晚到的旧响应（FEF-06）
const northGuard = createRequestGuard()
const detailGuard = createRequestGuard()

async function loadNorth() {
  const req = northGuard.next()
  northLoading.value = true
  northError.value = ''
  try {
    const res = await marketApi.getNorthbound({ period: northPeriod.value }, { signal: req.signal })
    if (req.isLatest()) northData.value = res.data
  } catch (e) {
    if (!req.isLatest() || isCanceled(e)) return
    console.error(e)
    northError.value = errorMessage(e, '加载北向区间数据失败')
  } finally {
    if (req.isLatest()) northLoading.value = false
  }
}
function setNorthPeriod(p) {
  if (northPeriod.value === p) return
  northPeriod.value = p
  loadNorth()
}

const northChart = computed(() => {
  const items = north.value.items || []
  if (!items.length) return {}
  const dates = items.map((i) => i.date)
  const nets = items.map((i) => i.net_buy)
  return {
    backgroundColor: 'transparent',
    tooltip: {
      trigger: 'axis',
      ...TOOLTIP_STYLE,
    },
    grid: { left: '8%', right: '4%', top: '14%', bottom: '18%' },
    xAxis: {
      type: 'category',
      data: dates,
      axisLabel: { color: AXIS_LABEL_COLOR, fontSize: 11, rotate: 30 },
      axisLine: { lineStyle: { color: AXIS_LINE_COLOR } },
    },
    yAxis: {
      type: 'value',
      name: '亿',
      nameTextStyle: { color: AXIS_LABEL_COLOR },
      axisLabel: { color: AXIS_LABEL_COLOR, fontSize: 11 },
      splitLine: { lineStyle: { color: SPLIT_LINE_COLOR } },
    },
    series: [
      {
        name: '北向净买额',
        type: 'bar',
        data: nets,
        itemStyle: {
          color: (p) => trendColor(p.value),
        },
      },
    ],
  }
})

function formatChg(val) {
  if (val == null || Number.isNaN(Number(val))) return '-'
  const n = Number(val)
  const s = n > 0 ? `+${n}` : `${n}`
  return s
}

async function load(code = null) {
  loading.value = true
  error.value = ''
  try {
    const res = await marketApi.getInstitutions(code || undefined)
    data.value = res.data
    if (res.data?.stock_detail) {
      stockDetail.value = res.data.stock_detail
    }
  } catch (e) {
    console.error(e)
    error.value = errorMessage(e, '加载机构持仓失败')
  } finally {
    loading.value = false
  }
}

// 内联多语句处理器在 Prettier（semi: false）格式化后会变成无分号多行，Vue 模板编译失败，改为函数（OPS-10）
function showDetail(code) {
  stockCode.value = code
  loadDetail()
}

async function loadDetail() {
  const code = (stockCode.value || '').trim()
  if (!code) {
    detailError.value = '请输入 6 位股票代码'
    return
  }
  const req = detailGuard.next()
  detailLoading.value = true
  detailError.value = ''
  try {
    const res = await marketApi.getInstitutions(code, { signal: req.signal })
    if (!req.isLatest()) return
    stockDetail.value = res.data?.stock_detail || null
    if (!stockDetail.value?.available) {
      detailError.value = stockDetail.value?.message || '未查到该股机构数据'
    }
  } catch (e) {
    if (!req.isLatest() || isCanceled(e)) return
    console.error(e)
    detailError.value = errorMessage(e, '查询失败')
    stockDetail.value = null
  } finally {
    if (req.isLatest()) detailLoading.value = false
  }
}

onMounted(() => {
  load()
  loadNorth()
})
onUnmounted(() => {
  northGuard.abort()
  detailGuard.abort()
})
</script>

<template>
  <div class="page">
    <MarketSubNav />
    <div class="page-header">
      <div>
        <h1 class="page-title">机构持仓</h1>
        <p class="page-sub">
          季报机构持股 · 股东变动 · 北向资金
          <span v-if="data?.updated_at"> · {{ data.updated_at }}</span>
        </p>
      </div>
      <button class="btn btn-primary" @click="load()" :disabled="loading">
        {{ loading ? '加载中...' : '刷新' }}
      </button>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>
    <div v-if="disclaimer" class="note">{{ disclaimer }}</div>

    <!-- 北向资金 -->
    <section class="section">
      <div class="section-head">
        <h2>北向资金（外资通道）</h2>
        <PeriodPicker
          :model-value="northPeriod"
          :options="NORTH_PERIODS"
          :loading="northLoading"
          @update:model-value="setNorthPeriod"
        />
      </div>
      <div v-if="northError" class="error-box sm">{{ northError }}</div>
      <p class="hint" v-if="!north.available">{{ north.message || '暂无北向序列' }}</p>
      <template v-else>
        <div class="north-summary" v-if="northSummary.days != null">
          <span
            >区间交易日 <b>{{ northSummary.days }}</b></span
          >
          <span
            >合计净买额
            <b :class="pctClass(northSummary.total_net_buy)">
              {{ northSummary.total_net_buy != null ? `${northSummary.total_net_buy} 亿` : '-' }}
            </b></span
          >
          <span
            >净流入 <b class="up">{{ northSummary.inflow_days ?? '-' }} 天</b></span
          >
          <span
            >净流出 <b class="down">{{ northSummary.outflow_days ?? '-' }} 天</b></span
          >
          <span v-if="northData?.window?.label" class="muted">{{ northData.window.label }}</span>
        </div>
        <v-chart
          v-if="northChart.series"
          :option="northChart"
          autoresize
          style="height: 280px; width: 100%"
        />
      </template>
    </section>

    <!-- 个股查询 -->
    <section class="section">
      <h2>个股机构明细</h2>
      <div class="search-row">
        <input
          v-model="stockCode"
          class="code-input"
          maxlength="6"
          placeholder="股票代码，如 600519"
          @keyup.enter="loadDetail"
        />
        <button class="btn" @click="loadDetail" :disabled="detailLoading">
          {{ detailLoading ? '查询中...' : '查询' }}
        </button>
      </div>
      <div v-if="detailError" class="error-box sm">{{ detailError }}</div>
      <template v-if="stockDetail?.available">
        <p class="hint">
          {{ stockDetail.code }}
          <span v-if="stockDetail.quarter_label">
            · 机构明细季报 {{ stockDetail.quarter_label }}</span
          >
        </p>
        <div class="detail-grid">
          <div class="table-wrap">
            <h3>机构持股明细</h3>
            <table class="data-table" v-if="stockDetail.institutions?.length">
              <thead>
                <tr>
                  <th>类型</th>
                  <th>机构</th>
                  <th>持股数</th>
                  <th>持股比例%</th>
                  <th>流通占比%</th>
                  <th>比例增幅</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(r, i) in stockDetail.institutions" :key="i">
                  <td>{{ r.type || '-' }}</td>
                  <td class="name">{{ r.inst_name || r.inst_code || '-' }}</td>
                  <td>{{ formatVolume(r.shares) }}</td>
                  <td>{{ formatNum(r.ratio) }}</td>
                  <td>{{ formatNum(r.float_ratio) }}</td>
                  <td :class="pctClass(r.ratio_chg)">{{ formatPct(r.ratio_chg) }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else class="hint">无机构明细</p>
          </div>
          <div class="table-wrap">
            <h3>十大流通股东</h3>
            <table class="data-table" v-if="stockDetail.top_holders?.length">
              <thead>
                <tr>
                  <th>#</th>
                  <th>股东</th>
                  <th>持股数</th>
                  <th>比例%</th>
                  <th>性质</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(r, i) in stockDetail.top_holders" :key="i">
                  <td>{{ r.rank ?? i + 1 }}</td>
                  <td class="name">{{ r.name }}</td>
                  <td>{{ formatVolume(r.shares) }}</td>
                  <td>{{ formatNum(r.ratio) }}</td>
                  <td>{{ r.nature || '-' }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else class="hint">无十大股东数据</p>
          </div>
        </div>
      </template>
    </section>

    <div class="seg">
      <button
        class="chip"
        :class="{ active: tab === 'stock' }"
        :aria-pressed="tab === 'stock' ? 'true' : 'false'"
        @click="tab = 'stock'"
      >
        按股票
        <span v-if="byStock.quarter_label" class="tag">{{ byStock.quarter_label }}</span>
      </button>
      <button
        class="chip"
        :class="{ active: tab === 'org' }"
        :aria-pressed="tab === 'org' ? 'true' : 'false'"
        @click="tab = 'org'"
      >
        按机构
        <span v-if="byOrg.report_date" class="tag">{{ byOrg.report_date }}</span>
      </button>
    </div>

    <!-- 按股票 -->
    <section class="section" v-show="tab === 'stock'">
      <h2>机构持股变化（按股票）</h2>
      <p class="hint" v-if="!byStock.available">{{ byStock.message || '暂无数据' }}</p>
      <div class="table-wrap" v-else>
        <table class="data-table">
          <thead>
            <tr>
              <th>代码</th>
              <th>名称</th>
              <th>机构数</th>
              <th>机构数变化</th>
              <th>持股比例%</th>
              <th>比例增幅</th>
              <th>流通占比%</th>
              <th>流通占比增幅</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in stockItems" :key="row.code">
              <td>
                <button class="link-btn" @click="showDetail(row.code)">
                  {{ row.code }}
                </button>
              </td>
              <td class="name">{{ row.name }}</td>
              <td>{{ row.inst_count ?? '-' }}</td>
              <td :class="pctClass(row.inst_count_chg)">{{ formatChg(row.inst_count_chg) }}</td>
              <td>{{ formatNum(row.hold_ratio) }}</td>
              <td :class="pctClass(row.hold_ratio_chg)">{{ formatPct(row.hold_ratio_chg) }}</td>
              <td>{{ formatNum(row.float_ratio) }}</td>
              <td :class="pctClass(row.float_ratio_chg)">{{ formatPct(row.float_ratio_chg) }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 按机构 -->
    <section class="section" v-show="tab === 'org'">
      <h2>机构股东变动（按机构）</h2>
      <p class="hint" v-if="byOrg.disclaimer">{{ byOrg.disclaimer }}</p>
      <p class="hint" v-if="!byOrg.available">{{ byOrg.message || '暂无数据' }}</p>
      <div class="table-wrap" v-else>
        <table class="data-table">
          <thead>
            <tr>
              <th>机构名称</th>
              <th>类型</th>
              <th>总持有</th>
              <th>新进</th>
              <th>增加</th>
              <th>减少</th>
              <th>流通市值</th>
              <th>样本个股</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, i) in orgItems" :key="i">
              <td class="name">{{ row.name }}</td>
              <td>{{ row.type || '-' }}</td>
              <td>{{ row.hold_count ?? '-' }}</td>
              <td class="up">{{ row.new_count ?? '-' }}</td>
              <td class="up">{{ row.increase_count ?? '-' }}</td>
              <td class="down">{{ row.decrease_count ?? '-' }}</td>
              <td>{{ formatAmount(row.market_value) }}</td>
              <td class="samples">
                <span
                  v-for="(s, j) in (row.sample_stocks || []).slice(0, 3)"
                  :key="j"
                  class="sample"
                  >{{ s.name || s.code }}</span
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.page {
  max-width: 1200px;
  margin: 0 auto;
  padding: var(--space-4) var(--space-5) 40px;
  color: var(--text-secondary);
}

.error-box {
  background: var(--danger-bg);
  color: var(--danger);
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-3);
  font-size: var(--fs-sm);
}

.error-box.sm {
  margin-top: var(--space-2);
}

.note {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  color: var(--text-secondary);
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-4);
  font-size: var(--fs-xs);
  line-height: 1.5;
}

.section {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: var(--space-4);
  margin-bottom: var(--space-4);
}

.section h2 {
  margin: 0 0 var(--space-3);
  font-size: var(--fs-md);
  color: var(--text-primary);
}

.section h3 {
  margin: 0 0 var(--space-2);
  font-size: var(--fs-base);
  color: var(--text-secondary);
}

.hint {
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin: 0 0 10px;
}

.seg {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
}

.tag {
  margin-left: 6px;
  font-size: var(--fs-xs);
  opacity: 0.8;
}

.search-row {
  display: flex;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}

.code-input {
  background: var(--surface-input);
  border: 1px solid var(--border-strong);
  color: var(--text-primary);
  border-radius: var(--radius-sm);
  padding: var(--space-2) var(--space-3);
  font-size: var(--fs-base);
  width: 180px;
}

.detail-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-4);
}

.table-wrap {
  overflow-x: auto;
}

.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-sm);
}

.data-table th,
.data-table td {
  padding: var(--space-2) 10px;
  text-align: left;
  border-bottom: 1px solid var(--border-subtle);
  white-space: nowrap;
}

.data-table th {
  background: var(--surface-inset);
  color: var(--text-muted);
  font-weight: 500;
}

.data-table td.name {
  max-width: 220px;
  white-space: normal;
  word-break: break-all;
  color: var(--text-primary);
}

.data-table .up {
  color: var(--up);
}
.data-table .down {
  color: var(--down);
}

.link-btn {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  padding: 0;
  font-size: inherit;
}

.link-btn:hover {
  text-decoration: underline;
}

.samples {
  white-space: normal;
  max-width: 200px;
}

.sample {
  display: inline-block;
  background: var(--surface-2);
  color: var(--text-secondary);
  font-size: var(--fs-xs);
  padding: 2px 6px;
  border-radius: var(--radius-xs);
  margin: 2px var(--space-1) 2px 0;
}

@media (max-width: 900px) {
  .detail-grid {
    grid-template-columns: 1fr;
  }
}
.section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-bottom: var(--space-3);
}

.section-head h2 {
  margin: 0;
}

.north-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  align-items: baseline;
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-bottom: 10px;
}

.north-summary b {
  color: var(--text-primary);
  font-size: var(--fs-sm);
}
.north-summary .muted {
  color: var(--text-muted);
}
</style>
