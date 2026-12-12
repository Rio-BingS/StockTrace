<script setup>
import { computed } from 'vue'
import { pctClass } from '../utils/format.js'
import { flowPath, netToneLabel, rowTitle, signedAmount } from '../utils/sectorFlow.js'

const props = defineProps({
  board: { type: String, default: 'industry' },
  period: { type: String, default: 'day' },
  loading: { type: Boolean, default: false },
  data: { type: Object, default: null },
})

const PERIOD_LABELS = { day: '当日', '5d': '5日累计', '10d': '10日累计', '20d': '20日累计' }
const periodLabel = computed(() => PERIOD_LABELS[props.period] || '当日')

const summary = computed(() => props.data?.summary || {})
const inflowRows = computed(() => (props.data?.inflow_top || []).slice(0, 5))
const outflowRows = computed(() => (props.data?.outflow_top || []).slice(0, 5))
function sumNet(rows) {
  const valid = rows.map((row) => row.net).filter((v) => v != null && Number.isFinite(Number(v)))
  if (!valid.length) return null
  return valid.reduce((sum, v) => sum + Number(v), 0)
}
const inflowTotal = computed(() => sumNet(inflowRows.value))
const outflowTotal = computed(() => sumNet(outflowRows.value))
const netTone = computed(() => netToneLabel(summary.value.net_total))

function barWidth(row, side) {
  if (row.net == null || !Number.isFinite(Number(row.net))) return '0%'
  const rows = side === 'in' ? inflowRows.value : outflowRows.value
  const maximum = Math.max(
    ...rows.filter((item) => item.net != null).map((item) => Math.abs(Number(item.net))),
    0,
  )
  if (!maximum) return '0%'
  return `${Math.max(4, (Math.abs(Number(row.net)) / maximum) * 100)}%`
}
</script>

<template>
  <section class="flow-shell">
    <div class="flow-shell-header">
      <div>
        <span class="eyebrow">资金流向</span>
        <h2>{{ board === 'industry' ? '行业' : '概念' }}板块前五强弱</h2>
      </div>
      <span class="method-label">{{ periodLabel }}</span>
    </div>

    <div v-if="loading && !data" class="flow-loading">正在加载板块资金...</div>
    <div v-else-if="!outflowRows.length && !inflowRows.length" class="flow-loading">
      暂无资金流向数据
    </div>
    <div v-else class="flow-stage">
      <svg class="flow-lines" viewBox="0 0 1200 360" preserveAspectRatio="none" aria-hidden="true">
        <path
          v-for="(_, index) in outflowRows"
          :key="`out-${index}`"
          class="line-out"
          :d="flowPath(`out`, index)"
        />
        <path
          v-for="(_, index) in inflowRows"
          :key="`in-${index}`"
          class="line-in"
          :d="flowPath(`in`, index)"
        />
      </svg>

      <div class="flow-column flow-column-out">
        <div class="column-heading">
          <div><span>净流出板块</span><small>前五合计</small></div>
          <strong class="down">{{ signedAmount(outflowTotal) }}</strong>
        </div>
        <div class="flow-list">
          <div
            v-for="(row, index) in outflowRows"
            :key="row.name"
            class="flow-row"
            :title="rowTitle(row)"
          >
            <span class="rank rank-out">{{ String(index + 1).padStart(2, '0') }}</span>
            <div class="flow-name">
              <b>{{ row.name }}</b
              ><small>{{ row.leader || '暂无领涨股' }}</small>
            </div>
            <div class="flow-track">
              <i class="flow-fill" :style="{ width: barWidth(row, `out`) }"></i>
            </div>
            <strong class="flow-value down">{{ signedAmount(row.net) }}</strong>
          </div>
        </div>
      </div>
      <div class="flow-core-wrap">
        <div class="flow-core">
          <span class="flow-symbol" aria-hidden="true">⇄</span>
          <small>{{ netTone }}</small>
          <strong :class="pctClass(summary.net_total)">{{
            signedAmount(summary.net_total)
          }}</strong>
          <span>板块净额</span>
        </div>
      </div>

      <div class="flow-column flow-column-in">
        <div class="column-heading">
          <div><span>净流入板块</span><small>前五合计</small></div>
          <strong class="up">{{ signedAmount(inflowTotal) }}</strong>
        </div>
        <div class="flow-list">
          <div
            v-for="(row, index) in inflowRows"
            :key="row.name"
            class="flow-row"
            :title="rowTitle(row)"
          >
            <span class="rank rank-in">{{ String(index + 1).padStart(2, '0') }}</span>
            <div class="flow-name">
              <b>{{ row.name }}</b
              ><small>{{ row.leader || '暂无领涨股' }}</small>
            </div>
            <div class="flow-track">
              <i class="flow-fill" :style="{ width: barWidth(row, `in`) }"></i>
            </div>
            <strong class="flow-value up">{{ signedAmount(row.net) }}</strong>
          </div>
        </div>
      </div>
    </div>

    <footer class="flow-footnote">
      <span aria-hidden="true">ⓘ</span>
      <p>
        {{
          data?.methodology || '板块资金为上游当日聚合强弱指标，不代表板块之间的真实资金转移路径。'
        }}
      </p>
    </footer>
  </section>
</template>

<style scoped>
.flow-shell {
  margin-bottom: var(--space-3);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--surface-1);
  box-shadow: var(--shadow-card);
}

