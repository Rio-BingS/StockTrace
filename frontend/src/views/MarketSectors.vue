<script setup>
import { computed, onActivated, onDeactivated, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import MarketSubNav from '../components/MarketSubNav.vue'
import MarketDataStatus from '../components/MarketDataStatus.vue'
import PeriodPicker from '../components/PeriodPicker.vue'
import SectorFlowStage from '../components/SectorFlowStage.vue'
import SectorInsights from '../components/SectorInsights.vue'
import { marketApi } from '../api/stocks.js'
import { formatDateTime, formatPct, formatRate, pctClass } from '../utils/format.js'
import { formatAmount } from '../utils/marketFormat.js'
import { signedAmount } from '../utils/sectorFlow.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import { ariaSort } from '../utils/a11y.js'
import { parseSectorsQuery } from '../utils/routeQuery.js'
import { useRouteQuery } from '../composables/useRouteQuery.js'

// 显式组件名：App.vue 的 KeepAlive include 按它匹配，不依赖文件名推断（FEF-15）
defineOptions({ name: 'MarketSectors' })

const route = useRoute()
const router = useRouter()
const loading = ref(false)
const error = ref('')
const data = ref(null)
const initial = parseSectorsQuery(route.query)
const board = ref(initial.board)
const period = ref(initial.period)
const q = ref(initial.q)
const sort = ref(initial.sort)
const order = ref(initial.order)
const page = ref(initial.page)

// 缓存页被前进/后退或站内链接改了 query 时，按新参数重新加载（FEF-15）
useRouteQuery('MarketSectors', { board, period, q, sort, order, page }, parseSectorsQuery, () =>
  load(),
)

const items = computed(() => data.value?.items || [])
const summary = computed(() => data.value?.summary || {})
const pagination = computed(
  () =>
    data.value?.pagination || {
      page: 1,
      total_pages: 1,
      total: 0,
    },
)

// 竞态守卫：切换筛选时取消上一次请求并丢弃晚到的旧响应（FEF-06）
const guard = createRequestGuard()
let interrupted = false
let lastLoadArgs = []

// fromUser：仅用户操作时把筛选同步到 URL；请求回调里不再改 URL，
// 否则切到别的页面后晚到的响应会改写那个页面的地址（FEF-06）
async function load(reset = false, { fromUser = false } = {}) {
  lastLoadArgs = [reset, { fromUser: false }]
  interrupted = false
  if (reset) page.value = 1
  if (fromUser) syncUrl()
  const req = guard.next()
  loading.value = true
  error.value = ''
  try {
    const res = (
      await marketApi.getSectors(
        {
          board: board.value,
          period: period.value,
          q: q.value || undefined,
          sort: sort.value,
          order: order.value,
          page: page.value,
          page_size: 50,
        },
        { signal: req.signal },
      )
    ).data
    if (!req.isLatest()) return
    data.value = res
    page.value = res.pagination?.page || 1
  } catch (e) {
    if (!req.isLatest() || isCanceled(e)) return
    error.value = errorMessage(e, '加载板块资金失败')
  } finally {
    if (req.isLatest()) loading.value = false
  }
}

function syncUrl() {
  if (route.name !== 'MarketSectors') return
  router.replace({
    query: {
      ...(board.value === 'concept' ? { board: 'concept' } : {}),
      ...(period.value !== 'day' ? { period: period.value } : {}),
      ...(q.value ? { q: q.value } : {}),
      ...(sort.value !== 'net' ? { sort: sort.value } : {}),
      ...(order.value !== 'desc' ? { order: order.value } : {}),
      ...(page.value > 1 ? { page: page.value } : {}),
    },
  })
}

function switchBoard(value) {
  board.value = value
  load(true, { fromUser: true })
}

function switchPeriod(value) {
  if (period.value === value && data.value && !error.value && !loading.value) return
  period.value = value
  if (value !== 'day') sort.value = 'net'
  load(true, { fromUser: true })
}

function changePage(delta) {
  page.value += delta
  load(false, { fromUser: true })
}

function sortBy(field) {
  if (period.value !== 'day' && field !== 'net') return
  if (sort.value === field) order.value = order.value === 'desc' ? 'asc' : 'desc'
  else {
    sort.value = field
    order.value = 'desc'
  }
  load(true, { fromUser: true })
}

function sortMark(field) {
  if (sort.value !== field) return '↕'
  return order.value === 'desc' ? '↓' : '↑'
}

onMounted(() => load())
onDeactivated(() => {
  if (loading.value) {
    interrupted = true
    guard.abort()
    loading.value = false
  }
})
onActivated(() => {
  if (interrupted) {
    interrupted = false
    load(...lastLoadArgs)
  }
})
onUnmounted(() => guard.abort())
</script>

<template>
  <div class="page">
    <MarketSubNav />
    <header class="page-header">
      <div>
        <div class="title-row">
          <h1 class="page-title">板块资金轮动</h1>
          <span class="live-badge">数据截至 {{ data?.meta?.data_as_of || '最近交易日' }}</span>
        </div>
        <p class="page-sub">行业与概念板块的资金强弱、集中度和价流背离</p>
      </div>
      <div class="header-meta">
        <span v-if="data?.updated_at">更新 {{ formatDateTime(data.updated_at) }}</span>
        <button
          class="icon-button"
          type="button"
          title="刷新"
          aria-label="刷新"
          :disabled="loading"
          @click="load()"
        >
          ↻
        </button>
      </div>
    </header>
    <div v-if="error" class="error-box">{{ error }}</div>
    <section class="control-bar" aria-label="板块资金筛选">
      <div class="segmented" aria-label="板块类型">
        <button
          type="button"
          class="chip"
          :class="{ active: board === `industry` }"
          @click="switchBoard(`industry`)"
        >
          行业资金
        </button>
        <button
          type="button"
          class="chip"
          :class="{ active: board === `concept` }"
          @click="switchBoard(`concept`)"
        >
          概念资金
        </button>
      </div>
      <div>
        <PeriodPicker
          :model-value="period"
          :options="[
            ['day', '当日'],
            ['5d', '5日'],
            ['10d', '10日'],
            ['20d', '20日'],
          ]"
          :disabled-options="[
            ['1m', '1月', '需要日度快照积累后开放'],
            ['3m', '3月', '需要日度快照积累后开放'],
            ['1y', '1年', '需要日度快照积累后开放'],
          ]"
          :loading="loading"
          @update:model-value="switchPeriod"
        />
        <small class="period-note">
          {{ period === 'day' ? '当日横截面' : '多日累计（本站日度快照）' }}
          · 1月/3月/1年待日度快照积累后开放
        </small>
      </div>
      <form class="search-form" @submit.prevent="load(true, { fromUser: true })">
        <input v-model.trim="q" aria-label="搜索板块或领涨股" placeholder="搜索板块或领涨股" />
        <button type="submit" class="btn btn-primary">查询</button>
      </form>
    </section>

    <div v-if="period !== 'day' && data?.message" class="snapshot-note">{{ data.message }}</div>

    <section class="snapshot-strip" aria-label="资金概览">
      <div>
        <span>板块样本</span><strong>{{ summary.sample_count ?? '-' }}</strong>
      </div>
      <div>
        <span>流入 / 流出</span
        ><strong>{{ summary.inflow_count ?? '-' }} / {{ summary.outflow_count ?? '-' }}</strong>
      </div>
      <div>
        <span>资金广度</span><strong>{{ formatRate(summary.breadth_pct) }}</strong>
      </div>
      <div>
        <span>前三集中度</span
        ><strong>{{ formatRate(summary.top_three_inflow_concentration_pct) }}</strong>
      </div>
    </section>

    <SectorFlowStage :board="board" :period="period" :loading="loading" :data="data" />
    <SectorInsights :summary="summary" :divergence-count="data?.divergences?.length || 0" />

    <section v-if="data?.divergences?.length" class="divergences">
      <div class="section-title">
        <h2>价流背离</h2>
        <span>{{ data.divergences.length }} 个板块</span>
      </div>
      <div class="divergence-list">
        <span v-for="row in data.divergences" :key="row.name">
          {{ row.name }}
          <b :class="pctClass(row.net)">{{ signedAmount(row.net) }}</b>
          <b :class="pctClass(row.change_pct)">{{ formatPct(row.change_pct) }}</b>
        </span>
      </div>
    </section>
    <section class="table-card">
      <div class="table-title">
        <div>
          <h2>{{ board === 'industry' ? '行业' : '概念' }}完整明细</h2>
          <span>{{ pagination.total }} 条</span>
        </div>
        <small>{{
          period === 'day' ? '当日资金快照' : `${period.replace('d', '')}日累计（日度快照）`
        }}</small>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>名称</th>
              <th :aria-sort="ariaSort(sort, order, `net`)">
                <button type="button" @click="sortBy(`net`)">净额 {{ sortMark('net') }}</button>
              </th>
              <th :aria-sort="ariaSort(sort, order, `inflow`)">
                <button type="button" @click="sortBy(`inflow`)">
                  流入 {{ sortMark('inflow') }}
                </button>
              </th>
              <th :aria-sort="ariaSort(sort, order, `outflow`)">
                <button type="button" @click="sortBy(`outflow`)">
                  流出 {{ sortMark('outflow') }}
                </button>
              </th>
              <th :aria-sort="ariaSort(sort, order, `change_pct`)">
                <button type="button" @click="sortBy(`change_pct`)">
                  涨跌幅 {{ sortMark('change_pct') }}
                </button>
              </th>
              <th>公司数</th>
              <th>领涨股</th>
              <th :aria-sort="ariaSort(sort, order, `leader_pct`)">
                <button type="button" @click="sortBy(`leader_pct`)">
                  领涨% {{ sortMark('leader_pct') }}
                </button>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in items" :key="row.name">
              <td class="name">{{ row.name }}</td>
              <td :class="pctClass(row.net)">{{ signedAmount(row.net) }}</td>
              <td>{{ formatAmount(row.inflow) }}</td>
              <td>{{ formatAmount(row.outflow) }}</td>
              <td :class="pctClass(row.change_pct)">{{ formatPct(row.change_pct) }}</td>
              <td>{{ row.company_count ?? '-' }}</td>
              <td>{{ row.leader || '-' }}</td>
              <td :class="pctClass(row.leader_pct)">{{ formatPct(row.leader_pct) }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="!items.length && !loading && !error" class="empty-state">暂无符合条件的板块</div>
      </div>
      <div class="pager">
        <span>第 {{ pagination.page }} / {{ pagination.total_pages }} 页</span>
        <div>
          <button
            type="button"
            class="btn btn-sm"
            :disabled="pagination.page <= 1 || loading"
            @click="changePage(-1)"
          >
            上一页
          </button>
          <button
            type="button"
            class="btn btn-sm"
            :disabled="pagination.page >= pagination.total_pages || loading"
            @click="changePage(1)"
          >
            下一页
          </button>
        </div>
      </div>
    </section>
    <MarketDataStatus :meta="data?.meta" />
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

.title-row,
.header-meta,
.section-title,
.table-title,
.pager {
  display: flex;
  align-items: center;
}

.title-row {
  gap: var(--space-3);
}

.live-badge {
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-xs);
  color: var(--accent);
  font-size: var(--fs-xs);
  padding: 2px 7px;
}

