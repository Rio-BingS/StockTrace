<script setup>
import { ref, onMounted } from 'vue'
import { useDialog } from '../composables/useDialog.js'
import { confirmDialog } from '../stores/feedback.js'
import { aiApi } from '../api/stocks.js'
import { aiErrorText, fieldErrorText } from '../utils/aiRequest.js'
import {
  PARAM_STYLE_OPTIONS,
  PRIORITY_MAX,
  PRIORITY_MIN,
  normalizePriority,
  paramStyleLabel,
  providerForm,
} from '../constants/aiProvider.js'

const providers = ref([])
const loading = ref(false)
const errorMsg = ref('')
const notice = ref('')

// 表单状态：编辑时保留 id；api_key 为空表示不修改
const form = ref(providerForm())
const formError = ref('')
const showForm = ref(false)
const saving = ref(false)
const testingId = ref(null)

// 编辑弹窗焦点管理：打开聚焦首个输入框、背景 inert、Esc 取消、关闭后焦点回到触发按钮（FEX-04）
const { dialogRef, initialFocusRef } = useDialog(showForm, {
  onEscape: () => {
    showForm.value = false
  },
})

async function load() {
  loading.value = true
  errorMsg.value = ''
  try {
    const res = await aiApi.listProviders()
    providers.value = res.data.results || res.data
  } catch (e) {
    errorMsg.value = '加载配置失败：' + errText(e)
  } finally {
    loading.value = false
  }
}

// 字段校验错误（base_url / api_key 等）优先展示，其余统一转成字符串，避免 [object Object]
function errText(e) {
  return fieldErrorText(e.response?.data) || aiErrorText(e)
}

function openCreate() {
  form.value = providerForm()
  formError.value = ''
  showForm.value = true
}

function openEdit(p) {
  form.value = providerForm(p)
  formError.value = ''
  showForm.value = true
}

async function save() {
  saving.value = true
  formError.value = ''
  errorMsg.value = ''
  notice.value = ''
  try {
    const data = {
      name: form.value.name,
      base_url: form.value.base_url,
      model: form.value.model,
      is_enabled: form.value.is_enabled,
      priority: normalizePriority(form.value.priority),
      param_style: form.value.param_style,
    }
    if (form.value.api_key) data.api_key = form.value.api_key
    if (form.value.id) {
      await aiApi.updateProvider(form.value.id, data)
    } else {
      await aiApi.createProvider(data)
    }
    showForm.value = false
    notice.value = '已保存'
    await load()
  } catch (e) {
    formError.value = '保存失败：' + errText(e)
  } finally {
    saving.value = false
  }
}

async function remove(p) {
  const ok = await confirmDialog({
    title: '删除服务商',
    message: `确定删除「${p.name}」？`,
    confirmText: '删除',
    danger: true,
  })
  if (!ok) return
  try {
    await aiApi.deleteProvider(p.id)
    await load()
  } catch (e) {
    errorMsg.value = '删除失败：' + errText(e)
  }
}

