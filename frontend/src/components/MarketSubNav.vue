<script setup>
import { RouterLink } from 'vue-router'
</script>

<template>
  <div class="subnav">
    <RouterLink to="/market" class="back">← 数据</RouterLink>
    <nav class="tabs">
      <RouterLink to="/market/trend">走势</RouterLink>
      <RouterLink to="/market/sectors">板块</RouterLink>
      <RouterLink to="/market/institutions">机构持仓</RouterLink>
      <RouterLink to="/market/national-etf">国家队相关ETF观察</RouterLink>
      <RouterLink to="/market/etf-radar">份额雷达</RouterLink>
    </nav>
  </div>
</template>

<style scoped>
.subnav {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3) var(--space-4);
  margin-bottom: var(--space-4);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--border-subtle);
}

.back {
  color: var(--accent);
  text-decoration: none;
  font-size: var(--fs-base);
  font-weight: 600;
  white-space: nowrap;
}

.back:hover {
  text-decoration: underline;
}

.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tabs a {
  color: var(--text-muted);
  text-decoration: none;
  padding: 6px var(--space-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  background: var(--surface-1);
  border: 1px solid transparent;
  transition:
    background var(--ease),
    border-color var(--ease),
    color var(--ease);
}

.tabs a:hover {
  color: var(--text-primary);
  border-color: var(--border-strong);
}

.tabs a.router-link-active {
  color: var(--text-primary);
  background: var(--surface-3);
  border-color: var(--border-strong);
}

@media (max-width: 640px) {
  .tabs a {
    padding: 5px 10px;
    font-size: var(--fs-xs);
  }
}
</style>