.header-meta {
  gap: var(--space-3);
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.icon-button {
  display: grid;
  width: 34px;
  height: 34px;
  padding: 0;
  place-items: center;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--surface-input);
  color: var(--text-secondary);
  font: inherit;
  font-size: var(--fs-md);
  cursor: pointer;
}

.icon-button:hover:not(:disabled) {
  border-color: var(--accent);
  color: var(--text-primary);
}

.icon-button:disabled {
  cursor: not-allowed;
  opacity: 0.4;
}

.spinning {
  animation: spin 0.8s linear infinite;
}

.error-box {
  margin-bottom: var(--space-3);
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-sm);
  background: var(--danger-bg);
  color: var(--danger);
  padding: 10px 12px;
}

.control-bar {
  display: grid;
  grid-template-columns: auto 1fr minmax(270px, 360px);
  gap: var(--space-5);
  align-items: center;
  margin-bottom: var(--space-3);
  border-top: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  padding: 10px 0;
}

/* 板块类型切换用全局 .chip（+.active），这里只保留尺寸 */
.segmented,
.search-form {
  display: flex;
  gap: 5px;
}

.segmented button {
  min-height: 30px;
  padding: 5px 11px;
}

.search-form {
  justify-self: end;
  width: 100%;
}

.search-form input {
  min-width: 0;
  flex: 1;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  outline: none;
  background: var(--surface-input);
  color: var(--text-primary);
  padding: 7px 10px;
}

