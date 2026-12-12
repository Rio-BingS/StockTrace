<script setup>
// 探测器一级页面：信号列表（可按严重程度筛选）+ 信号详情（维度曲线）+ 板块微变热力图。
// 数据来自本站日度扫描（每交易日 17:15 自动执行），页面只读，不触发扫描。
import { computed, reactive, ref, onMounted, onUnmounted } from 'vue'
import MarketDataStatus from '../components/MarketDataStatus.vue'
import DetectorSignalDetail from '../components/DetectorSignalDetail.vue'
import DetectorHeatmap from '../components/DetectorHeatmap.vue'
import { detectorApi } from '../api/stocks.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import { onActivateKey } from '../utils/a11y.js'
import { toastError } from '../stores/feedback.js'
import { SEVERITY_LABEL, STATUS_LABEL } from '../constants/labels.js'
import {
  baseText,
  fmtChanges,
  fmtRate,
  runReviewCells,
  TUNE_SOURCE_LABEL,
} from '../utils/detectorReview.js'
import {
  dimScopeText,
  dimThresholdText,
  disabledText,
  voteRuleText,
} from '../utils/detectorDims.js'

const loading = ref(false),
  error = ref('')
const data = ref(null)

// ── 信号筛选 ────────────────────────────────
// 筛选维度与后端 detector/signals 的查询参数一一对应；'' 表示不过滤
const filters = reactive({ severity: '', direction: '', target_kind: '' })
const page = ref(1)
const loadingSignals = ref(false),
  signalsError = ref('')

// 严重程度分级与后端 signals._severity 的三档一致
const SEVERITY_OPTIONS = [
  ['', '全部程度'],
  ['high', '高'],
  ['medium', '中'],
  ['low', '低'],
]
const DIRECTION_OPTIONS = [
  ['', '全部方向'],
  ['up', '向上'],
  ['down', '向下'],
]
const KIND_OPTIONS = [
  ['', '全部对象'],
  ['index', '指数'],
  ['stock', '自选股'],
  ['industry', '行业'],
  ['concept', '概念'],
]

// ── 热力图 ────────────────────────────────
const board = ref('industry')
const heatmap = ref(null)
const heatmapLoading = ref(false),
  heatmapError = ref('')

// ── 维度与迭代状态（默认收起：给想核实「参数怎么来的」的人看） ──
const config = ref(null)
const showConfig = ref(false)
const configLoading = ref(false)

const selectedSignalId = ref(null)

// 最近一次扫描的复盘四件套；旧记录缺字段时显示「-」
const latestReview = computed(() => runReviewCells(data.value?.latest_run))

async function load() {
  loading.value = true
  error.value = ''
  try {
    await Promise.all([loadSignals(), loadHeatmap()])
  } finally {
    loading.value = false
  }
}

// 连续切换筛选/翻页/板块时取消旧请求、丢弃晚到的旧响应（FEF-06）
const signalsGuard = createRequestGuard()
const heatmapGuard = createRequestGuard()

async function loadSignals() {
  const req = signalsGuard.next()
  loadingSignals.value = true
  signalsError.value = ''
  try {
    const params = { page: page.value }
    for (const key of Object.keys(filters)) {
      if (filters[key]) params[key] = filters[key]
    }
    const res = await detectorApi.getSignals(params, { signal: req.signal })
    if (req.isLatest()) data.value = res.data
  } catch (e) {
    if (req.isLatest() && !isCanceled(e)) signalsError.value = errorMessage(e, '加载信号列表失败')
  } finally {
    if (req.isLatest()) loadingSignals.value = false
  }
}

function setFilter(key, value) {
  if (filters[key] === value) return
  filters[key] = value
  page.value = 1
  loadSignals()
}

function setPage(delta) {
  const total = data.value?.pagination?.total_pages || 1
  const next = Math.min(Math.max(1, page.value + delta), total)
  if (next === page.value) return
  page.value = next
  loadSignals()
}

async function loadHeatmap() {
  const req = heatmapGuard.next()
  heatmapLoading.value = true
  heatmapError.value = ''
  try {
    const res = await detectorApi.getHeatmap({ board: board.value }, { signal: req.signal })
    if (req.isLatest()) heatmap.value = res.data
  } catch (e) {
    if (req.isLatest() && !isCanceled(e)) heatmapError.value = errorMessage(e, '加载热力图失败')
  } finally {
    if (req.isLatest()) heatmapLoading.value = false
  }
}

