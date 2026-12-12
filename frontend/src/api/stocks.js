import axios from 'axios'
import { errorMessage, isCanceled } from '../utils/errorMessage.js'
import { fetchAllPages, unwrapEnvelope, withEnvelope } from './envelope.js'

const api = axios.create({
  baseURL: '/api',
  timeout: 15000,
  // 后端据此区分前端 XHR 与跨站表单提交（SEC-03），勿删
  headers: { 'X-Requested-With': 'XMLHttpRequest' },
})

// 统一错误文案（FEF-07）：给每个失败请求挂上 err.userMessage，
// 区分 DRF detail/校验对象、nginx HTML 网关页、超时、429 等，
// 避免页面显示 [object Object] 或整页 HTML。主动取消的请求不挂文案。
api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err && !isCanceled(err)) err.userMessage = errorMessage(err)
    return Promise.reject(err)
  },
)

// 列表接口统一请求 ?envelope=1 并在这里解包（ARC-04）：返回的 res.data 仍是条目数组，
// 组件无需改动；分页 / meta（如截断标记）从 res.envelope 读取。
function getItems(url, { params, ...config } = {}) {
  return api.get(url, { ...config, params: withEnvelope(params) }).then(unwrapEnvelope)
}

// 自选列表一页最多取这么多（后端上限 1000），超出时按 total_pages 逐页取齐，不截断
const STOCK_LIST_PAGE_SIZE = 1000

// 股票相关 API
// 读接口最后一个参数可传 { signal }（AbortController），用于取消过期请求（FEF-06）
export const stockApi = {
  // 获取关注列表（全量：后端分页，这里逐页取齐）
  getList({ signal } = {}) {
    return fetchAllPages((page) =>
      getItems('/stocks/', { params: { page, page_size: STOCK_LIST_PAGE_SIZE }, signal }),
    )
  },

  // 单只关注详情
  get(id, { signal } = {}) {
    return api.get(`/stocks/${id}/`, { signal })
  },

  // 添加关注
  add(code, name = '') {
    return api.post('/stocks/', { code, name })
  },

  // 搜索股票（代码或名称）
  search(keyword, { signal } = {}) {
    return getItems('/stocks/search/', { params: { q: keyword }, signal })
  },

  // 取消关注
  remove(id) {
    return api.delete(`/stocks/${id}/`)
  },

  // 更新关注项（持仓成本价 / 持股数等）
  update(id, data) {
    return api.patch(`/stocks/${id}/`, data)
  },

  // 获取日K数据
  getDaily(id, params = {}, { signal } = {}) {
    return getItems(`/stocks/${id}/daily/`, { params, signal })
  },

  // 获取最新一天行情
  getDailyLatest(id, { signal } = {}) {
    return api.get(`/stocks/${id}/daily/latest/`, { signal })
  },

  // 获取分钟K线
  getMinutes(id, params = {}, { signal } = {}) {
    return getItems(`/stocks/${id}/minutes/`, { params, signal })
  },

  // 手动拉取单只股票数据（后台任务，立即返回）
  fetchStock(id) {
    return api.post(`/stocks/${id}/fetch/`)
  },

  // 手动拉取所有股票数据（后台任务，立即返回）
  fetchAll() {
    return api.post('/stocks/fetch-all/')
  },

  // 后台拉取任务状态
  fetchStatus({ signal } = {}) {
    return api.get('/stocks/fetch-status/', { signal })
  },
}

// Dashboard
export const dashboardApi = {
  get({ signal } = {}) {
    return getItems('/dashboard/', { signal })
  },
}

// 市场数据（指数 / 资金 / ETF 等，外部源可能较慢）
const marketTimeout = { timeout: 60000 }

export const marketApi = {
  getOverview({ signal } = {}) {
    return api.get('/market/', { ...marketTimeout, signal })
  },
  getTrend(params = {}, { signal } = {}) {
    return api.get('/market/trend/', { ...marketTimeout, params, signal })
  },
  getSectors(params = {}, { signal } = {}) {
    return api.get('/market/sectors/', { ...marketTimeout, params, signal })
  },
  getNationalEtf({ signal } = {}) {
    return api.get('/market/national-etf/', { ...marketTimeout, signal })
  },
  // 区间资金流向需逐只拉取 18 只 ETF 的历史资金流，冷启动较慢；
  // params 传 { period } 或 { start, end }（自定义区间）
  getNationalEtfFlow(params = {}, { signal } = {}) {
    return api.get('/market/national-etf/flow/', { timeout: 110000, params, signal })
  },
  getEtfRadar(params = {}, { signal } = {}) {
    return api.get('/market/etf-radar/', { ...marketTimeout, params, signal })
  },
  getEtfDetail(code, params = {}, { signal } = {}) {
    return api.get(`/market/etfs/${code}/`, { ...marketTimeout, params, signal })
  },
  // 个股两融余额（交易所官方披露，T+1；非两融标的如实降级）
  getStockMargin(code, { signal } = {}) {
    return api.get(`/market/stock-margin/${code}/`, { ...marketTimeout, signal })
  },
  // 大盘主力资金流区间聚合（上游仅约 120 个交易日，超出会标 truncated）
  getMarketFlow(params = {}, { signal } = {}) {
    return api.get('/market/market-flow/', { ...marketTimeout, params, signal })
  },
  // 北向资金净买额区间聚合
  getNorthbound(params = {}, { signal } = {}) {
    return api.get('/market/northbound/', { ...marketTimeout, params, signal })
  },
  getInstitutions(code, { signal } = {}) {
    const params = code ? { code } : {}
    return api.get('/market/institutions/', { ...marketTimeout, params, signal })
  },
}