.search-form input:focus {
  border-color: var(--accent);
}

.period-note {
  display: block;
  margin-top: 5px;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.snapshot-note {
  margin: 10px 0;
  padding: 10px 14px;
  border: 1px solid var(--warn-border);
  border-radius: var(--radius-sm);
  background: var(--warn-bg);
  color: var(--warn);
  font-size: var(--fs-sm);
}

.snapshot-strip {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  margin-bottom: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--surface-1);
  box-shadow: var(--shadow-card);
}

.snapshot-strip > div {
  padding: 10px 14px;
  border-right: 1px solid var(--border-subtle);
}

.snapshot-strip > div:last-child {
  border-right: 0;
}

.snapshot-strip span {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.snapshot-strip strong {
  display: block;
  margin-top: 2px;
  font-size: var(--fs-md);
}

.divergences,
.table-card {
  margin-bottom: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--surface-1);
  box-shadow: var(--shadow-card);
}

.section-title h2,
.table-title h2 {
  margin: 0;
  font-size: var(--fs-base);
}

.divergences {
  padding: 12px 14px;
}

.section-title,
.table-title,
.pager {
  justify-content: space-between;
}

.section-title > span,
.table-title span,
.table-title small {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.divergence-list {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
  margin-top: 9px;
}

.divergence-list > span {
  display: flex;
  gap: 6px;
  align-items: center;
  border-left: 2px solid var(--border-strong);
  background: var(--surface-inset);
  color: var(--text-secondary);
  padding: 6px 9px;
  font-size: var(--fs-xs);
}

.table-card {
  overflow: hidden;
}

.table-title {
  padding: 11px 13px;
  border-bottom: 1px solid var(--border-subtle);
}

.table-title > div {
  display: flex;
  gap: var(--space-2);
  align-items: baseline;
}

.table-wrap {
  max-height: 540px;
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-xs);
}

