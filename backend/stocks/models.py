from django.db import models
from rest_framework.utils.encoders import JSONEncoder as DrfJSONEncoder


class AiProvider(models.Model):
    """LLM 服务商配置（OpenAI 兼容协议，一套客户端通吃 DeepSeek/Kimi/Qwen/GLM 等）

    api_key 落库前用 DJANGO_SECRET_KEY 派生密钥加密（stocks/ai/crypto.py），
    序列化输出只回尾四位脱敏。
    """
    name = models.CharField('名称', max_length=50)
    base_url = models.CharField('接口地址', max_length=200,
                                help_text='OpenAI 兼容 base_url，如 https://api.deepseek.com')
    api_key_encrypted = models.TextField('加密的 API Key')
    model = models.CharField('模型名', max_length=100)
    is_enabled = models.BooleanField('启用', default=True)
    # 多服务商选择/回退顺序（AIX-07）：数字越小越优先，相同时按录入顺序
    priority = models.IntegerField('优先级', default=100,
                                   help_text='数字越小越优先；相同时按录入顺序')
    # 请求参数风格（AIX-07）：auto 按模型名判断；推理模型不传 temperature，
    # OpenAI o 系列/gpt-5 还要把 max_tokens 换成 max_completion_tokens
    PARAM_STYLE_AUTO = 'auto'
    PARAM_STYLE_STANDARD = 'standard'
    PARAM_STYLE_REASONING = 'reasoning'
    PARAM_STYLE_OPENAI_REASONING = 'openai_reasoning'
    PARAM_STYLE_CHOICES = [
        (PARAM_STYLE_AUTO, '自动（按模型名判断）'),
        (PARAM_STYLE_STANDARD, '标准（temperature + max_tokens）'),
        (PARAM_STYLE_REASONING, '推理模型（不传 temperature）'),
        (PARAM_STYLE_OPENAI_REASONING, 'OpenAI 推理（max_completion_tokens）'),
    ]
    param_style = models.CharField('参数风格', max_length=20, choices=PARAM_STYLE_CHOICES,
                                   default=PARAM_STYLE_AUTO)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = 'AI 服务商'
        verbose_name_plural = 'AI 服务商'
        # 与调用时的选择/回退顺序一致：启用的在前，再按优先级、录入顺序
        ordering = ['-is_enabled', 'priority', 'id']

    def __str__(self):
        return f"{self.name} ({self.model})"


class AiCallLog(models.Model):
    """AI 调用流水：用于同股冷却与每日调用上限节流（防 Basic Auth 泄露后额度被烧）"""
    PURPOSE_ANALYSIS = 'analysis'
    PURPOSE_SCREENER_TRANSLATE = 'screener_translate'
    PURPOSE_SCREENER_COMMENT = 'screener_comment'
    PURPOSE_CHOICES = [
        (PURPOSE_ANALYSIS, '个股分析'),
        (PURPOSE_SCREENER_TRANSLATE, '选股条件翻译'),
        (PURPOSE_SCREENER_COMMENT, '选股结果点评'),
    ]

    provider = models.ForeignKey(
        AiProvider, on_delete=models.SET_NULL, null=True, verbose_name='服务商'
    )
    stock = models.ForeignKey(
        'Stock', on_delete=models.SET_NULL, null=True, blank=True, verbose_name='股票'
    )
    purpose = models.CharField('用途', max_length=30, choices=PURPOSE_CHOICES)
    STATUS_PENDING = 'pending'
    STATUS_SUCCESS = 'success'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, '进行中'),
        (STATUS_SUCCESS, '成功'),
        (STATUS_FAILED, '失败'),
    ]

    success = models.BooleanField('成功', default=True)
    # 调用状态（AIX-06）：占位流水先记 pending，回填为 success/failed；
    # 节流的同股冷却只算 pending + success，跨进程也能看到"进行中"
    status = models.CharField('状态', max_length=10, choices=STATUS_CHOICES,
                              default=STATUS_SUCCESS, db_index=True)
    prompt_tokens = models.IntegerField('输入 tokens', null=True, blank=True)
    completion_tokens = models.IntegerField('输出 tokens', null=True, blank=True)
    # 可观测性字段（AIX-08）：均可空，旧行与未知值保持 NULL，不拿 0 冒充
    model = models.CharField('模型名', max_length=100, null=True, blank=True)
    duration_ms = models.PositiveIntegerField('耗时(毫秒)', null=True, blank=True)
    error_reason = models.CharField('失败原因', max_length=200, null=True, blank=True,
                                    help_text='失败时的简短原因，写入前截断到 200 字')
    total_tokens = models.IntegerField('总 tokens', null=True, blank=True)
    cost = models.DecimalField('估算费用', max_digits=12, decimal_places=6, null=True, blank=True,
                               help_text='按服务商计价币种估算；无单价配置时为空')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = 'AI 调用记录'
        verbose_name_plural = 'AI 调用记录'
        ordering = ['-created_at']
        # 节流按 created_at 计当日次数、按 (stock, purpose, created_at) 查冷却，
        # 清理任务按 created_at 删旧行（PERF-10）
        indexes = [
            models.Index(fields=['created_at'], name='aicalllog_created_idx'),
            models.Index(fields=['stock', 'purpose', 'created_at'], name='aicalllog_stock_purpose_idx'),
        ]


