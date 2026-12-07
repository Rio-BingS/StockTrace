<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { aiApi } from '../api/stocks.js'
import { aiDisclaimer, aiErrorText, createAiTask, isCanceled } from '../utils/aiRequest.js'
import { isQueuedJob, pollAiJob } from '../utils/aiJob.js'

const props = defineProps({
  stockId: { type: [Number, String], required: true },
})

const analysis = ref('')
const disclaimer = ref('')
const loading = ref(false)
const errorMsg = ref('')
// 已等待秒数（AIX-05）：LLM 同步调用可能要几十秒，给用户进度感
const elapsed = ref(0)
// 后台任务阶段：queued（排队中，queuedAhead 为前面的任务数）/ running（分析中）
const phase = ref('')
const queuedAhead = ref(0)
let timer = null
const task = createAiTask()

function stopTimer() {
  if (timer) clearInterval(timer)
  timer = null
}

// 取消进行中的请求：中止网络等待，迟到的响应也会被丢弃
function cancel() {
  task.cancel()
  loading.value = false
  stopTimer()
}

// 切换股票时清空上一只的分析结果与进行中的请求，避免串到新股票上
function reset() {
  cancel()
  analysis.value = ''
  disclaimer.value = ''
  errorMsg.value = ''
}

const phaseText = computed(() => {
  if (phase.value !== 'queued') return '分析中'
  return queuedAhead.value > 0 ? `已排队（前面 ${queuedAhead.value} 个）` : '已排队'
})

watch(() => props.stockId, reset)
onBeforeUnmount(cancel)

async function run() {
  const { signal, isCurrent } = task.start()
  loading.value = true
  errorMsg.value = ''
  analysis.value = ''
  elapsed.value = 0
  phase.value = 'running'
  queuedAhead.value = 0
  stopTimer()
  timer = setInterval(() => {
    elapsed.value += 1
  }, 1000)
  try {
    // 走后台排队：请求立即返回 job_id，不再占着服务端请求线程等 LLM
    const res = await aiApi.analyzeStockAsync(props.stockId, { signal })
    if (!isCurrent()) return
    let data = res.data
    if (isQueuedJob(res)) {
      phase.value = 'queued'
      data = await pollAiJob(() => aiApi.aiJob(res.data.job_id, { signal }), {
        signal,
        onStatus(job) {
          if (!isCurrent()) return
          phase.value = job.status
          queuedAhead.value = job.queued_ahead || 0
        },
      })
      if (!isCurrent()) return
    }
    analysis.value = data.analysis
    disclaimer.value = aiDisclaimer(data)
  } catch (e) {
    if (!isCurrent() || isCanceled(e)) return
    errorMsg.value = aiErrorText(e)
  } finally {
    if (isCurrent()) {
      loading.value = false
      stopTimer()
    }
  }
}
</script>

<template>
  <div class="ai-panel">
    <div class="ai-head">
      <h3>AI 分析</h3>
      <div class="ai-actions">
        <button v-if="loading" class="btn" @click="cancel">取消</button>
        <button class="btn btn-primary" :disabled="loading" @click="run">
          {{ loading ? `${phaseText}，已等待 ${elapsed} 秒…` : analysis ? '重新分析' : '开始分析' }}
        </button>
      </div>
    </div>
    <div aria-live="polite">
      <div v-if="errorMsg" class="error">{{ errorMsg }}</div>
      <pre v-if="analysis" class="analysis">{{ analysis }}</pre>
      <div v-if="analysis" class="disclaimer">{{ disclaimer }}</div>
      <div v-else-if="loading" class="hint">取消只停止等待；已发出的 AI 调用仍会计入当日额度。</div>
      <div v-else-if="!errorMsg" class="hint">
        基于本地落库的行情数据由 AI 解读，需要先在设置页配置 AI 服务商。
      </div>
    </div>
  </div>
</template>

<style scoped>
.ai-panel {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
  padding: 14px var(--space-4);
  margin-top: var(--space-4);
}
.ai-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.ai-head h3 {
  margin: 0;
  font-size: var(--fs-md);
}
.ai-actions {
  display: flex;
  gap: var(--space-2);
}
/* 分析进行中：按钮保持可点但语义上是"等待中" */
.ai-actions .btn:disabled {
  cursor: wait;
}
.error {
  margin-top: 10px;
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-sm);
  background: var(--danger-bg);
  color: var(--danger);
  font-size: var(--fs-sm);
  white-space: pre-wrap;
  word-break: break-all;
}
.analysis {
  margin: var(--space-3) 0 var(--space-1);
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  font-size: var(--fs-base);
  line-height: 1.7;
  color: var(--text-secondary);
}
.disclaimer {
  margin-top: 6px;
  font-size: var(--fs-xs);
  color: var(--warn);
}
.hint {
  margin-top: var(--space-2);
  font-size: var(--fs-xs);
  color: var(--text-muted);
}
</style>
