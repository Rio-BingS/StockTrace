<script setup>
import { ref, onMounted, onUnmounted, computed, watch } from 'vue'
import { useRoute } from 'vue-router'
import { stockApi, marketApi } from '../api/stocks.js'
import {
  formatPct,
  formatNum,
  formatRate,
  formatSigned,
  formatDateTime,
  pctClass,
} from '../utils/format.js'
import { formatAmount } from '../utils/marketFormat.js'
import { quoteForDate } from '../utils/intraday.js'
import { pageTitle } from '../utils/routerHelpers.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import KlineChart from '../components/KlineChart.vue'
import IntradayChart from '../components/IntradayChart.vue'
import AiAnalysisPanel from '../components/AiAnalysisPanel.vue'

const route = useRoute()
const stockId = computed(() => route.params.id)
const code = ref('')
const stockInfo = ref(null)

const dailyData = ref([])
const latestQuote = ref(null)
const minuteData = ref([])
const loading = ref(false)
const loadError = ref('')
const margin = ref(null)
const days = ref(30)

// 当前走势图显示的日期和对应日K数据
const intradayDate = ref('')
const intradayQuote = ref(null)

const pageGuard = createRequestGuard()
const dailyGuard = createRequestGuard()
const minuteGuard = createRequestGuard()
const marginGuard = createRequestGuard()

async function loadMargin() {
  margin.value = null
  const c = code.value
  if (!c) return
  const req = marginGuard.next()
  try {
    const data = (await marketApi.getStockMargin(c, { signal: req.signal })).data
    // 切换股票后旧请求晚到时丢弃
    if (req.isLatest() && code.value === c) margin.value = data
  } catch (e) {
    if (!isCanceled(e) && req.isLatest() && code.value === c) {
      console.error(e)
      margin.value = { available: false, message: errorMessage(e, '两融数据加载失败，稍后可重试') }
    }
  }
}

function listOf(res) {
  return res.data.results || res.data
}

async function loadData() {
  const req = pageGuard.next()
  dailyGuard.abort()
  minuteGuard.abort()
  const id = stockId.value
  loading.value = true
  loadError.value = ''
  try {
    // 股票信息、日线、最新行情互不依赖，并行请求；单个失败不拖垮其它区块（FEF-14）
    const [infoRes, dailyRes, latestRes] = await Promise.allSettled([
      stockInfo.value ? Promise.resolve(null) : stockApi.get(id, { signal: req.signal }),
      stockApi.getDaily(id, { days: days.value }, { signal: req.signal }),
      stockApi.getDailyLatest(id, { signal: req.signal }),
    ])
    if (!req.isLatest()) return

    const errs = []
    if (infoRes.status === 'fulfilled') {
      if (infoRes.value) {
        stockInfo.value = infoRes.value.data
        if (stockInfo.value) code.value = stockInfo.value.code
      }
    } else if (!isCanceled(infoRes.reason)) {
      console.error('加载股票信息失败', infoRes.reason)
      errs.push(errorMessage(infoRes.reason, '加载股票信息失败'))
    }
    if (dailyRes.status === 'fulfilled') {
      dailyData.value = listOf(dailyRes.value)
    } else if (!isCanceled(dailyRes.reason)) {
      console.error('加载日线数据失败', dailyRes.reason)
      errs.push(errorMessage(dailyRes.reason, '加载日线数据失败'))
    }
    if (latestRes.status === 'fulfilled') {
      latestQuote.value = latestRes.value.data
    } else if (!isCanceled(latestRes.reason)) {
      console.error('加载最新行情失败', latestRes.reason)
      errs.push(errorMessage(latestRes.reason, '加载最新行情失败'))
    }
    if (errs.length && !dailyData.value.length && !latestQuote.value) {
      loadError.value = errs[0]
    }

    // 默认加载当日走势
    if (latestQuote.value?.trade_date) {
      await showIntraday(latestQuote.value.trade_date)
    } else {
      minuteData.value = []
      intradayDate.value = ''
      intradayQuote.value = null
    }
  } finally {
    if (req.isLatest()) loading.value = false
  }
}

// 切换显示天数只重拉日线，保留用户在 K 线上选中的分时日期（FEF-14 / FE-H5）
async function loadDaily() {
  const id = stockId.value
  const req = dailyGuard.next()
  try {
    const res = await stockApi.getDaily(id, { days: days.value }, { signal: req.signal })
    if (!req.isLatest() || id !== stockId.value) return
    dailyData.value = listOf(res)
    if (intradayDate.value) {
      intradayQuote.value = quoteForDate(dailyData.value, latestQuote.value, intradayDate.value)
    }
  } catch (e) {
    if (!req.isLatest() || isCanceled(e)) return
    console.error('加载日线数据失败', e)
  }
}