// 策略中心（四层个人投研体系）
export const strategyApi = {
  // L1 宏观水位：股债性价比 ERP + 宽基估值分位 + 历史前瞻赔率
  getMacro(params = {}, { signal } = {}) {
    return api.get('/strategy/macro/', { ...marketTimeout, params, signal })
  },
  // L2 中观风控：市场宽度（新高新低）+ 行业成交额拥挤度 + 宽基 ETF 份额异动
  getRisk(params = {}, { signal } = {}) {
    return api.get('/strategy/risk/', { ...marketTimeout, params, signal })
  },
  // L3 跨资产 ETF 配置：全天候逆波动率底仓 + 双动量卫星参考 + 无前视回测
  getEtfAllocation(params = {}, { signal } = {}) {
    return api.get('/strategy/etf-allocation/', { ...marketTimeout, params, signal })
  },
  // L4 业绩超预期（PEAD）+ 质量滤网
  getPead(params = {}, { signal } = {}) {
    return api.get('/strategy/pead/', { ...marketTimeout, params, signal })
  },
  // L4 单股业绩公告 AI 拆解（后台任务排队，202 + job_id）
  analyzePeadAsync(payload, { signal } = {}) {
    return api.post('/strategy/pead/ai-analyze/?async=1', payload, { timeout: 30000, signal })
  },
}

// 自选分组
export const groupApi = {
  list({ signal } = {}) {
    return getItems('/stock-groups/', { signal })
  },
  create(name) {
    return api.post('/stock-groups/', { name })
  },
  update(id, data) {
    return api.patch(`/stock-groups/${id}/`, data)
  },
  remove(id) {
    return api.delete(`/stock-groups/${id}/`)
  },
}

// 价格提醒
export const alertApi = {
  // 规则列表（含未读提醒数）
  list({ signal } = {}) {
    return api.get('/alerts/', { signal })
  },
  create(data) {
    return api.post('/alerts/', data)
  },
  update(id, data) {
    return api.patch(`/alerts/${id}/`, data)
  },
  remove(id) {
    return api.delete(`/alerts/${id}/`)
  },
  // 触发记录（最近 100 条，res.envelope.meta.truncated 表示还有更早的）；params 传 { unread: 1 } 只看未读
  events(params = {}, { signal } = {}) {
    return getItems('/alerts/events/', { params, signal })
  },
  // 标记已读；data 传 { ids: [...] } 或 {} 全部已读
  markRead(data = {}) {
    return api.post('/alerts/events/read/', data)
  },
}

// 条件选股预设
export const presetApi = {
  list({ signal } = {}) {
    return getItems('/screener/presets/', { signal })
  },
  create(name, spec) {
    return api.post('/screener/presets/', { name, spec })
  },
  remove(id) {
    return api.delete(`/screener/presets/${id}/`)
  },
}

// AI 功能（LLM 调用较慢，单独放宽超时）；可传 { signal } 取消进行中的请求（AIX-05）
const aiTimeout = { timeout: 120000 }

export const aiApi = {
  // AI 服务商配置 CRUD
  listProviders() {
    return api.get('/ai-providers/')
  },
  createProvider(data) {
    return api.post('/ai-providers/', data)
  },
  updateProvider(id, data) {
    return api.patch(`/ai-providers/${id}/`, data)
  },
  deleteProvider(id) {
    return api.delete(`/ai-providers/${id}/`)
  },
  testProvider(id) {
    return api.post(`/ai-providers/${id}/test/`, {}, { timeout: 30000 })
  },

  // 个股 AI 分析（按需触发）
  analyzeStock(id, { signal } = {}) {
    return api.post(`/stocks/${id}/ai-analysis/`, {}, { ...aiTimeout, signal })
  },

  // 个股 AI 分析（后台排队）：返回 202 + job_id，再用 aiJob 轮询结果；请求本身很快
  analyzeStockAsync(id, { signal } = {}) {
    return api.post(`/stocks/${id}/ai-analysis/?async=1`, {}, { timeout: 30000, signal })
  },

  // 查询 AI 后台任务状态与结果
  aiJob(jobId, { signal } = {}) {
    return api.get(`/ai/jobs/${encodeURIComponent(jobId)}/`, { timeout: 30000, signal })
  },

  // 结构化条件选股（不调 LLM，快速）
  screener(spec, { signal } = {}) {
    return api.post('/screener/', spec, { timeout: 30000, signal })
  },

  // 自然语言选股：LLM 翻译成条件后执行
  screenerAi(query, { signal } = {}) {
    return api.post('/screener/ai/', { query }, { ...aiTimeout, signal })
  },

  // 对筛选结果做 AI 点评
  screenerComment(query, results, { signal } = {}) {
    return api.post('/screener/ai/comment/', { query, results }, { ...aiTimeout, signal })
  },

  // 自然语言选股 / AI 点评（后台排队）：返回 202 + job_id，再用 aiJob 轮询结果
  screenerAiAsync(query, { signal } = {}) {
    return api.post('/screener/ai/?async=1', { query }, { timeout: 30000, signal })
  },
  screenerCommentAsync(query, results, { signal } = {}) {
    return api.post('/screener/ai/comment/?async=1', { query, results }, { timeout: 30000, signal })
  },
}

export default api
