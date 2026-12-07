<script setup>
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'

const route = useRoute()
const isWatchlist = computed(() => route.path === '/' || route.path.startsWith('/stock/'))
const isMarket = computed(() => route.path.startsWith('/market'))
const isDetector = computed(() => route.path.startsWith('/detector'))
const isScreener = computed(() => route.path.startsWith('/screener'))
const isSettings = computed(() => route.path.startsWith('/settings'))
</script>

<template>
  <nav class="navbar" aria-label="主导航">
    <div class="nav-brand">
      <RouterLink to="/">
        <span class="brand-mark" aria-hidden="true">S</span>
        <span class="brand-name">StockTrace</span>
      </RouterLink>
    </div>
    <div class="nav-links">
      <RouterLink
        to="/"
        :class="{ active: isWatchlist }"
        :aria-current="isWatchlist ? 'page' : null"
        >自选</RouterLink
      >
      <RouterLink
        to="/market"
        :class="{ active: isMarket }"
        :aria-current="isMarket ? 'page' : null"
        >数据</RouterLink
      >
      <RouterLink
        to="/detector"
        :class="{ active: isDetector }"
        :aria-current="isDetector ? 'page' : null"
        >探测器</RouterLink
      >
      <RouterLink
        to="/screener"
        :class="{ active: isScreener }"
        :aria-current="isScreener ? 'page' : null"
        >选股</RouterLink
      >
      <RouterLink
        to="/settings"
        :class="{ active: isSettings }"
        :aria-current="isSettings ? 'page' : null"
        >设置</RouterLink
      >
    </div>
  </nav>
</template>

<style scoped>
.navbar {
  position: sticky;
  top: 0;
  z-index: 50;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 24px;
  background: rgba(15, 15, 26, 0.84);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--border-subtle);
}

.nav-brand a {
  display: inline-flex;
  align-items: center;
  gap: 9px;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.01em;
  color: var(--text-primary);
  text-decoration: none;
}

.nav-brand a:hover {
  text-decoration: none;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: var(--radius-sm);
  background: linear-gradient(135deg, var(--accent) 0%, var(--accent-strong) 100%);
  color: #fff;
  font-size: 14px;
  font-weight: 700;
  line-height: 1;
}

.nav-links {
  display: flex;
  align-items: center;
  gap: 4px;
}

.nav-links a {
  position: relative;
  color: var(--text-secondary);
  text-decoration: none;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  font-size: var(--fs-base);
  transition:
    color var(--ease),
    background var(--ease);
}

.nav-links a:hover {
  color: var(--text-primary);
  background: var(--surface-2);
  text-decoration: none;
}

/* 选中态：淡蓝底 + 底部强调条，不与涨跌红绿混淆 */
.nav-links a.active {
  color: #fff;
  background: var(--accent-soft);
}

.nav-links a.active::after {
  content: '';
  position: absolute;
  left: 12px;
  right: 12px;
  bottom: 2px;
  height: 2px;
  border-radius: 2px;
  background: var(--accent);
}

/* 窄屏：导航项不换行、可横向滑动，避免撑出页面宽度（FEX-05） */
@media (max-width: 640px) {
  .navbar {
    padding: 10px 12px;
    gap: 12px;
  }

  .nav-brand a {
    font-size: 16px;
  }

  .nav-links {
    flex: 1;
    min-width: 0;
    justify-content: flex-end;
    overflow-x: auto;
    scrollbar-width: none;
    gap: 2px;
  }

  .nav-links::-webkit-scrollbar {
    display: none;
  }

  .nav-links a {
    padding: 6px 9px;
    white-space: nowrap;
    flex-shrink: 0;
  }

  .nav-links a.active::after {
    left: 9px;
    right: 9px;
  }
}
</style>