function setBoard(value) {
  if (board.value === value) return
  board.value = value
  loadHeatmap()
}

async function toggleConfig() {
  showConfig.value = !showConfig.value
  if (showConfig.value && !config.value) {
    configLoading.value = true
    try {
      config.value = (await detectorApi.getConfig()).data
    } catch (e) {
      // 失败时收起面板并提示，下次点击可重试（FEF-07）
      showConfig.value = false
      toastError(errorMessage(e, '加载维度配置失败'))
    } finally {
      configLoading.value = false
    }
  }
}

function toggleDetail(id) {
  // 同一行再点一次收起；换行只保留一个展开详情，避免页面过长
  selectedSignalId.value = selectedSignalId.value === id ? null : id
}

function dirClass(direction) {
  return direction === 'up' ? 'up' : direction === 'down' ? 'down' : ''
}
function dirText(direction) {
  return direction === 'up' ? '↑ 向上' : direction === 'down' ? '↓ 向下' : '—'
}

onMounted(load)
onUnmounted(() => {
  signalsGuard.abort()
  heatmapGuard.abort()
})
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <div class="title-line">
          <h1 class="page-title">探测器</h1>
          <span v-if="data?.trade_date" class="date-chip">扫描日 {{ data.trade_date }}</span>
        </div>
        <p class="page-sub">
          成交量平稳时监测量价、资金与结构的渐进微变，捕捉进入新阶段的早期迹象（每交易日 17:15
          自动扫描）
        </p>
      </div>
      <button class="btn btn-primary" @click="load" :disabled="loading">
        {{ loading ? '加载中...' : '刷新' }}
      </button>
    </div>

    <div v-if="error" class="error-box">{{ error }}</div>
    <MarketDataStatus :meta="data?.meta" fallback="探测器信号为盘面形态识别，非买卖建议。" />

    <!-- 最近一次扫描摘要：让「信号有多少、回看表现如何」一眼可见 -->
    <div v-if="data?.latest_run" class="run-grid">
      <div>
        <label>扫描对象</label><b>{{ data.latest_run.targets_scanned }}</b>
      </div>
      <div>
        <label>平静对象</label><b>{{ data.latest_run.calm_count }}</b>
      </div>
      <div>
        <label>观察中(周期1)</label><b>{{ data.latest_run.signals_new }}</b>
      </div>
      <div>
        <label>维持中(周期≥2)</label><b class="hl">{{ data.latest_run.signals_sustained }}</b>
      </div>
      <!-- 命中率必须和基线一起看（#7）：零假设下绝对命中率本身就有约 20% -->
      <div :title="'本次回看 ' + latestReview.reviewed + ' 条维持信号'">
        <label>5日回看命中</label><b>{{ latestReview.hit }}</b>
      </div>
      <div title="同标的历史任意起点按同规则的兑现率">
        <label>基线</label><b>{{ latestReview.baseline }}</b>
      </div>
      <div title="命中率 − 基线（百分点）">
        <label>超额</label><b :class="latestReview.excessClass">{{ latestReview.excess }}</b>
      </div>
      <div title="同日同方向同类对象（板块/指数/自选股）的信号计为一个样本">
        <label>独立样本</label><b>{{ latestReview.samples }}</b>
      </div>
    </div>
    <div v-else-if="data && !loadingSignals" class="empty-hint">
      {{
        data.meta?.message ||
        '暂无扫描结果：探测器每交易日 17:15 自动运行，也可在服务器执行 python manage.py run_detector_scan 手动触发。'
      }}
    </div>

    <!-- 信号列表 -->
    <section class="card">
      <div class="card-head">
        <h2>信号列表</h2>
        <div class="filter-groups">
          <div class="chips">
            <button
              v-for="[value, label] in SEVERITY_OPTIONS"
              :key="'s' + value"
              class="chip"
              :class="{ active: filters.severity === value }"
              :aria-pressed="filters.severity === value ? 'true' : 'false'"
              @click="setFilter('severity', value)"
            >
              {{ label }}
            </button>
          </div>
          <div class="chips">
            <button
              v-for="[value, label] in DIRECTION_OPTIONS"
              :key="'d' + value"
              class="chip"
              :class="{ active: filters.direction === value }"
              :aria-pressed="filters.direction === value ? 'true' : 'false'"
              @click="setFilter('direction', value)"
            >
              {{ label }}
            </button>
          </div>
          <div class="chips">
            <button
              v-for="[value, label] in KIND_OPTIONS"
              :key="'k' + value"
              class="chip"
              :class="{ active: filters.target_kind === value }"
              :aria-pressed="filters.target_kind === value ? 'true' : 'false'"
              @click="setFilter('target_kind', value)"
            >
              {{ label }}
            </button>
          </div>
        </div>
      </div>

      <div v-if="signalsError" class="error-box">{{ signalsError }}</div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>方向</th>
              <th>对象</th>
              <th>名称</th>
              <th>信号日</th>
              <th>强度</th>
              <th>周期</th>
              <th>严重程度</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in data?.items || []"
              :key="row.id"
              :class="{ selected: selectedSignalId === row.id }"
              tabindex="0"
              :aria-expanded="selectedSignalId === row.id ? 'true' : 'false'"
              @click="toggleDetail(row.id)"
              @keydown="onActivateKey($event, () => toggleDetail(row.id))"
            >
              <td :class="dirClass(row.direction)">{{ dirText(row.direction) }}</td>
              <td>{{ row.target_kind_display }}</td>
              <td class="name">
                {{ row.target_name }} <small>{{ row.target_code }}</small>
              </td>
              <td>{{ row.trade_date }}</td>
              <td :class="dirClass(row.direction)">{{ row.score?.toFixed?.(0) ?? row.score }}</td>
              <td>{{ row.cycles }}</td>
              <td>
                <span class="sev" :class="row.severity">{{ SEVERITY_LABEL[row.severity] }}</span>
              </td>
              <td>
                <span class="status" :class="row.status">{{
                  STATUS_LABEL[row.status] || row.status
                }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <div
          v-if="!loadingSignals && !signalsError && !(data?.items || []).length"
          class="empty-state"
        >
          {{
            data?.trade_date
              ? '当前筛选条件下无信号：平静对象须至少 2 个微变维度同向且维持 2 个周期以上才会出现在这里。'
              : '暂无信号数据'
          }}
        </div>
      </div>
      <div v-if="(data?.pagination?.total_pages || 1) > 1" class="pager">
        <button class="btn btn-sm" @click="setPage(-1)" :disabled="page <= 1">上一页</button>
        <span
          >{{ data.pagination.page }} / {{ data.pagination.total_pages }}（共
          {{ data.pagination.total }} 条）</span
        >
        <button
          class="btn btn-sm"
          @click="setPage(1)"
          :disabled="page >= data.pagination.total_pages"
        >
          下一页
        </button>
      </div>
      <p class="hint">点击任意一行查看各微变维度的曲线明细</p>
    </section>

    <!-- 信号详情（维度曲线） -->
    <DetectorSignalDetail v-if="selectedSignalId" :signal-id="selectedSignalId" />

    <!-- 板块微变热力图 -->
    <section class="card">
      <div class="card-head">
        <h2>板块微变热力图</h2>
        <div class="chips">
          <button
            class="chip"
            :class="{ active: board === 'industry' }"
            @click="setBoard('industry')"
          >
            行业
          </button>
          <button
            class="chip"
            :class="{ active: board === 'concept' }"
            @click="setBoard('concept')"
          >
            概念
          </button>
        </div>
      </div>
      <div v-if="heatmapError" class="error-box">{{ heatmapError }}</div>
      <p v-if="heatmap?.meta?.message" class="hint warn-hint">{{ heatmap.meta.message }}</p>
      <div v-if="heatmapLoading" class="empty-state">加载中...</div>
      <DetectorHeatmap
        v-else-if="heatmap?.rows?.length"
        :dims="heatmap.dims"
        :rows="heatmap.rows"
      />
      <div v-else-if="!heatmapError" class="empty-state">
        暂无板块微变矩阵（板块快照积累后自动出现）
      </div>
      <p class="hint">红=向上微变，绿=向下微变，灰=该维度数据不可用；仅展示通过平静判定的板块。</p>
    </section>

    <!-- 维度与迭代状态：透明化「权重/阈值从哪来、被自动调成了什么样」 -->
    <section class="card">
      <div class="card-head">
        <h2>维度与迭代状态</h2>
        <button class="btn btn-sm" @click="toggleConfig">
          {{ showConfig ? '收起' : configLoading ? '加载中...' : '展开' }}
        </button>
      </div>
      <template v-if="showConfig && config">
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>维度</th>
                <th>适用对象</th>
                <th>权重</th>
                <th>投票门槛</th>
                <th>噪声分位</th>
                <th>状态</th>
                <th>口径说明</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="dim in config.dims" :key="dim.key">
                <td class="name">{{ dim.name }}</td>
                <td>{{ dimScopeText(dim) }}</td>
                <td>{{ dim.weight?.toFixed?.(2) }}</td>
                <td>{{ dimThresholdText(dim) }}</td>
                <td>{{ dim.params?.noise_pct ?? '-' }}</td>
                <td>
                  <span v-if="dim.enabled" class="status active">启用</span>
                  <span v-else class="status missed" :title="dim.disabled_reason">{{
                    disabledText(dim)
                  }}</span>
                </td>
                <td class="note-cell">{{ dim.note }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="voteRuleText(config.vote_rules)" class="hint">
          投票规则：{{ voteRuleText(config.vote_rules) }}
        </p>
        <p class="hint">
          回看规则：每交易日回看
          {{ config.review_rules.lookback_days }}
          个交易日前的维持信号，后续交易日凑齐才判定。基期：指数/自选股为{{
            baseText(config.review_rules.base, 'stock')
          }}，板块（快照没有开盘价）为{{ baseText(config.review_rules.base, 'industry') }}、
          因此板块晚一个交易日判定。其后 {{ config.review_rules.lookback_days }} 个收盘内先达到
          {{ config.review_rules.hit_sigma_k }}×σ20×√{{
            config.review_rules.lookback_days
          }}
          且不利波动未先触及同等幅度记为兑现（σ 不可得时按 σ={{ config.review_rules.hit_pct }}%）；
          同时记录相对沪深300 的 {{ config.review_rules.lookback_days }} 日超额收益。
          命中率与同标的历史基线比较，同日同类信号按一个独立样本计。
        </p>
        <p class="hint">
          <template v-if="config.review_rules.auto_tune">
            自动调参已开启：近 {{ config.review_rules.tune_window_days }} 天累计的独立样本不少于
            {{ config.review_rules.min_samples }} 个、且命中率显著（后验概率 ≥
            {{
              fmtRate(config.review_rules.confidence)
            }}）跑赢/跑输基线时，按收缩后的超额有界调整权重（[{{
              config.review_rules.weight_bounds[0]
            }}, {{ config.review_rules.weight_bounds[1] }}]）与噪声闸门分位。
          </template>
          <template v-else>
            自动调参已关闭（默认）：维度参数固定，复盘只统计；显著的结论记为「演练」流水供人工判断。
          </template>
          口径于 v{{ config.review_rules.version }} 调整（阈值 ×√5、板块改 T+1
          收盘基期），此前的命中率与之后不可直接比较。
        </p>
        <div v-if="config.runs.length" class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>扫描日</th>
                <th>状态</th>
                <th>扫描/平静</th>
                <th>新增/维持</th>
                <th>回看</th>
                <th>命中</th>
                <th>基线</th>
                <th>超额</th>
                <th>独立样本</th>
                <th>备注</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in config.runs" :key="run.trade_date">
                <td>{{ run.trade_date }}</td>
                <td>
                  <span class="status" :class="run.status === 'ok' ? 'active' : 'missed'">{{
                    run.status
                  }}</span>
                </td>
                <td>{{ run.targets_scanned }} / {{ run.calm_count }}</td>
                <td>{{ run.signals_new }} / {{ run.signals_sustained }}</td>
                <td>{{ run.reviewed_count }}</td>
                <td>{{ runReviewCells(run).hit }}</td>
                <td>{{ runReviewCells(run).baseline }}</td>
                <td :class="runReviewCells(run).excessClass">{{ runReviewCells(run).excess }}</td>
                <td>{{ runReviewCells(run).samples }}</td>
                <td class="note-cell">{{ run.message || '-' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <!-- 调参流水（#16）：独立表永久保留，不随扫描记录清理 -->
        <div v-if="config.tune_log?.length" class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>扫描日</th>
                <th>维度</th>
                <th>状态</th>
                <th>参数变更</th>
                <th>依据</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(log, i) in config.tune_log" :key="log.trade_date + log.dim_key + i">
                <td>{{ log.trade_date }}</td>
                <td>{{ log.dim_key }}</td>
                <td>
                  <span class="status" :class="log.applied ? 'active' : 'watching'">{{
                    TUNE_SOURCE_LABEL[log.source] || log.source
                  }}</span>
                </td>
                <td>{{ fmtChanges(log.changes) }}</td>
                <td class="note-cell">{{ log.reason || '-' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </template>
      <p v-else-if="!showConfig" class="hint">
        委比挂单、板块内分化两个维度因无数据源暂未启用，量价相关性为离线回测未证明有效的候选维度、
        默认停用（原因与口径见展开后的说明）。
      </p>
    </section>
  </div>
</template>

<style scoped>
.page {
  color: var(--text-secondary);
}
.page-header p {
  margin: var(--space-1) 0 0;
  color: var(--text-muted);
  font-size: var(--fs-sm);
}
.title-line {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}
.title-line .date-chip {
  color: var(--accent);
  background: var(--accent-soft);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 3px 7px;
  font-size: var(--fs-xs);
}
.error-box {
  background: var(--danger-bg);
  color: var(--danger);
  padding: var(--space-3);
  border-radius: var(--radius-sm);
  margin-bottom: var(--space-3);
}

.run-grid {
  display: grid;
  grid-template-columns: repeat(8, 1fr);
  gap: var(--space-2);
  margin: var(--space-3) 0;
}
.run-grid > div {
  background: var(--surface-inset);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  padding: var(--space-3);
}
.run-grid label {
  display: block;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
.run-grid b {
  display: block;
  margin-top: var(--space-1);
  font-size: var(--fs-md);
  font-variant-numeric: tabular-nums;
}
.run-grid b.hl {
  color: var(--warn);
}

/* 卡片容器用全局 .card，这里只管间距 */
.card {
  margin-bottom: var(--space-3);
}
.card-head {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: var(--space-3);
}
.card-head h2 {
  margin: 0;
  font-size: var(--fs-md);
  color: var(--text-primary);
}
.filter-groups {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}
.chips {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-1);
}

.table-wrap {
  overflow: auto;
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
}
th:nth-child(-n + 3),
td:nth-child(-n + 3) {
  text-align: left;
}
tbody tr {
  cursor: pointer;
}
tbody tr:hover,
tbody tr.selected {
  background: var(--surface-2);
}
.name {
  color: var(--text-primary);
}
.name small {
  color: var(--text-muted);
  font-size: var(--fs-xs);
  margin-left: var(--space-1);
}
.up {
  color: var(--up);
}
.down {
  color: var(--down);
}
.sev,
.status {
  border-radius: var(--radius-xs);
  padding: 2px 7px;
  font-size: var(--fs-xs);
}
.sev.high {
  color: var(--danger);
  background: var(--danger-bg);
}
.sev.medium {
  color: var(--warn);
  background: rgba(255, 189, 107, 0.14);
}
.sev.low {
  color: var(--text-muted);
  background: var(--surface-inset);
}
.status.active {
  color: var(--ok);
  background: var(--ok-bg);
}
.status.watching {
  color: var(--text-muted);
  background: var(--surface-inset);
}
.status.confirmed {
  color: var(--accent);
  background: var(--accent-soft);
}
.status.missed {
  color: var(--danger);
  background: var(--danger-bg);
}
.status.expired {
  color: var(--text-muted);
  background: var(--surface-inset);
}
.empty-hint {
  background: var(--surface-1);
  border: 1px dashed var(--border-strong);
  color: var(--text-muted);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  margin-bottom: var(--space-3);
  font-size: var(--fs-sm);
  line-height: 1.6;
}
.pager {
  display: flex;
  gap: var(--space-3);
  align-items: center;
  justify-content: center;
  margin-top: var(--space-3);
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
.pager button:disabled {
  opacity: 0.4;
  cursor: default;
}
.hint {
  margin: var(--space-2) 0 0;
  color: var(--text-muted);
  font-size: var(--fs-xs);
  line-height: 1.6;
}
.warn-hint {
  color: var(--warn);
}
.note-cell {
  white-space: normal;
  text-align: left;
  color: var(--text-muted);
  max-width: 420px;
}

@media (max-width: 1280px) {
  .run-grid {
    grid-template-columns: repeat(4, 1fr);
  }
}
@media (max-width: 1000px) {
  .run-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