async function showIntraday(date) {
  intradayDate.value = date
  // 只用同一交易日的行情做分时基准，找不到时不借用别的交易日的昨收（FEF-13）
  intradayQuote.value = quoteForDate(dailyData.value, latestQuote.value, date)
  await loadMinuteData(date)
}

async function loadMinuteData(date) {
  const id = stockId.value
  const req = minuteGuard.next()
  try {
    const res = await stockApi.getMinutes(id, { date }, { signal: req.signal })
    // 连续点击不同日期 / 切换股票时，只保留最后一次请求的结果
    if (!req.isLatest() || id !== stockId.value || date !== intradayDate.value) return
    minuteData.value = listOf(res)
  } catch (e) {
    if (!req.isLatest() || isCanceled(e) || id !== stockId.value || date !== intradayDate.value) {
      return
    }
    console.error('加载分钟数据失败', e)
    minuteData.value = []
  }
}

// K线图点击某日时切换走势图
function onKlineDateClick(date) {
  showIntraday(date)
  // 滚动到走势图区域
  document.querySelector('.intraday-section')?.scrollIntoView({ behavior: 'smooth' })
}

function resetAndLoad() {
  stockInfo.value = null
  code.value = ''
  dailyData.value = []
  latestQuote.value = null
  minuteData.value = []
  intradayDate.value = ''
  intradayQuote.value = null
  loadError.value = ''
  loadData()
}

onMounted(() => {
  loadData()
})

onUnmounted(() => {
  pageGuard.abort()
  dailyGuard.abort()
  minuteGuard.abort()
  marginGuard.abort()
})

watch(stockId, () => {
  resetAndLoad()
})

// 两融依赖 code：code 在 loadData 拉到股票信息后才赋值，
// 因此监听 code 变化再加载（首次进入和切换股票都会触发）
watch(code, (c) => {
  if (c) loadMargin()
  else margin.value = null
})

// 标题带上股票代码与名称，多标签页时便于区分（FEF-16）
watch(latestQuote, (q) => {
  if (q?.code) document.title = pageTitle(`${q.code} ${q.name || ''}`.trim())
})
</script>

