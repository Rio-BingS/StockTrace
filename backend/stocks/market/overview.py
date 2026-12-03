"""聚合入口：行情总览、指数走势与收盘后缓存预热。"""

from __future__ import annotations

import logging
import time

from ._cache import _now_str
from ._sources import get_source_health
from .flows import fetch_hsgt_flow, fetch_market_activity, fetch_market_fund_flow_hist
from .indices import fetch_index_trend, fetch_index_valuations, fetch_major_indices
from .sectors import _sector_payload, fetch_concept_fund_flow
from .sentiment import fetch_margin_balance, fetch_zt_sentiment

logger = logging.getLogger(__name__)


def get_market_overview():
    """数据首页：指数 + 资金情绪摘要（不拉重型 ETF 全表）。"""
    indices = fetch_major_indices()
    hsgt = fetch_hsgt_flow()
    activity = fetch_market_activity()
    fund_hist = fetch_market_fund_flow_hist(days=30)
    concept_items = fetch_concept_fund_flow()
    concept = _sector_payload(concept_items, 'concept', page=1, page_size=8)

    north_net = 0.0
    north_has = False
    for row in hsgt:
        if row.get('direction') == '北向' and row.get('net_buy') is not None:
            north_net += row['net_buy']
            north_has = True

    return {
        'updated_at': _now_str(),
        'indices': indices,
        'valuations': fetch_index_valuations(),
        'zt_sentiment': fetch_zt_sentiment(),
        'margin_balance': fetch_margin_balance(),
        'fund': {
            'hsgt': hsgt,
            'northbound_net_buy': north_net if north_has else None,
            'activity': activity,
            'main_hist': fund_hist,
            'concept': concept,
        },
        'modules': [
            {
                'key': 'trend',
                'title': '全市场走势',
                'desc': '上证/深成/创业板/沪深300/科创50 归一化对比',
                'path': '/market/trend',
            },
            {
                'key': 'sectors',
                'title': '板块资金轮动',
                'desc': '行业与概念资金净流入/流出排行',
                'path': '/market/sectors',
            },
            {
                'key': 'institutions',
                'title': '机构持仓',
                'desc': '国内外机构持股变化、北向资金与个股机构明细',
                'path': '/market/institutions',
            },
            {
                'key': 'national-etf',
                'title': '国家队相关 ETF 观察',
                'desc': '宽基与政策相关 ETF 观察名单（非官方持仓）',
                'path': '/market/national-etf',
            },
            {
                'key': 'etf-radar',
                'title': 'ETF 份额雷达',
                'desc': '份额规模、主力净流入/流出与涨跌榜',
                'path': '/market/etf-radar',
            },
        ],
        'sources_health': get_source_health(),
    }


def get_market_trend(days=120, start=None, end=None):
    return {
        'updated_at': _now_str(),
        **fetch_index_trend(days=days, start=start, end=end),
    }


def warm_post_close_lagging():
    """
    收盘后降频落库与自检（BE-H1）。

    调度器运行在独立进程（stocktrace-scheduler）中，与 Gunicorn 不共享进程内内存缓存；
    此处只执行持久化到 MarketDailySnapshot 的快照抓取与自检告警，避免在调度进程内
    空耗 1H2G 内存与上游配额去预热 Web 不可见的本地 OrderedDict。
    """
    started = time.time()
    logger.info("收盘后日度快照落库与自检开始")

    try:
        from . import snapshots
        saved = snapshots.save_daily_snapshots()
        logger.info("日度快照落库: %s", saved)
    except Exception as e:  # 边界：落库失败只降级，不影响自检与后续调度
        logger.warning("日度快照落库失败: %s", e, exc_info=True)

    # 快照自检：缺 kind/行数不足/沪深覆盖不全时推送告警（每自然日最多推一次，避免 30 分钟轮询刷屏）
    try:
        from django.utils import timezone as _tz

        from ..alerts import push_message
        from ._cache import cache_get, cache_set
        from . import snapshots

        missing = snapshots.verify_daily_snapshots()
        if missing:
            key = f"snapshot_alert_{_tz.localdate().isoformat()}"
            if cache_get(key, 86400) is None:
                cache_set(key, missing)
                logger.warning("日度快照自检缺失: %s", missing)
                push_message(
                    'StockTrace 快照自检告警',
                    f"{_tz.localdate()} 快照缺失或行数不足: {', '.join(missing)}\n"
                    '（大盘/板块资金流可能受上游影响，详见 /api/market/ sources_health）',
                )
    except Exception as e:  # 边界：自检失败只降级
        logger.warning("快照自检失败: %s", e, exc_info=True)

    logger.info("收盘后日度快照任务结束，耗时 %.1fs", time.time() - started)