class AiJob(models.Model):
    """AI 后台任务（AIX-08 收尾：原进程内存队列落库）。

    视图同步完成校验与额度预占后写一行 pending 任务并返回 202 + job_id；
    Web 进程内的后台线程用条件 UPDATE 抢占（pending→running，多 worker 不重复执行），
    结果与原 HTTP 状态码写回本表，前端轮询 /api/ai/jobs/<job_id>/ 读取。
    进程重启后 pending 任务由任一 worker 继续执行；running 超过租约的按中断标失败。
    """
    STATUS_PENDING = 'pending'
    STATUS_RUNNING = 'running'
    STATUS_DONE = 'done'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_PENDING, '排队中'),
        (STATUS_RUNNING, '执行中'),
        (STATUS_DONE, '完成'),
        (STATUS_FAILED, '失败'),
    ]

    job_id = models.CharField('任务 ID', max_length=32, unique=True)
    kind = models.CharField('任务类型', max_length=30)
    # 执行所需参数（提示词消息、占位流水 id 等）；结果按 DRF 的编码规则存，轮询返回与同步接口同形
    params = models.JSONField('参数', default=dict, encoder=DrfJSONEncoder)
    status = models.CharField('状态', max_length=10, choices=STATUS_CHOICES,
                              default=STATUS_PENDING)
    http_status = models.PositiveSmallIntegerField('结果状态码', null=True, blank=True)
    result = models.JSONField('结果', null=True, blank=True, encoder=DrfJSONEncoder)
    error = models.CharField('失败原因', max_length=200, null=True, blank=True)
    # 认领者（主机:进程:随机串）与租约到期时刻：租约过期仍是 running 视为执行进程已退出
    owner = models.CharField('执行者', max_length=80, null=True, blank=True)
    lease_until = models.DateTimeField('租约到期', null=True, blank=True)
    attempts = models.PositiveSmallIntegerField('认领次数', default=0)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    started_at = models.DateTimeField('开始时间', null=True, blank=True)
    finished_at = models.DateTimeField('结束时间', null=True, blank=True)

    class Meta:
        verbose_name = 'AI 后台任务'
        verbose_name_plural = 'AI 后台任务'
        ordering = ['id']
        # 认领按 (status, id) 取最早的 pending；清理按 created_at 删旧行
        indexes = [
            models.Index(fields=['status', 'id'], name='aijob_status_idx'),
            models.Index(fields=['created_at'], name='aijob_created_idx'),
        ]

    def __str__(self):
        return f"{self.kind} {self.job_id} ({self.status})"


class StockGroup(models.Model):
    """自选股分组；股票可不分组（group 为空）。删除分组时股票自动变回未分组。"""
    name = models.CharField('分组名称', max_length=50, unique=True)
    order = models.IntegerField('显示顺序', default=0)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = '自选分组'
        verbose_name_plural = '自选分组'
        ordering = ['order', 'id']

    def __str__(self):
        return self.name