<template>
  <div class="stock-detail" v-if="!loading || latestQuote">
    <div class="detail-header">
      <router-link to="/" class="back-link">← 返回面板</router-link>
      <h1 v-if="latestQuote">{{ latestQuote.code }} {{ latestQuote.name }}</h1>
      <h1 v-else>{{ code }}</h1>
    </div>

    <div v-if="loadError" class="load-error" role="alert">{{ loadError }}</div>

    <!-- 数据摘要 -->
    <div class="quote-summary" v-if="latestQuote">
      <div class="summary-grid">
        <div class="summary-item">
          <span class="label">交易日期</span>
          <span class="value">{{ latestQuote.trade_date }}</span>
        </div>
        <div class="summary-item">
          <span class="label">昨收</span>
          <span class="value">{{ formatNum(latestQuote.prev_close) }}</span>
        </div>
        <div class="summary-item">
          <span class="label">开盘价</span>
          <span class="value">{{ formatNum(latestQuote.open_price) }}</span>
        </div>
        <div class="summary-item">
          <span class="label">收盘价</span>
          <span class="value">{{ formatNum(latestQuote.close_price) }}</span>
        </div>
        <div class="summary-item">
          <span class="label">涨跌幅</span>
          <span class="value" :class="pctClass(latestQuote.change_pct)">
            {{ formatPct(latestQuote.change_pct) }}
          </span>
        </div>
        <div class="summary-item">
          <span class="label">涨跌价</span>
          <span class="value" :class="pctClass(latestQuote.change_diff)">
            {{ formatSigned(latestQuote.change_diff) }}
          </span>
        </div>
        <div class="summary-item">
          <span class="label">日内涨幅（较开盘）</span>
          <span class="value" :class="pctClass(latestQuote.open_close_pct)">
            {{ formatPct(latestQuote.open_close_pct) }}
          </span>
        </div>
        <div class="summary-item">
          <span class="label">振幅</span>
          <span class="value">{{ formatRate(latestQuote.high_low_pct) }}</span>
        </div>
        <div class="summary-item highlight">
          <span class="label">最高价</span>
          <span class="value up">{{ formatNum(latestQuote.high_price) }}</span>
        </div>
        <div class="summary-item highlight">
          <span class="label">最高点时间</span>
          <span class="value up">{{ formatDateTime(latestQuote.high_time) }}</span>
        </div>
        <div class="summary-item highlight">
          <span class="label">最低价</span>
          <span class="value down">{{ formatNum(latestQuote.low_price) }}</span>
        </div>
        <div class="summary-item highlight">
          <span class="label">最低点时间</span>
          <span class="value down">{{ formatDateTime(latestQuote.low_time) }}</span>
        </div>
      </div>
    </div>

    <div v-else class="no-data">暂无数据，请先在面板页点击"刷新数据"</div>

    <!-- 当日走势图 -->
    <div class="intraday-section">
      <IntradayChart :minuteData="minuteData" :dailyQuote="intradayQuote" :date="intradayDate" />
    </div>

    <!-- K线图 -->
    <div class="chart-section">
      <h2>日K线图</h2>
      <div class="days-select">
        <label>显示天数：</label>
        <select v-model="days" @change="loadDaily">
          <option :value="7">7天</option>
          <option :value="30">30天</option>
          <option :value="90">90天</option>
          <option :value="180">180天</option>
          <option :value="365">1年</option>
        </select>
      </div>
      <KlineChart :data="dailyData" @date-click="onKlineDateClick" />
    </div>

    <!-- 两融余额（交易所官方披露） -->
    <div class="chart-section margin-section" v-if="margin">
      <h2>两融余额（融资融券）</h2>
      <template v-if="margin.available">
        <div class="margin-grid">
          <div class="margin-item">
            <span class="label">融资余额</span>
            <span class="value">{{ formatAmount(margin.rz, { unit: '亿' }) }}</span>
          </div>
          <div class="margin-item" v-if="margin.rq != null">
            <span class="label">融券余额</span>
            <span class="value">{{ formatAmount(margin.rq, { unit: '亿' }) }}</span>
          </div>
          <div class="margin-item">
            <span class="label">两融余额</span>
            <span class="value">{{ formatAmount(margin.total, { unit: '亿' }) }}</span>
          </div>
          <div class="margin-item">
            <span class="label">融资余额日变化</span>
            <span class="value" :class="pctClass(margin.chg_1d)">
              {{ formatAmount(margin.chg_1d, { unit: '亿', signed: true }) }}
            </span>
          </div>
        </div>
        <div class="margin-note">
          截至 {{ margin.date }} · 交易所 T+1 披露<span v-if="margin.message">
            · {{ margin.message }}</span
          >
        </div>
      </template>
      <div v-else class="margin-note">{{ margin.message || '暂不可用' }}</div>
    </div>

    <!-- AI 分析 -->
    <AiAnalysisPanel :stockId="stockId" />
  </div>

  <div v-else class="loading">加载中...</div>
</template>

<style scoped>
.detail-header {
  margin-bottom: var(--space-6);
}

.back-link {
  color: var(--accent);
  text-decoration: none;
  font-size: var(--fs-base);
}

.back-link:hover {
  text-decoration: underline;
}

.detail-header h1 {
  color: var(--text-primary);
  font-size: var(--fs-xl);
  margin-top: var(--space-2);
}

.quote-summary {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: var(--space-5);
  margin-bottom: var(--space-6);
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: var(--space-4);
}

.summary-item {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.summary-item.highlight {
  background: var(--surface-2);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
}

.summary-item .label {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.summary-item .value {
  color: var(--text-primary);
  font-size: var(--fs-md);
  font-weight: bold;
  font-variant-numeric: tabular-nums;
}

.no-data {
  text-align: center;
  color: var(--text-muted);
  padding: 60px;
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  margin-bottom: var(--space-6);
}

.intraday-section {
  margin-bottom: var(--space-6);
}

.chart-section {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: var(--space-5);
}

.chart-section h2 {
  color: var(--text-primary);
  font-size: var(--fs-md);
  margin-bottom: var(--space-3);
}

.days-select {
  margin-bottom: var(--space-4);
  color: var(--text-secondary);
}

.days-select select {
  background: var(--surface-input);
  color: var(--text-primary);
  border: 1px solid var(--border-strong);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-xs);
  margin-left: var(--space-2);
}

.loading {
  text-align: center;
  padding: 60px;
  color: var(--text-muted);
}

@media (max-width: 768px) {
  .summary-grid {
    grid-template-columns: repeat(2, 1fr);
  }

  .detail-header h1 {
    font-size: var(--fs-lg);
  }
}
.margin-section {
  margin-top: var(--space-4);
}
.margin-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 10px;
}
.margin-item {
  background: var(--surface-inset);
  border-radius: var(--radius-sm);
  padding: 10px var(--space-3);
}
.margin-item .label {
  display: block;
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-bottom: var(--space-1);
}
.margin-item .value {
  font-size: var(--fs-md);
  font-weight: bold;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.margin-note {
  margin-top: var(--space-2);
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
</style>