th {
  position: sticky;
  z-index: 2;
  top: 0;
  background: var(--surface-inset);
  color: var(--text-muted);
  font-weight: 500;
  text-align: right;
  white-space: nowrap;
}

th,
td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--border-subtle);
}

th:first-child,
td:first-child {
  text-align: left;
}

th button {
  border: 0;
  background: transparent;
  color: inherit;
  padding: 0;
  font: inherit;
  cursor: pointer;
}

td {
  color: var(--text-secondary);
  text-align: right;
  white-space: nowrap;
}

tbody tr:hover {
  background: var(--surface-2);
}

td.name {
  color: var(--text-primary);
  font-weight: 600;
}

.pager {
  color: var(--text-muted);
  padding: 9px 12px;
  font-size: var(--fs-xs);
}

.pager button {
  margin-left: 6px;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 1120px) {
  .control-bar {
    grid-template-columns: auto 1fr;
  }

  .search-form {
    grid-column: 1 / -1;
    justify-self: stretch;
  }
}

@media (max-width: 680px) {
  .page-header {
    align-items: stretch;
  }

  .header-meta {
    flex-direction: column;
    align-items: flex-end;
  }

  .control-bar {
    grid-template-columns: 1fr;
    gap: var(--space-2);
  }

  .segmented {
    overflow-x: auto;
  }

  .search-form {
    grid-column: auto;
  }

  .snapshot-strip {
    grid-template-columns: repeat(2, 1fr);
  }

  .snapshot-strip > div:nth-child(2) {
    border-right: 0;
  }

  .snapshot-strip > div:nth-child(-n + 2) {
    border-bottom: 1px solid var(--border-subtle);
  }

  .table-wrap {
    max-height: 480px;
  }
}

@media (max-width: 430px) {
  .page-header {
    flex-direction: column;
  }

  .header-meta {
    flex-direction: row;
    justify-content: space-between;
  }
}
</style>
