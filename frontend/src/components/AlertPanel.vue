<script setup>
import { onUnmounted, ref } from 'vue'
import { alertApi } from '../api/stocks.js'
import { formatDateTime } from '../utils/format.js'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { createRequestGuard } from '../utils/requestGuard.js'
import { usePolling } from '../composables/usePolling.js'
import { confirmDialog } from '../stores/feedback.js'

// stocks：看板数据（用于添加规则的股票下拉）
defineProps({
  stocks: { type: Array, default: () => [] },
})

const rules = ref([])
const unreadCount = ref(0)
const events = ref([])
const expanded = ref(false)
const loading = ref(false)
const errorMsg = ref('')

const form = ref({ stock_id: '', rule_type: 'price_above', threshold: '', note: '' })

const RULE_OPTIONS = [
  { value: 'price_above', label: '价格上穿' },
  { value: 'price_below', label: '价格下穿' },
  { value: 'daily_pct_above', label: '日涨幅达到 %' },
  { value: 'daily_pct_below', label: '日跌幅达到 %（填正数）' },
]

const loadGuard = createRequestGuard()

async function load() {
  const req = loadGuard.next()
  try {
    const [rulesRes, eventsRes] = await Promise.all([
      alertApi.list({ signal: req.signal }),
      alertApi.events(expanded.value ? {} : { unread: 1 }, { signal: req.signal }),
    ])
    if (!req.isLatest()) return
    rules.value = rulesRes.data.items
    unreadCount.value = rulesRes.data.unread_count
    events.value = eventsRes.data
    errorMsg.value = ''
  } catch (e) {
    if (!req.isLatest() || isCanceled(e)) return
    errorMsg.value = errorMessage(e, '加载提醒数据失败')
  }
}

onUnmounted(() => loadGuard.abort())

async function addRule() {
  const f = form.value
  if (!f.stock_id || f.threshold === '' || Number.isNaN(Number(f.threshold))) {
    errorMsg.value = '请选择股票并填写数字阈值'
    return
  }
  loading.value = true
  try {
    await alertApi.create({
      stock_id: Number(f.stock_id),
      rule_type: f.rule_type,
      threshold: Number(f.threshold),
      note: f.note,
    })
    form.value = { stock_id: '', rule_type: f.rule_type, threshold: '', note: '' }
    await load()
  } catch (err) {
    errorMsg.value = errorMessage(err, '创建提醒失败')
  } finally {
    loading.value = false
  }
}

async function toggleRule(rule) {
  try {
    await alertApi.update(rule.id, { is_active: !rule.is_active })
    await load()
  } catch (e) {
    errorMsg.value = errorMessage(e, '更新提醒失败')
  }
}

async function removeRule(rule) {
  const ok = await confirmDialog({
    title: '删除提醒',
    message: `删除「${rule.code} ${rule.rule_display} ${rule.threshold}」提醒？`,
    confirmText: '删除',
    danger: true,
  })
  if (!ok) return
  try {
    await alertApi.remove(rule.id)
    await load()
  } catch (e) {
    errorMsg.value = errorMessage(e, '删除提醒失败')
  }
}

async function markAllRead() {
  try {
    await alertApi.markRead()
    await load()
  } catch (e) {
    errorMsg.value = errorMessage(e, '标记已读失败')
  }
}

function toggleEvents() {
  expanded.value = !expanded.value
  load()
}

// 与看板轮询节奏一致：交易时段 60s 刷新未读数与规则状态，非交易时段 10 分钟（FEF-04）
usePolling(load, { interval: 60000 })
</script>

