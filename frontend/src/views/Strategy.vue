<script setup>
// 策略中心一级页面：四层投研体系（宏观水位 ERP / 中观风控 / ETF 配置 / 业绩超预期 PEAD）。
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import StrategyMacroPanel from '../components/StrategyMacroPanel.vue'
import StrategyRiskPanel from '../components/StrategyRiskPanel.vue'
import StrategyEtfPanel from '../components/StrategyEtfPanel.vue'
import StrategyPeadPanel from '../components/StrategyPeadPanel.vue'
import { STRATEGY_TABS, normalizeStrategyTab } from '../utils/strategyMacro.js'

const route = useRoute()
const router = useRouter()

const activeTab = computed(() => normalizeStrategyTab(route.query.tab))

function switchTab(key) {
  if (key === activeTab.value) return
  router.replace({ query: { ...route.query, tab: key } })
}
</script>

<template>
  <div class="page">
    <div class="page-header">
      <div>
        <h1 class="page-title">策略中心</h1>
        <p class="page-sub">
          四层低频投研体系：宏观水位定仓位 → 中观风控防踩踏 → 大类 ETF 稳底仓 → 财报超预期抓个股
        </p>
      </div>
    </div>

    <div class="tabs" role="tablist" aria-label="策略模块切换">
      <button
        v-for="tab in STRATEGY_TABS"
        :key="tab.key"
        type="button"
        role="tab"
        class="tab-btn"
        :class="{ active: activeTab === tab.key }"
        :aria-selected="activeTab === tab.key ? 'true' : 'false'"
        @click="switchTab(tab.key)"
      >
        <span>{{ tab.label }}</span>
        <span v-if="!tab.ready" class="soon-badge">规划中</span>
      </button>
    </div>

    <StrategyMacroPanel v-if="activeTab === 'macro'" />
    <StrategyRiskPanel v-else-if="activeTab === 'risk'" />
    <StrategyEtfPanel v-else-if="activeTab === 'etf'" />
    <StrategyPeadPanel v-else />
  </div>
</template>

<style scoped>
.page {
  color: var(--text-secondary);
}
.page-sub {
  margin-top: var(--space-1);
  color: var(--text-muted);
  font-size: var(--fs-sm);
}
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: var(--space-3) 0;
  border-bottom: 1px solid var(--border-subtle);
  padding-bottom: var(--space-2);
}
.tab-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-subtle);
  background: var(--surface-1);
  color: var(--text-secondary);
  font-size: var(--fs-sm);
  cursor: pointer;
  transition:
    background var(--ease),
    border-color var(--ease),
    color var(--ease);
}
.tab-btn:hover {
  background: var(--surface-2);
  color: var(--text-primary);
}
.tab-btn.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--text-primary);
  font-weight: 600;
}
.soon-badge {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: var(--radius-xs);
  background: var(--surface-inset);
  color: var(--text-muted);
}
.placeholder-card {
  padding: var(--space-6);
  text-align: center;
}
.placeholder-card h2 {
  color: var(--text-primary);
  font-size: var(--fs-lg);
  margin-bottom: var(--space-2);
}
.placeholder-card p {
  color: var(--text-secondary);
  font-size: var(--fs-sm);
}
.sub-note {
  margin-top: var(--space-2);
  color: var(--text-muted);
  font-size: var(--fs-xs);
}
</style>