class Stock(models.Model):
    """关注的股票"""
    code = models.CharField('股票代码', max_length=10, unique=True)
    name = models.CharField('股票名称', max_length=50, blank=True, default='')
    is_active = models.BooleanField('是否监控中', default=True)
    group = models.ForeignKey(
        StockGroup, on_delete=models.SET_NULL,
        null=True, blank=True, related_name='stocks', verbose_name='分组',
    )
    # 可选持仓成本：填了才参与看板盈亏统计（None 表示纯观察，不算钱）
    cost_price = models.DecimalField('成本价', max_digits=10, decimal_places=3, null=True, blank=True)
    quantity = models.IntegerField('持股数(股)', null=True, blank=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = '关注股票'
        verbose_name_plural = '关注股票'
        ordering = ['code']

    def __str__(self):
        return f"{self.code} {self.name}"


class MarketDailySnapshot(models.Model):
    """市场日度快照：收盘后把当日关键横截面落库一行，用于多日趋势指标。

    数据诚信：只存上游当日真实返回；某天上游不可用就没有该行，
    多日指标按「窗口内快照齐全才算数」计算，绝不拿 0 或旧值补天。
    """
    KIND_INDUSTRY_FF = 'industry_ff'
    KIND_CONCEPT_FF = 'concept_ff'
    KIND_ETF_SHARE = 'etf_share'
    KIND_MARKET_FF = 'market_ff'
    KIND_CHOICES = [
        (KIND_INDUSTRY_FF, '行业资金流'),
        (KIND_CONCEPT_FF, '概念资金流'),
        (KIND_ETF_SHARE, 'ETF份额'),
        (KIND_MARKET_FF, '大盘主力资金流'),
    ]

    kind = models.CharField('快照类型', max_length=30, choices=KIND_CHOICES)
    trade_date = models.DateField('交易日期')
    payload = models.JSONField('快照数据')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)
    # 同日重跑 update_or_create 会覆盖 payload：读方据此判断快照是否变化（PERF-07）
    updated_at = models.DateTimeField('更新时间', auto_now=True)

    class Meta:
        verbose_name = '市场日度快照'
        verbose_name_plural = '市场日度快照'
        ordering = ['-trade_date']
        constraints = [
            models.UniqueConstraint(fields=['kind', 'trade_date'], name='uniq_snapshot_kind_day'),
        ]

    def __str__(self):
        return f"{self.kind} {self.trade_date}"


class PriceAlert(models.Model):
    """自选股价格提醒规则（收盘汇总与盘中任务顺带评估，无独立轮询）"""
    PRICE_ABOVE = 'price_above'
    PRICE_BELOW = 'price_below'
    DAILY_PCT_ABOVE = 'daily_pct_above'
    DAILY_PCT_BELOW = 'daily_pct_below'
    RULE_CHOICES = [
        (PRICE_ABOVE, '价格上穿'),
        (PRICE_BELOW, '价格下穿'),
        (DAILY_PCT_ABOVE, '日涨幅达到'),
        (DAILY_PCT_BELOW, '日跌幅达到'),
    ]

    stock = models.ForeignKey(
        Stock, on_delete=models.CASCADE, related_name='alerts', verbose_name='股票'
    )
    rule_type = models.CharField('规则类型', max_length=30, choices=RULE_CHOICES)
    threshold = models.DecimalField('阈值', max_digits=12, decimal_places=4)
    note = models.CharField('备注', max_length=100, blank=True, default='')
    is_active = models.BooleanField('启用', default=True)
    last_triggered_at = models.DateTimeField('最近触发时间', null=True, blank=True)
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = '价格提醒'
        verbose_name_plural = '价格提醒'
        ordering = ['stock__code', 'id']

    def __str__(self):
        return f"{self.stock.code} {self.get_rule_type_display()} {self.threshold}"


class AlertEvent(models.Model):
    """提醒触发记录；同一规则同一交易日只触发一次（trade_date 去重）"""
    alert = models.ForeignKey(
        PriceAlert, on_delete=models.CASCADE, related_name='events', verbose_name='提醒规则'
    )
    stock = models.ForeignKey(
        Stock, on_delete=models.SET_NULL, null=True, verbose_name='股票'
    )
    message = models.CharField('提醒内容', max_length=200)
    trade_date = models.DateField('触发交易日')
    is_read = models.BooleanField('已读', default=False)
    created_at = models.DateTimeField('触发时间', auto_now_add=True)

    class Meta:
        verbose_name = '提醒记录'
        verbose_name_plural = '提醒记录'
        ordering = ['-created_at']
        # 库级保证同规则同日只一条，防并发评估重复触发（PERF-06）
        constraints = [
            models.UniqueConstraint(fields=['alert', 'trade_date'], name='uniq_alert_day'),
        ]
        # 评估时按当日取已触发规则、列表按未读筛选（PERF-10）
        indexes = [
            models.Index(fields=['trade_date', 'is_read'], name='alertevent_day_read_idx'),
        ]

    def __str__(self):
        return f"{self.message} ({self.trade_date})"


class ScreenerPreset(models.Model):
    """条件选股预设：保存结构化条件 spec，供一键重跑（单用户系统，无归属字段）"""
    name = models.CharField('预设名称', max_length=50, unique=True)
    spec = models.JSONField('筛选条件')
    created_at = models.DateTimeField('创建时间', auto_now_add=True)

    class Meta:
        verbose_name = '选股预设'
        verbose_name_plural = '选股预设'
        ordering = ['name']

    def __str__(self):
        return self.name


