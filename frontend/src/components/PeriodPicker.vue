<script setup>
defineProps({
  // [[key, label]]
  options: { type: Array, default: () => [] },
  // [[key, label, reason]] 灰置按钮（如需快照积累的区间）
  disabledOptions: { type: Array, default: () => [] },
  modelValue: { type: String, default: '' },
  loading: { type: Boolean, default: false },
})

defineEmits(['update:modelValue'])
</script>

<template>
  <div class="period-picker">
    <button
      v-for="[key, label] in options"
      :key="key"
      type="button"
      :class="['chip', { active: modelValue === key }]"
      :aria-pressed="modelValue === key ? 'true' : 'false'"
      :disabled="loading"
      @click="$emit('update:modelValue', key)"
    >
      {{ label }}
    </button>
    <button
      v-for="[key, label, reason] in disabledOptions"
      :key="key"
      type="button"
      class="chip"
      disabled
      :title="reason"
    >
      {{ label }}
    </button>
  </div>
</template>

<style scoped>
.period-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}
/* 区间按钮用全局 .chip，这里只补按钮字体继承与禁用态 */
.period-picker .chip {
  font-family: inherit;
}
.period-picker .chip:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.period-picker .chip:disabled:hover {
  border-color: var(--border-subtle);
  color: var(--text-muted);
}
</style>
