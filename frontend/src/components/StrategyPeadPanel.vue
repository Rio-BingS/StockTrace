<script setup>
// L4 业绩超预期（PEAD）面板：业绩预告 / 正式财报双模式 + 质量滤网 + 按需 AI 公告拆解。
import { computed, onActivated, onMounted, onUnmounted, reactive, ref } from 'vue'
import MarketDataStatus from './MarketDataStatus.vue'
import { aiApi, strategyApi } from '../api/stocks.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { aiDisclaimer, aiErrorText, createAiTask } from '../utils/aiRequest.js'
import { aiJobPhaseText, runAiJob } from '../utils/aiJob.js'
import { fmtNum, fmtPct, fmtSignedPct, returnToneClass } from '../utils/strategyMacro.js'
import {
  PEAD_MODES,
  PEAD_SORT_OPTIONS,
  buildPeadQuery,
  flagBadgeClass,
  fmtRatio,
  fmtYiNullable,
  forecastTypeClass,
} from '../utils/strategyPead.js'

const loading = ref(false)
const error = ref('')
const data = ref(null)
const expandedCode = ref('')
let abortedOnDeactivate = false

const filters = reactive({
  mode: 'forecast',
  period: '',
  onlyPositive: true,
  minGrowth: 30,
  minRoe: 5,
  requirePositiveOcf: true,
  requireQoq: true,
  requireDeductedOk: false,
  excludeSt: true,
  sortBy: 'announce_date',
  search: '',
})

// 单股 AI 拆解状态（按 code 缓存本会话结果，切换报告期/模式时清空）
const aiState = reactive({
  runningCode: '',
  phaseText: '',
  results: {},
  errors: {},
})

const guard = createRequestGuard()
const aiTask = createAiTask()

async function load({ force = false, resetPeriod = false } = {}) {
  if (resetPeriod) filters.period = ''
  const req = guard.next()
  loading.value = true
  error.value = ''
  abortedOnDeactivate = false
  try {
    const params = buildPeadQuery(filters, { force })
    const res = await strategyApi.getPead(params, { signal: req.signal })
    if (!req.isLatest()) return
    data.value = res.data
    if (!filters.period && res.data?.period) {
      filters.period = res.data.period
    }
  } catch (e) {
    if (req.isLatest() && !isCanceled(e)) {
      error.value = errorMessage(e, '加载业绩超预期数据失败')
    }
  } finally {
    if (req.isLatest()) loading.value = false
  }
}

function switchMode(mode) {
  if (filters.mode === mode) return
  filters.mode = mode
  expandedCode.value = ''
  clearAiCache()
  load({ resetPeriod: true })
}

function onPeriodChange() {
  expandedCode.value = ''
  clearAiCache()
  load()
}

function relaxFilters() {
  filters.minGrowth = 0
  filters.minRoe = 0
  filters.requirePositiveOcf = false
  filters.requireDeductedOk = false
  filters.requireQoq = false
  filters.search = ''
  load()
}

function toggleExpand(code) {
  expandedCode.value = expandedCode.value === code ? '' : code
}

function clearAiCache() {
  aiTask.cancel()
  aiState.runningCode = ''
  aiState.phaseText = ''
  for (const k of Object.keys(aiState.results)) delete aiState.results[k]
  for (const k of Object.keys(aiState.errors)) delete aiState.errors[k]
}

async function runAiAnalyze(item) {
  if (!data.value?.period) return
  expandedCode.value = item.code
  const { signal, isCurrent } = aiTask.start()
  aiState.runningCode = item.code
  aiState.phaseText = '提交中...'
  delete aiState.errors[item.code]
  try {
    const payload = {
      code: item.code,
      period: data.value.period,
      mode: data.value.mode || filters.mode,
    }
    const res = await runAiJob(
      () => strategyApi.analyzePeadAsync(payload, { signal }),
      (jobId) => aiApi.aiJob(jobId, { signal }),
      {
        signal,
        onStatus(job) {
          if (isCurrent()) aiState.phaseText = aiJobPhaseText(job, 'AI 拆解中...')
        },
      },
    )
    if (!isCurrent()) return
    aiState.results[item.code] = {
      analysis: res?.analysis || '',
      disclaimer: aiDisclaimer(res),
      announceDate: res?.announce_date || item.announce_date,
    }
  } catch (e) {
    if (isCurrent() && !isCanceled(e)) {
      aiState.errors[item.code] = aiErrorText(e)
    }
  } finally {
    if (isCurrent()) {
      aiState.runningCode = ''
      aiState.phaseText = ''
    }
  }
}

