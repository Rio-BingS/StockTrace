# StockTrace

个人用 A 股自选股监控面板 + 行情中心。后端 Django REST + SQLite，前端 Vue 3 + ECharts，部署在一台 1H2G 的小 VPS 上（Nginx + Gunicorn + systemd + Cloudflare，访问控制走 Nginx HTTP Basic Auth）。

## 功能

**自选监控与提醒**

- 按代码/名称搜索添加关注，支持自定义自选分组与持仓成本/盈亏统计，添加即后台轻量拉取（不阻塞）
- 可折叠表格：实时价格、相对开盘的涨跌（`open_close_pct` 口径）与个股两融明细
- 日 K 蜡烛图 + 当日分钟走势（局部极值检测，1% 振幅阈值），点击 K 线柱切换对应日期走势
- 价格/涨跌幅提醒（盘中与收盘自动评估，支持可选 Webhook 外发推送）

**AI 分析与条件选股（`/screener`、`/settings`）**

- OpenAI 兼容多服务商配置（Fernet 独立加密、按优先级自动回退、连接层固定 IP 防 SSRF）
- 个股 AI 分析（支持 `?async=1` 落库后台排队）
- 结构化条件选股（支持预设保存与内置策略）+ 自然语言 AI 翻译选股条件与结果点评

**策略中心（`/strategy`）**

- **宏观水位 (ERP)**：10Y 国债收益率 vs 宽基盈利收益率股债性价比、5 年无前视分位与历史前瞻赔率统计
- **中观风控**：全市场 20/60/120 日新高新低宽度、同花顺 90 行业成交额集中度拥挤度与宽基 ETF 份额异动联动
- **ETF 配置**：基于腾讯前复权日线的跨资产全天候逆波动率底仓 + 双动量卫星参考与无前视回测
- **业绩超预期 (PEAD)**：东财业绩预告 / 正式财报双模式筛选、ROE/现金流/扣非背离/低基数排雷与按需 AI 公告拆解

**行情中心（`/market`）**

| 路径 | 说明 |
|------|------|
| `/market` | 数据首页：主要指数 + 宽基估值分位 + 北向/涨跌家数 + 涨停池情绪 + 两融余额 + 概念摘要 + 主力净流入 |
| `/market/trend` | 多指数归一化走势对比 |
| `/market/sectors` | 行业/概念板块资金轮动（当日同花顺横截面 + 5/10/20 日快照累计） |
| `/market/institutions` | 机构持仓（按股/按机构/北向/个股明细，可选 `?code=`） |
| `/market/national-etf` | 国家队相关 ETF 观察（研究名单，非官方持仓）与区间资金流 |
| `/market/etf-radar` | ETF 份额规模、主力流入流出、涨跌榜与定报持有人结构 |

行情 API 统一返回 `meta`（来源、源数据日期、抓取时间、缓存状态、免责声明）；未知字段返回 `null`，不伪装为 `0`。

## 数据边界

- 板块资金是当日聚合强弱指标，不代表板块之间真实资金转移路径；当日横截面来自同花顺（东财板块接口对境外不可用），5/10/20 日轮动只由日度快照累加供数（2026-09 起积累中），窗口不齐时如实显示不可用。
- ETF 雷达的「股票/宽基范围」是可审计的名称规则筛选，不是基金官方分类；单只 ETF 详情只按需拉取价格历史，历史源失败时保留当前快照并明确提示。
- 国家队 ETF 页面是维护的研究观察名单，不提供无可审计来源的持仓主体、权重或成本。
- 机构数据来自公开季报/股东披露与北向统计，有披露滞后。
- 外部源失败一律报 unavailable/stale 并降级到下一源（源冷却 + 顺序 failover），绝不合成数值。

## 开发

运行时：Python 3.12（`.python-version`）、Node.js 22 LTS ≥ 22.13（`frontend/.nvmrc`）。

```bash
# 后端：在仓库根目录建虚拟环境（只需一次）
python3.12 -m venv venv                   # Windows：py -3.12 -m venv venv
source venv/bin/activate                  # Linux/macOS
# source venv/Scripts/activate            # Windows Git Bash
# .\venv\Scripts\Activate.ps1           # Windows PowerShell
pip install -r backend/requirements-dev.txt

cd backend
# 本地必须带 DJANGO_DEBUG=true：缺省 DEBUG=False，且此时没有合规的 DJANGO_SECRET_KEY 会拒绝启动
export DJANGO_DEBUG=true                  # PowerShell：$env:DJANGO_DEBUG="true"
python manage.py migrate
python manage.py runserver 8000           # 8000 被占用时换端口，并让前端 VITE_API_TARGET 指过来
python manage.py test stocks              # 全部后端测试（会访问上游的用例已打桩）
python -m ruff check .

# 前端（另开终端）
cd frontend
npm ci
npm run dev                               # http://localhost:5173，/api 代理到 localhost:8000
# VITE_API_TARGET=http://localhost:8001 npm run dev   # 后端不在 8000 时
npm run lint && npm test && npm run build
```

目录速览：`backend/stocks/`（models / datasources+ingest+jobs 多源抓取与入库 / tasks 后台拉取 / views/ 接口包 / market/ 行情中心包 / strategy/ 四层策略包 / ai/ 与 screener/ AI 与选股包 / scheduler 定时任务）；`frontend/src/`（views / components / composables / api / utils）；`deploy/`（VPS 部署模板与 `DEPLOY.md`）。

定时任务（APScheduler，交易日才跑；生产由独立进程 `python manage.py run_scheduler` 运行）：08:50 盘前增量日线；09–14 点每 5 分钟分钟线；15:10 与 17:10 收盘汇总；15:30–21:00 每 30 分钟日度快照落库与自检告警；02:30 分钟线清理。

## 部署

1H2G VPS：Nginx + Gunicorn（1 worker 2 线程）+ systemd，Cloudflare Full (strict) SSL + Nginx 限流 + Basic Auth。模板与步骤见 [`deploy/DEPLOY.md`](deploy/DEPLOY.md)。

**版本号以仓库根目录 `VERSION` 文件为唯一来源**（SemVer）：后端读入 `settings.APP_VERSION` 并在 `/api/health/` 返回 `version`，前端构建时注入并显示在页脚，`frontend/package.json` 的 `version` 与之保持一致（有单测校验）。发版流程：CI 通过后，1) 同步修改 `VERSION` 与 `frontend/package.json`、`package-lock.json` 的版本号，提交 `chore: 发布 vX.Y.Z`；2) 在 main 上打注释标签 `git tag -a vX.Y.Z`；3) `git push --follow-tags`。fix 升修订号，feat 升次版本号，破坏性变更升主版本号。