class DailyQuote(models.Model):
    """每日行情数据（含最高/最低点精确时间）"""
    stock = models.ForeignKey(
        Stock, on_delete=models.CASCADE,
        related_name='daily_quotes', verbose_name='股票'
    )
    trade_date = models.DateField('交易日期')

    # 价格类字段 3 位小数：ETF/LOF 报价精确到 0.001 元，2 位会被舍入失真（DAT-11）
    open_price = models.DecimalField('开盘价', max_digits=10, decimal_places=3)
    close_price = models.DecimalField('收盘价', max_digits=10, decimal_places=3)
    high_price = models.DecimalField('最高价', max_digits=10, decimal_places=3)
    low_price = models.DecimalField('最低价', max_digits=10, decimal_places=3)

    high_time = models.DateTimeField('最高点时间', null=True, blank=True)
    low_time = models.DateTimeField('最低点时间', null=True, blank=True)

    # 计算字段
    open_close_diff = models.DecimalField(
        '收盘-开盘差值', max_digits=10, decimal_places=3
    )
    open_close_pct = models.DecimalField(
        '收盘-开盘百分比', max_digits=8, decimal_places=4
    )
    high_low_diff = models.DecimalField(
        '最高-最低差值', max_digits=10, decimal_places=3
    )
    high_low_pct = models.DecimalField(
        '最高-最低百分比', max_digits=8, decimal_places=4
    )

    # 相对昨收的涨跌
    prev_close = models.DecimalField('昨收价', max_digits=10, decimal_places=3, null=True, blank=True)
    change_diff = models.DecimalField('涨跌额', max_digits=10, decimal_places=3, null=True, blank=True)
    change_pct = models.DecimalField('涨跌幅', max_digits=8, decimal_places=4, null=True, blank=True)

    # 单位约定：成交量「股」、成交额「元」（各数据源在适配层换算，见 datasources/）
    volume = models.BigIntegerField('成交量(股)', null=True, blank=True)
    turnover = models.DecimalField(
        '成交额(元)', max_digits=15, decimal_places=2, null=True, blank=True
    )
    # 实际数据来源（eastmoney/sina/baostock/tencent）；空串为 0009 迁移前的存量行，来源未知
    source = models.CharField('数据来源', max_length=16, blank=True, default='')
    # 是否为收盘后的最终日 K（DAT-13）：盘中拉到的当日 bar 为 False，收盘汇总后置 True；
    # 存量行默认 True。探测器/选股/回看等需要完整日 K 的读方应过滤 is_final=True
    is_final = models.BooleanField('已收盘', default=True)

    class Meta:
        verbose_name = '每日行情'
        verbose_name_plural = '每日行情'
        ordering = ['-trade_date']
        constraints = [
            models.UniqueConstraint(fields=['stock', 'trade_date'], name='uniq_quote_stock_day'),
        ]

    def __str__(self):
        return f"{self.stock.code} {self.trade_date}"

    def compute_derived_fields(self):
        """计算差值和百分比"""
        self.open_close_diff = self.close_price - self.open_price
        self.open_close_pct = (
            self.open_close_diff / self.open_price * 100
            if self.open_price else 0
        )
        self.high_low_diff = self.high_price - self.low_price
        self.high_low_pct = (
            self.high_low_diff / self.low_price * 100
            if self.low_price else 0
        )
        if self.prev_close is not None:
            self.change_diff = self.close_price - self.prev_close
            self.change_pct = (
                self.change_diff / self.prev_close * 100
                if self.prev_close else 0
            )


class MinuteBar(models.Model):
    """分钟K线数据（用于推算最高/最低点精确时间）"""
    stock = models.ForeignKey(
        Stock, on_delete=models.CASCADE,
        related_name='minute_bars', verbose_name='股票'
    )
    datetime = models.DateTimeField('分钟时间戳')
    open = models.DecimalField('开盘价', max_digits=10, decimal_places=3)
    close = models.DecimalField('收盘价', max_digits=10, decimal_places=3)
    high = models.DecimalField('最高价', max_digits=10, decimal_places=3)
    low = models.DecimalField('最低价', max_digits=10, decimal_places=3)
    volume = models.BigIntegerField('成交量(股)', null=True, blank=True)
    turnover = models.DecimalField(
        '成交额(元)', max_digits=15, decimal_places=2, null=True, blank=True
    )
    source = models.CharField('数据来源', max_length=16, blank=True, default='')
    # bar 周期（分钟）：东财/新浪为 1，BaoStock 兜底为 5；同一交易日只保留一种周期
    freq = models.PositiveSmallIntegerField('周期(分钟)', default=1)

    class Meta:
        verbose_name = '分钟K线'
        verbose_name_plural = '分钟K线'
        ordering = ['datetime']
        # bulk_create(update_conflicts) 依赖此唯一约束
        constraints = [
            models.UniqueConstraint(fields=['stock', 'datetime'], name='uniq_minutebar_stock_dt'),
        ]

    def __str__(self):
        return f"{self.stock.code} {self.datetime}"