const summary = computed(() => data.value?.summary || null)
const items = computed(() => data.value?.items || [])
const periodOptions = computed(() => data.value?.period_options || [])
const periodMismatch = computed(
  () =>
    data.value?.mode === 'forecast' &&
    data.value?.quality_available &&
    data.value?.quality_period &&
    data.value?.quality_period !== data.value?.period,
)

onMounted(() => load())
onActivated(() => {
  if (abortedOnDeactivate || !data.value) load()
})
onUnmounted(() => {
  abortedOnDeactivate = loading.value
  guard.abort()
  aiTask.cancel()
})
</script>

<template>
  <div class="pead-panel">
    <div class="toolbar">
      <div class="mode-group" role="group" aria-label="PEAD 筛选模式">
        <button
          v-for="m in PEAD_MODES"
          :key="m.key"
          type="button"
          class="mode-btn"
          :class="{ active: filters.mode === m.key }"
          :title="m.hint"
          :disabled="loading"
          @click="switchMode(m.key)"
        >
          {{ m.label }}
        </button>
      </div>
      <div class="toolbar-right">
        <label class="field-inline">
          <span>报告期</span>
          <select v-model="filters.period" :disabled="loading" @change="onPeriodChange">
            <option v-if="!periodOptions.length" value="">自动</option>
            <option v-for="opt in periodOptions" :key="opt.value" :value="opt.value">
              {{ opt.label }} ({{ opt.value }})
            </option>
          </select>
        </label>
        <button class="btn btn-sm" :disabled="loading" @click="load({ force: true })">
          {{ loading ? '加载中...' : '强制刷新' }}
        </button>
      </div>
    </div>

    <div class="filter-bar card">
      <div class="filter-row">
        <label class="field-inline">
          <span>最低净利增速 (%)</span>
          <input
            v-model.number="filters.minGrowth"
            type="number"
            min="0"
            max="1000"
            step="10"
            class="num-input"
            @keyup.enter="load()"
          />
        </label>
        <label class="field-inline">
          <span>最低 ROE (%)</span>
          <input
            v-model.number="filters.minRoe"
            type="number"
            min="-50"
            max="100"
            step="1"
            class="num-input"
            @keyup.enter="load()"
          />
        </label>
        <label class="field-inline">
          <span>排序</span>
          <select v-model="filters.sortBy" :disabled="loading" @change="load()">
            <option v-for="s in PEAD_SORT_OPTIONS" :key="s.key" :value="s.key">
              {{ s.label }}
            </option>
          </select>
        </label>
        <label class="field-inline search-field">
          <span>检索</span>
          <input
            v-model="filters.search"
            type="text"
            placeholder="代码 / 简称 / 行业"
            @keyup.enter="load()"
          />
        </label>
        <button class="btn btn-sm btn-primary" :disabled="loading" @click="load()">筛选</button>
      </div>

      <div class="check-row">
        <label v-if="filters.mode === 'forecast'" class="check-item">
          <input v-model="filters.onlyPositive" type="checkbox" @change="load()" />
          <span>仅正向预告（预增/略增/扭亏/续盈）</span>
        </label>
        <label class="check-item">
          <input v-model="filters.requirePositiveOcf" type="checkbox" @change="load()" />
          <span>每股经营现金流 &gt; 0</span>
        </label>
        <label v-if="filters.mode === 'forecast'" class="check-item">
          <input v-model="filters.requireDeductedOk" type="checkbox" @change="load()" />
          <span>剔除扣非为负/大幅背离</span>
        </label>
        <label v-if="filters.mode === 'report'" class="check-item">
          <input v-model="filters.requireQoq" type="checkbox" @change="load()" />
          <span>净利季度环比 &gt; 0（同环比双增）</span>
        </label>
        <label class="check-item">
          <input v-model="filters.excludeSt" type="checkbox" @change="load()" />
          <span>剔除 ST / 退市风险</span>
        </label>
      </div>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>
    <MarketDataStatus
      :meta="data?.meta"
      fallback="业绩超预期筛选用于财报季排雷与候选初筛，请结合公告原文与估值复核。"
    />

    <div v-if="periodMismatch" class="callout">
      <b>跨期质量底表提示：</b>
      当前展示 <b>{{ data.period_label }}</b> 业绩预告，因同报告期正式财报尚未披露，ROE / 经营现金流
      / 毛利率自动引用最近一期正式财报（<b>{{ data.quality_period_label }}</b
      >）作为质量滤网底表，不做时间穿越拼接。
    </div>

    <div v-if="data" class="kpi-grid">
      <div class="kpi-card">
        <label>当前报告期</label>
        <b>{{ data.period_label || '-' }}</b>
        <small> 质量底表：{{ data.quality_period_label || '暂不可用' }} </small>
      </div>
      <div class="kpi-card">
        <label>原始披露家数</label>
        <b>{{ summary?.total_raw ?? '-' }}</b>
        <small>最新公告日：{{ summary?.latest_announce_date || '-' }}</small>
      </div>
      <div class="kpi-card">
        <label>{{ data.mode === 'forecast' ? '正向预告家数' : '净利正增长家数' }}</label>
        <b>{{ summary?.positive_count ?? '-' }}</b>
        <small>已按股票代码合并多指标预告</small>
      </div>
      <div class="kpi-card">
        <label>通过质量滤网</label>
        <b>{{ summary?.matched_count ?? '-' }}</b>
        <small>
          展示前 {{ summary?.returned_count ?? 0 }} 只 · 按
          {{ PEAD_SORT_OPTIONS.find((s) => s.key === filters.sortBy)?.label }}
        </small>
      </div>
    </div>

    <section v-if="data && !data.available" class="card empty-card">
      <p>{{ data.message || '当前报告期暂无可用数据，请切换其他报告期。' }}</p>
    </section>

    <section v-else-if="data" class="card">
      <div class="card-head">
        <div>
          <h2>
            {{ data.mode === 'forecast' ? '业绩预告 + 质量候选池' : '正式财报高增 + 质量候选池' }}
          </h2>
          <p class="card-sub">
            公告日期严格取自交易所/东财披露日；点击「拆解」可展开公告原文并按需触发 AI
            核验主业成色（需已在设置页配置 AI 服务商）。
          </p>
        </div>
      </div>

      <div v-if="!items.length" class="empty-inline">
        当前过滤条件下无命中标的（原始共 {{ summary?.total_raw ?? 0 }} 家）。
        <button type="button" class="link-btn" @click="relaxFilters">一键放宽滤网</button>
      </div>

      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>股票</th>
              <th>公告日期</th>
              <th>类型</th>
              <th>归母净利增速</th>
              <th v-if="data.mode === 'forecast'">扣非增速</th>
              <th v-else>季度环比</th>
              <th>营收同比</th>
              <th>ROE</th>
              <th>每股现金流 (现金/EPS)</th>
              <th>毛利率</th>
              <th>排雷标记</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="item in items" :key="item.code">
              <tr :class="{ expanded: expandedCode === item.code }">
                <td class="name">
                  <div class="stock-cell">
                    <span class="stock-title">
                      {{ item.name || item.code }}
                      <small>{{ item.code }}</small>
                    </span>
                    <span class="stock-meta">
                      <span v-if="item.industry">{{ item.industry }}</span>
                      <router-link
                        v-if="item.in_watchlist && item.stock_id"
                        :to="`/stock/${item.stock_id}`"
                        class="watch-badge"
                      >
                        已在自选
                      </router-link>
                    </span>
                  </div>
                </td>
                <td class="muted">{{ item.announce_date || '-' }}</td>
                <td>
                  <span class="pill" :class="forecastTypeClass(item.forecast_type)">
                    {{ item.forecast_type || '-' }}
                  </span>
                </td>
                <td :class="returnToneClass(item.profit_change_pct)">
                  {{ fmtSignedPct(item.profit_change_pct, 1) }}
                </td>
                <td
                  v-if="data.mode === 'forecast'"
                  :class="returnToneClass(item.deducted_change_pct)"
                >
                  {{ fmtSignedPct(item.deducted_change_pct, 1) }}
                </td>
                <td v-else :class="returnToneClass(item.profit_qoq)">
                  {{ fmtSignedPct(item.profit_qoq, 1) }}
                </td>
                <td :class="returnToneClass(item.revenue_yoy)">
                  {{ fmtSignedPct(item.revenue_yoy, 1) }}
                </td>
                <td>{{ fmtPct(item.roe, 1) }}</td>
                <td>
                  <span>{{ fmtNum(item.ocf_per_share, 2) }}</span>
                  <small v-if="item.cash_profit_ratio != null" class="muted">
                    ({{ fmtRatio(item.cash_profit_ratio, 2) }})
                  </small>
                </td>
                <td>{{ fmtPct(item.gross_margin, 1) }}</td>
                <td class="flags-cell">
                  <span
                    v-for="f in item.flags"
                    :key="f.code"
                    class="flag-pill"
                    :class="flagBadgeClass(f.level)"
                  >
                    {{ f.label }}
                  </span>
                  <span v-if="!item.flags?.length" class="muted">-</span>
                </td>
                <td>
                  <button type="button" class="btn btn-xs" @click="toggleExpand(item.code)">
                    {{ expandedCode === item.code ? '收起' : '拆解' }}
                  </button>
                </td>
              </tr>

              <tr v-if="expandedCode === item.code" class="detail-row">
                <td colspan="11">
                  <div class="detail-box">
                    <div class="detail-grid">
                      <div>
                        <h4>公告摘要与业绩变动原因</h4>
                        <p v-if="item.summary_text" class="ann-text">
                          <b>变动摘要：</b>{{ item.summary_text }}
                        </p>
                        <p v-if="item.reason_text" class="ann-text">
                          <b>变动原因：</b>{{ item.reason_text }}
                        </p>
                        <p v-if="!item.summary_text && !item.reason_text" class="muted">
                          当前条目为正式财报汇总或公告未提供文字变动原因，AI
                          将基于已披露财务指标进行质量核验。
                        </p>
                        <div class="fact-line">
                          <span>预测/当期净利：{{ fmtYiNullable(item.forecast_profit_yi) }}</span>
                          <span v-if="item.last_year_profit_yi != null">
                            上年同期：{{ fmtYiNullable(item.last_year_profit_yi) }}
                          </span>
                          <span>EPS：{{ fmtNum(item.eps, 3) }}</span>
                          <span v-if="item.metrics_reported?.length">
                            已披露指标：{{ item.metrics_reported.join(' / ') }}
                          </span>
                        </div>
                      </div>

                      <div class="ai-box">
                        <div class="ai-head">
                          <h4>AI 业绩含金量拆解</h4>
                          <button
                            type="button"
                            class="btn btn-sm btn-primary"
                            :disabled="aiState.runningCode === item.code"
                            @click="runAiAnalyze(item)"
                          >
                            {{
                              aiState.runningCode === item.code
                                ? aiState.phaseText || 'AI 拆解中...'
                                : aiState.results[item.code]
                                  ? '重新拆解'
                                  : 'AI 拆解含金量'
                            }}
                          </button>
                        </div>

                        <div v-if="aiState.errors[item.code]" class="error-box">
                          {{ aiState.errors[item.code] }}
                        </div>

                        <div v-if="aiState.results[item.code]" class="ai-result">
                          <pre class="ai-text">{{ aiState.results[item.code].analysis }}</pre>
                          <p class="ai-disclaimer">{{ aiState.results[item.code].disclaimer }}</p>
                        </div>
                        <p v-else-if="aiState.runningCode !== item.code" class="muted">
                          点击按钮后，后端将仅使用真实披露数据与公告原文调用已配置的 AI
                          服务商，排查主业增速、一次性损益与现金流背离风险（不构成投资建议）。
                        </p>
                      </div>
                    </div>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.pead-panel {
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
.mode-group {
  display: inline-flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.mode-btn {
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--surface-1);
  color: var(--text-secondary);
  font-size: var(--fs-xs);
  cursor: pointer;
}
.mode-btn:hover {
  background: var(--surface-2);
  color: var(--text-primary);
}
.mode-btn.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--text-primary);
  font-weight: 600;
}
.toolbar-right {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.filter-bar {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.filter-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}
.check-row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding-top: var(--space-2);
  border-top: 1px solid var(--border-subtle);
}
.field-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-xs);
  color: var(--text-secondary);
}
.field-inline input,
.field-inline select {
  background: var(--surface-inset);
  border: 1px solid var(--border-strong);
  color: var(--text-primary);
  border-radius: var(--radius-xs);
  padding: 5px 8px;
  font-size: var(--fs-xs);
}
.num-input {
  width: 72px;
}
.search-field input {
  width: 150px;
}
.check-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: var(--fs-xs);
  color: var(--text-secondary);
  cursor: pointer;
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
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-3);
}
.kpi-card {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.kpi-card label {
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
.kpi-card b {
  font-size: var(--fs-lg);
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}
.kpi-card small {
  font-size: 11px;
  color: var(--text-muted);
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: var(--space-3);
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
.empty-card,
.empty-inline {
  font-size: var(--fs-xs);
  color: var(--text-muted);
  padding: var(--space-4);
  text-align: center;
}
.link-btn {
  background: none;
  border: none;
  color: var(--accent);
  cursor: pointer;
  font-size: var(--fs-xs);
  text-decoration: underline;
  margin-left: 6px;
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
th:nth-child(1),
td:nth-child(1),
th:nth-child(2),
td:nth-child(2),
th:nth-child(3),
td:nth-child(3),
th:nth-child(10),
td:nth-child(10) {
  text-align: left;
}
.stock-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.stock-title {
  color: var(--text-primary);
  font-weight: 500;
}
.stock-title small {
  color: var(--text-muted);
  margin-left: 4px;
  font-weight: 400;
}
.stock-meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 11px;
  color: var(--text-muted);
}
.watch-badge {
  color: var(--accent);
  text-decoration: none;
  background: var(--accent-soft);
  padding: 0 5px;
  border-radius: var(--radius-xs);
}
.pill,
.flag-pill {
  display: inline-block;
  font-size: 11px;
  padding: 1px 7px;
  border-radius: var(--radius-pill);
  border: 1px solid transparent;
}
.tone-up {
  background: var(--up-bg);
  color: var(--up);
}
.tone-down {
  background: var(--down-bg);
  color: var(--down);
}
.tone-info {
  background: var(--accent-soft);
  color: var(--text-primary);
}
.tone-neutral {
  background: var(--surface-inset);
  color: var(--text-secondary);
}
.flags-cell {
  white-space: normal;
  min-width: 110px;
}
.flag-pill {
  margin-right: 4px;
  margin-bottom: 2px;
}
.flag-danger {
  background: var(--danger-bg);
  color: var(--danger);
}
.flag-warn {
  background: var(--surface-inset);
  border-color: var(--warn);
  color: var(--warn);
}
.flag-ok {
  background: var(--surface-inset);
  border-color: var(--border-strong);
  color: var(--text-secondary);
}
.flag-neutral {
  background: var(--surface-inset);
  color: var(--text-muted);
}
.muted {
  color: var(--text-muted);
}
tr.expanded {
  background: var(--surface-2);
}
.detail-row td {
  text-align: left;
  white-space: normal;
  background: var(--surface-inset);
  padding: var(--space-3);
}
.detail-grid {
  display: grid;
  grid-template-columns: 1.1fr 1fr;
  gap: var(--space-4);
}
.detail-box h4 {
  font-size: var(--fs-sm);
  color: var(--text-primary);
  margin-bottom: var(--space-2);
}
.ann-text {
  font-size: var(--fs-xs);
  color: var(--text-secondary);
  line-height: 1.65;
  margin-bottom: var(--space-2);
}
.ann-text b {
  color: var(--text-primary);
}
.fact-line {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  font-size: 11px;
  color: var(--text-muted);
  margin-top: var(--space-2);
}
.ai-box {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  padding: var(--space-3);
}
.ai-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: var(--space-2);
  margin-bottom: var(--space-2);
}
.ai-head h4 {
  margin-bottom: 0;
}
.ai-result {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}
.ai-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: var(--fs-xs);
  color: var(--text-primary);
  line-height: 1.7;
}
.ai-disclaimer {
  font-size: 11px;
  color: var(--text-muted);
  border-top: 1px solid var(--border-subtle);
  padding-top: var(--space-2);
}
@media (max-width: 1100px) {
  .kpi-grid {
    grid-template-columns: repeat(2, 1fr);
  }
  .detail-grid {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 640px) {
  .kpi-grid {
    grid-template-columns: 1fr;
  }
}
</style>
