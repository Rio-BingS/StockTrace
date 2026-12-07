<script setup>
// 板块微变热力图：行=板块（后端已按最大 |分值| 降序并截取前 40），
// 列=启用的微变维度，格值=归一化分值（-100~100）。
// 配色沿用全站红涨绿跌：正=红、负=绿；None 格子不渲染（露出深色底=数据不可用）。
import { computed, ref } from 'vue'
import VChart from 'vue-echarts'
import { use } from 'echarts/core'
import { HeatmapChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, VisualMapComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { escapeHtml } from '../utils/escapeHtml.js'
import { fmtSigned } from '../utils/number.js'
import { DOWN, UP, trendColor } from '../constants/colors.js'
import { useMediaQuery } from '../composables/useMediaQuery.js'
import { AXIS_LABEL_COLOR, HEAT, SURFACE, TEXT, tooltip } from '../charts/theme.js'
import { NARROW_TOP_N, heatmapHeight, visibleRows } from '../utils/heatmapRows.js'

use([HeatmapChart, GridComponent, TooltipComponent, VisualMapComponent, CanvasRenderer])

const props = defineProps({
  dims: { type: Array, default: () => [] }, // [{key, name}]
  rows: { type: Array, default: () => [] }, // [{code, name, values: {key: value|null}}]
})

// 窄屏默认只画前 N 个板块，可展开全部（FEX-05）
const narrow = useMediaQuery('(max-width: 640px)')
const expanded = ref(false)
const shownRows = computed(() =>
  visibleRows(props.rows, { narrow: narrow.value, expanded: expanded.value }),
)
const canExpand = computed(() => narrow.value && props.rows.length > NARROW_TOP_N)

const chartData = computed(() => {
  const cells = []
  shownRows.value.forEach((row, y) => {
    props.dims.forEach((dim, x) => {
      const v = row.values?.[dim.key]
      if (v != null) cells.push([x, y, Number(v)])
    })
  })
  return cells
})

const height = computed(() => heatmapHeight(shownRows.value.length))

const option = computed(() => {
  if (!chartData.value.length) return {}
  return {
    backgroundColor: 'transparent',
    tooltip: {
      ...tooltip({ position: 'top', textStyle: { fontSize: 11 } }),
      formatter: (p) => {
        const row = shownRows.value[p.value[1]]
        const dim = props.dims[p.value[0]]
        const v = p.value[2]
        // 板块名来自第三方数据源，拼 HTML 前转义（SEC-09）
        return `${escapeHtml(row?.name)}<br/>${escapeHtml(dim?.name)}：<b style="color:${trendColor(Math.round(v * 10))}">${fmtSigned(v, 1)}</b>`
      },
    },
    grid: { left: 8, right: 12, top: 6, bottom: 40, containLabel: true },
    xAxis: {
      type: 'category',
      data: props.dims.map((d) => d.name),
      splitArea: { show: true },
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: AXIS_LABEL_COLOR, fontSize: 11 },
    },
    yAxis: {
      type: 'category',
      data: shownRows.value.map((r) => r.name),
      inverse: true, // 分值最高的板块排最上
      splitArea: { show: true },
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: AXIS_LABEL_COLOR, fontSize: 11 },
    },
    visualMap: {
      min: -100,
      max: 100,
      calculable: false,
      orient: 'horizontal',
      left: 'center',
      bottom: 2,
      itemHeight: 90,
      textStyle: { color: TEXT.muted, fontSize: 10 },
      // A 股配色：红=向上微变、绿=向下微变、中段深色=接近 0
      inRange: { color: [DOWN, HEAT.down, SURFACE.card, HEAT.up, UP] },
    },
    series: [
      {
        type: 'heatmap',
        data: chartData.value,
        itemStyle: { borderColor: SURFACE.inset, borderWidth: 2, borderRadius: 3 },
        emphasis: { itemStyle: { shadowBlur: 6, shadowColor: 'rgba(0,0,0,0.5)' } },
      },
    ],
  }
})
</script>

<template>
  <div>
    <v-chart
      v-if="chartData.length"
      :option="option"
      autoresize
      :style="{ height: height + 'px', width: '100%' }"
    />
    <div v-else class="empty-state">矩阵内暂有板块但无有效分值</div>
    <button v-if="canExpand" type="button" class="btn btn-sm expand" @click="expanded = !expanded">
      {{ expanded ? `只看前 ${NARROW_TOP_N} 个板块` : `展开全部 ${rows.length} 个板块` }}
    </button>
  </div>
</template>

<style scoped>
/* 按钮外观用全局 .btn / .btn-sm，这里只管居中与强调色 */
.expand {
  display: block;
  margin: var(--space-2) auto 0;
  color: var(--accent);
}
</style>