async function test(p) {
  testingId.value = p.id
  errorMsg.value = ''
  notice.value = ''
  try {
    const res = await aiApi.testProvider(p.id)
    notice.value = `「${p.name}」连接正常${res.data.reply ? '，回复：' + res.data.reply : ''}`
  } catch (e) {
    errorMsg.value = `「${p.name}」连接失败：` + errText(e)
  } finally {
    testingId.value = null
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <div class="page-header">
      <h1 class="page-title">设置</h1>
      <p class="hint">
        配置 AI 服务商（OpenAI 兼容协议，如 DeepSeek / Kimi / Qwen / GLM）。API Key
        加密存储，仅显示尾四位。启用多个时按优先级从小到大依次调用，鉴权、限流、网络等失败会回退到下一个。
      </p>
    </div>

    <div v-if="errorMsg" class="msg error">{{ errorMsg }}</div>
    <div v-if="notice" class="msg ok">{{ notice }}</div>

    <div class="toolbar">
      <button class="btn btn-primary" @click="openCreate">新增服务商</button>
    </div>

    <div v-if="loading" class="hint">加载中…</div>

    <div v-else-if="providers.length" class="table-scroll">
      <table class="provider-table">
        <thead>
          <tr>
            <th>优先级</th>
            <th>名称</th>
            <th>接口地址</th>
            <th>模型</th>
            <th>参数风格</th>
            <th>API Key</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="p in providers" :key="p.id">
            <td class="mono">{{ p.priority ?? '-' }}</td>
            <td>{{ p.name }}</td>
            <td class="mono">{{ p.base_url }}</td>
            <td class="mono">{{ p.model }}</td>
            <td>{{ paramStyleLabel(p.param_style) }}</td>
            <td class="mono">{{ p.api_key_masked }}</td>
            <td>
              <span :class="p.is_enabled ? 'tag on' : 'tag off'">{{
                p.is_enabled ? '启用' : '停用'
              }}</span>
            </td>
            <td class="actions">
              <button class="btn" :disabled="testingId === p.id" @click="test(p)">
                {{ testingId === p.id ? '测试中…' : '测试' }}
              </button>
              <button class="btn" @click="openEdit(p)">编辑</button>
              <button class="btn btn-danger" @click="remove(p)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-else-if="!errorMsg" class="hint">还没有配置，点击「新增服务商」添加。</div>

    <!-- Teleport 到 body，背景 #app 才能整体设为 inert（FEX-04） -->
    <Teleport to="body">
      <div v-if="showForm" class="modal-mask" @click.self="showForm = false">
        <div
          ref="dialogRef"
          class="modal"
          role="dialog"
          aria-modal="true"
          aria-labelledby="provider-form-title"
          tabindex="-1"
        >
          <h2 id="provider-form-title">{{ form.id ? '编辑服务商' : '新增服务商' }}</h2>
          <div class="field">
            <label for="provider-name">名称</label>
            <input
              id="provider-name"
              ref="initialFocusRef"
              v-model="form.name"
              placeholder="如 DeepSeek"
            />
          </div>
          <div class="field">
            <label for="provider-base-url">接口地址（base_url）</label>
            <input
              id="provider-base-url"
              v-model="form.base_url"
              placeholder="如 https://api.deepseek.com"
            />
          </div>
          <div class="field">
            <label for="provider-model">模型名</label>
            <input id="provider-model" v-model="form.model" placeholder="如 deepseek-chat" />
          </div>
          <div class="field">
            <label for="provider-api-key">API Key {{ form.id ? '（留空则不修改）' : '' }}</label>
            <!-- new-password：防止浏览器把站点登录密码自动填进来一并提交（FEF-17） -->
            <input
              id="provider-api-key"
              v-model="form.api_key"
              type="password"
              autocomplete="new-password"
              placeholder="sk-..."
            />
          </div>
          <div class="field">
            <label for="provider-priority">优先级（数字越小越优先）</label>
            <input
              id="provider-priority"
              v-model.number="form.priority"
              type="number"
              :min="PRIORITY_MIN"
              :max="PRIORITY_MAX"
              step="1"
            />
          </div>
          <div class="field">
            <label for="provider-param-style">参数风格</label>
            <select id="provider-param-style" v-model="form.param_style">
              <option v-for="o in PARAM_STYLE_OPTIONS" :key="o.value" :value="o.value">
                {{ o.label }}
              </option>
            </select>
          </div>
          <div class="field row">
            <label class="checkbox">
              <input v-model="form.is_enabled" type="checkbox" /> 启用
            </label>
          </div>
          <div v-if="formError" class="msg error" role="alert">{{ formError }}</div>
          <div class="modal-actions">
            <button class="btn" @click="showForm = false">取消</button>
            <button class="btn btn-primary" :disabled="saving" @click="save">
              {{ saving ? '保存中…' : '保存' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.page {
  padding: var(--space-5) var(--space-6);
  max-width: 960px;
  margin: 0 auto;
}
/* 本页页头是「标题 + 说明文字」的纵向堆叠，没有右侧操作区：保留块级布局 */
.page-header {
  display: block;
  margin-bottom: var(--space-4);
}
.page-header .page-title {
  margin-bottom: var(--space-1);
}
.hint {
  color: var(--text-muted);
  font-size: var(--fs-sm);
}
.msg {
  padding: 10px 14px;
  border-radius: var(--radius-sm);
  margin: var(--space-3) 0;
  font-size: var(--fs-base);
  white-space: pre-wrap;
  word-break: break-all;
}
.msg.error {
  background: var(--danger-bg);
  color: var(--danger);
}
.msg.ok {
  background: var(--ok-bg);
  color: var(--ok);
}
.toolbar {
  margin: var(--space-3) 0;
}
.table-scroll {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-card);
}
.provider-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--fs-base);
}
.provider-table th,
.provider-table td {
  text-align: left;
  padding: var(--space-2) 10px;
  border-bottom: 1px solid var(--border-subtle);
}
.provider-table th {
  background: var(--surface-inset);
  color: var(--text-muted);
  font-weight: 500;
}
.provider-table tbody tr:last-child td {
  border-bottom: none;
}
.mono {
  font-family: monospace;
  font-size: var(--fs-sm);
}
.tag {
  padding: 2px var(--space-2);
  border-radius: var(--radius-xs);
  font-size: var(--fs-xs);
}
.tag.on {
  background: var(--ok-bg);
  color: var(--ok);
}
.tag.off {
  background: var(--surface-2);
  color: var(--text-muted);
}
.actions {
  white-space: nowrap;
}
.actions .btn + .btn {
  margin-left: 6px;
}
.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.6);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}
.modal {
  background: var(--surface-1);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-pop);
  padding: var(--space-6);
  width: 420px;
  max-width: 92vw;
}
.modal h2 {
  margin: 0 0 var(--space-4);
  font-size: var(--fs-md);
}
.field {
  margin-bottom: var(--space-3);
}
.field label {
  display: block;
  font-size: var(--fs-sm);
  color: var(--text-secondary);
  margin-bottom: var(--space-1);
}
.field input,
.field select {
  width: 100%;
  box-sizing: border-box;
  padding: var(--space-2) 10px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--surface-input);
  color: var(--text-primary);
  font-size: var(--fs-base);
}
.field.row .checkbox {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--text-secondary);
}
.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-2);
  margin-top: var(--space-4);
}
</style>