<template>
  <div class="alert-panel">
    <div class="panel-head">
      <h2>
        价格提醒
        <span v-if="unreadCount" class="badge">{{ unreadCount }}</span>
      </h2>
      <div class="head-actions">
        <button class="btn small" @click="toggleEvents">
          {{ expanded ? '只看未读' : '查看全部记录' }}
        </button>
        <button v-if="unreadCount" class="btn small" @click="markAllRead">全部已读</button>
      </div>
    </div>

    <div v-if="errorMsg" class="error-msg">{{ errorMsg }}</div>

    <!-- 新建规则 -->
    <form class="rule-form" @submit.prevent="addRule">
      <select v-model="form.stock_id" aria-label="选择股票">
        <option value="" disabled>选择股票</option>
        <option v-for="s in stocks" :key="s.id" :value="s.id">{{ s.code }} {{ s.name }}</option>
      </select>
      <select v-model="form.rule_type" aria-label="规则类型">
        <option v-for="o in RULE_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</option>
      </select>
      <input
        v-model="form.threshold"
        type="number"
        step="any"
        placeholder="阈值"
        aria-label="阈值"
      />
      <input
        v-model="form.note"
        maxlength="100"
        placeholder="备注（可选）"
        aria-label="备注"
        class="note"
      />
      <button class="btn primary" type="submit" :disabled="loading">+ 添加</button>
    </form>

    <!-- 规则列表 -->
    <div v-if="rules.length" class="table-scroll">
      <table class="rule-table">
        <thead>
          <tr>
            <th>股票</th>
            <th>规则</th>
            <th>阈值</th>
            <th>备注</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rules" :key="r.id">
            <td>{{ r.code }} {{ r.name }}</td>
            <td>{{ r.rule_display }}</td>
            <td>{{ r.threshold }}</td>
            <td class="note-cell">{{ r.note || '-' }}</td>
            <td>
              <button
                class="btn small"
                :class="r.is_active ? 'on' : 'off'"
                :aria-pressed="r.is_active ? 'true' : 'false'"
                @click="toggleRule(r)"
              >
                {{ r.is_active ? '监控中' : '已停用' }}
              </button>
            </td>
            <td><button class="btn small danger" @click="removeRule(r)">删除</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-else-if="!errorMsg" class="empty-hint">
      还没有提醒规则。添加后，盘中每 5 分钟和收盘汇总会自动评估，触发记录会显示在这里。
    </p>

    <!-- 触发记录 -->
    <div v-if="events.length" class="events">
      <h3>{{ expanded ? '最近触发记录' : '未读触发' }}</h3>
      <ul>
        <li v-for="ev in events" :key="ev.id" :class="{ unread: !ev.is_read }">
          <span class="msg">{{ ev.message }}</span>
          <span class="time">{{ formatDateTime(ev.created_at) }}</span>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.alert-panel {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: var(--space-4);
  margin-bottom: var(--space-5);
}

.panel-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
}

.panel-head h2 {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--text-primary);
  display: flex;
  align-items: center;
  gap: 8px;
}

.badge {
  background: var(--accent-strong);
  color: #fff;
  border-radius: 10px;
  padding: 1px 8px;
  font-size: var(--fs-xs);
}

.head-actions {
  display: flex;
  gap: 8px;
}

.error-msg {
  color: var(--danger);
  background: var(--danger-bg);
  padding: 8px 12px;
  border-radius: 6px;
  font-size: var(--fs-sm);
  margin-bottom: 10px;
}

.rule-form {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}

.rule-form select,
.rule-form input {
  padding: 7px 10px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--surface-input);
  color: var(--text-primary);
  font-size: var(--fs-sm);
}

.rule-form input.note {
  flex: 1;
  min-width: 120px;
}

.rule-form input[aria-label='阈值'] {
  width: 110px;
}

.btn {
  padding: 6px 14px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  font-size: var(--fs-sm);
  transition:
    background var(--ease),
    border-color var(--ease),
    color var(--ease);
}

.btn:hover:not(:disabled) {
  background: var(--surface-2);
  border-color: var(--accent);
  color: var(--text-primary);
}

.btn.primary {
  background: var(--accent-strong);
  border-color: var(--accent);
  color: #fff;
}

.btn.small {
  padding: 3px 10px;
  font-size: var(--fs-xs);
}

.btn.on {
  color: var(--ok);
  border-color: var(--ok-bg);
}

.btn.off {
  color: var(--text-muted);
}

.btn.danger {
  color: var(--danger);
  border-color: var(--danger-border);
}

.rule-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-sm);
}

.rule-table th {
  text-align: left;
  color: var(--text-muted);
  font-weight: 500;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border-subtle);
}

.rule-table td {
  padding: 7px 8px;
  color: var(--text-secondary);
  border-bottom: 1px solid rgba(34, 48, 77, 0.6);
}

.note-cell {
  color: var(--text-muted);
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty-hint {
  color: var(--text-muted);
  font-size: var(--fs-sm);
}

.events {
  margin-top: 14px;
}

.events h3 {
  margin: 0 0 8px;
  font-size: var(--fs-sm);
  color: var(--text-secondary);
}

.events ul {
  list-style: none;
  margin: 0;
  padding: 0;
}

.events li {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-secondary);
}

.events li.unread {
  background: #2a1a2e;
  color: #ffd7dc;
}

.events .time {
  color: var(--text-muted);
  white-space: nowrap;
}
</style>