.method-label {
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-xs);
  color: var(--accent);
  font-size: var(--fs-xs);
  padding: 2px 7px;
}

.flow-shell-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
}

.eyebrow {
  display: block;
  margin-bottom: 2px;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.flow-shell h2 {
  margin: 0;
  font-size: var(--fs-base);
}

.flow-stage {
  position: relative;
  display: grid;
  grid-template-columns: minmax(0, 1fr) 190px minmax(0, 1fr);
  min-height: 342px;
  padding: 12px 10px 14px;
  overflow: hidden;
}

.flow-lines {
  position: absolute;
  z-index: 0;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.flow-lines path {
  fill: none;
  stroke-width: 1.3;
  vector-effect: non-scaling-stroke;
}

/* 连线颜色跟随涨跌语义：流出=绿、流入=红 */
.line-out {
  stroke: var(--down);
}

.line-in {
  stroke: var(--up);
}

.flow-column,
.flow-core-wrap {
  position: relative;
  z-index: 1;
}

.flow-column {
  min-width: 0;
}

.column-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 48px;
  padding: 0 8px;
}

.column-heading span,
.column-heading small {
  display: block;
}

.column-heading span {
  color: var(--text-primary);
  font-size: var(--fs-xs);
  font-weight: 600;
}

.column-heading small {
  margin-top: 2px;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.column-heading > strong {
  font-size: var(--fs-sm);
}

.flow-list {
  display: grid;
  gap: 4px;
}

.flow-row {
  display: grid;
  grid-template-columns: 28px minmax(68px, 0.7fr) minmax(80px, 1.25fr) 82px;
  gap: 8px;
  align-items: center;
  min-height: 48px;
  padding: 4px 8px;
}

.rank {
  display: grid;
  width: 27px;
  height: 23px;
  place-items: center;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-xs);
  color: var(--text-muted);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: var(--fs-xs);
}

.rank-out {
  border-color: var(--down);
  color: var(--down);
}

.rank-in {
  border-color: var(--up);
  color: var(--up);
}

.flow-name {
  min-width: 0;
}

.flow-name b,
.flow-name small {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.flow-name b {
  color: var(--text-primary);
  font-size: var(--fs-xs);
}

.flow-name small {
  margin-top: 2px;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.flow-track {
  height: 6px;
  overflow: hidden;
  border-radius: 3px;
  background: var(--surface-2);
}

.flow-fill {
  display: block;
  min-width: 3px;
  height: 100%;
  border-radius: inherit;
}

.flow-column-out .flow-fill {
  margin-left: auto;
  background: var(--down);
}

.flow-column-in .flow-fill {
  background: var(--up);
}

.flow-value {
  text-align: right;
  font-size: var(--fs-xs);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.flow-core-wrap {
  display: grid;
  place-items: center;
}

.flow-core {
  display: grid;
  width: 150px;
  min-height: 112px;
  place-items: center;
  align-content: center;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--surface-inset);
  box-shadow: 0 0 0 5px rgba(23, 52, 69, 0.18);
}

.flow-symbol {
  color: var(--accent);
  font-size: var(--fs-xl);
  line-height: 1;
}

.flow-core small,
.flow-core > span:last-child {
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.flow-core strong {
  margin: 3px 0;
  font-size: var(--fs-lg);
}

.flow-empty,
.flow-loading {
  display: grid;
  min-height: 330px;
  place-items: center;
  color: var(--text-muted);
  font-size: var(--fs-xs);
}

.flow-empty {
  position: absolute;
  z-index: 3;
  inset: 0;
}

.flow-footnote {
  display: flex;
  gap: 7px;
  align-items: flex-start;
  border-top: 1px solid var(--border-subtle);
  color: var(--text-muted);
  padding: 9px 13px;
  font-size: var(--fs-xs);
}

.flow-footnote p {
  margin: 0;
}

@media (max-width: 1120px) {
  .flow-stage {
    grid-template-columns: minmax(0, 1fr) 160px minmax(0, 1fr);
  }

  .flow-row {
    grid-template-columns: 26px minmax(62px, 0.8fr) minmax(56px, 1fr) 74px;
    gap: 6px;
    padding-inline: 5px;
  }

  .flow-core {
    width: 132px;
  }
}

@media (max-width: 900px) {
  .flow-stage {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px 18px;
  }

  .flow-lines {
    display: none;
  }

  .flow-core-wrap {
    grid-column: 1 / -1;
    grid-row: 1;
    padding: 8px 0;
  }

  .flow-column-out {
    grid-column: 1;
    grid-row: 2;
  }

  .flow-column-in {
    grid-column: 2;
    grid-row: 2;
  }

  .flow-core {
    width: 180px;
    min-height: 96px;
  }
}

@media (max-width: 680px) {
  .flow-stage {
    grid-template-columns: 1fr;
  }

  .flow-core-wrap,
  .flow-column-out,
  .flow-column-in {
    grid-column: 1;
  }

  .flow-core-wrap {
    grid-row: 1;
  }
  .flow-column-out {
    grid-row: 2;
  }
  .flow-column-in {
    grid-row: 3;
  }

  .flow-row {
    grid-template-columns: 28px minmax(72px, 0.75fr) minmax(75px, 1.2fr) 78px;
  }
}

@media (max-width: 430px) {
  .flow-row {
    grid-template-columns: 25px 72px minmax(50px, 1fr) 72px;
    gap: 5px;
  }

  .flow-name small {
    display: none;
  }
}
</style>
