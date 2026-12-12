"""L2 中观风控：市场宽度（新高新低）+ 行业成交额拥挤度 + 宽基 ETF 份额异动联动。

定位（风控刹车片，而非短线预测）：
- 市场宽度：全 A 股 20/60/120 日新高与新低占比（乐咕乐股 500 交易日序列），用于识别
  极冷恐慌左侧区（<=15%~20%）与高位过热区（>=85%）；
- 行业拥挤度：同花顺 90 个行业当日成交额占全市场比例 + 行业内上涨家数占比，标出资金
  高度抱团赛道（Top 5 集中度与单行业高占比红灯），提示「只减不追、防踩踏」；
- 宽基 ETF 份额异动：直接复用本站已落库的官方/东财 ETF 份额日度快照对比结果，
  不新增上游请求，快照不足两日如实标不可用。
"""

from __future__ import annotations

import logging

import akshare as ak
import pandas as pd

from ..market._cache import _attach_meta, _cache_get_or_load, _to_float, cache_set
from ..market._sources import _safe_df_call
from ..market.etf import get_etf_share_signals

logger = logging.getLogger(__name__)

_RISK_TTL = 1800  # 30 分钟 + 交易日历保鲜
_BREADTH_HISTORY_DAYS = 120
_BREADTH_PCT_WINDOW = 250

# 行业横截面拥挤度阈值（单行业成交额占全市场总成交额百分比）
_CROWD_HIGH_PCT = 8.0
_CROWD_TOP3_PCT = 6.0
_CROWD_WARM_PCT = 4.0
_TOP5_CROWD_ALERT = 35.0

_DISCLAIMER = (
    '中观风控指标用于衡量市场广度与资金抱团拥挤度，辅助「防追高踩踏 / 观察极冷左侧」，'
    '并非短期涨跌预测。过热与极冷状态均可能持续钝化，请结合宏观水位与仓位纪律使用。'
)


def _ratio_pct(hi, lo):
    if hi is None or lo is None:
        return None
    total = hi + lo
    if total <= 0:
        return None
    return round(hi / total * 100.0, 1)


def classify_breadth_zone(hl20_ratio, hl60_ratio):
    """按 20 日 / 60 日新高占比判定市场宽度状态。"""
    if hl20_ratio is None and hl60_ratio is None:
        return {'code': 'unknown', 'label': '暂无数据', 'hint': '上游宽度数据不可用'}
    r60 = hl60_ratio if hl60_ratio is not None else hl20_ratio
    r20 = hl20_ratio if hl20_ratio is not None else hl60_ratio
    if r60 <= 20.0 or r20 <= 15.0:
        return {
            'code': 'ice',
            'label': '极冷恐慌',
            'hint': '多数个股创阶段新低，恐慌情绪集中释放，可纳入左侧分批观察区',
        }
    if r60 >= 85.0 and r20 >= 85.0:
        return {
            'code': 'overheat',
            'label': '高位过热',
            'hint': '新高占比处于极端高位，追高赔率显著下降，宜控制进攻仓位',
        }
    if r60 >= 55.0:
        return {
            'code': 'healthy',
            'label': '宽度健康',
            'hint': '新高个股占优，市场赚钱效应较好，可正常按既定规则持仓',
        }
    return {
        'code': 'weak',
        'label': '偏弱分化',
        'hint': '新低占比仍高或结构分化，宜精选防御方向、避免盲目追涨',
    }


def compute_breadth_metrics(rows, history_days=_BREADTH_HISTORY_DAYS):
    """纯计算：从新高新低日频记录计算宽度比率、近 1 年无前视分位与历史曲线。"""
    if not rows:
        return {'available': False, 'latest': None, 'series': [], 'message': '市场宽度数据暂不可用'}

    df = pd.DataFrame(rows)
    df['date_dt'] = pd.to_datetime(df['date'], errors='coerce')
    df = df.dropna(subset=['date_dt']).sort_values('date_dt').drop_duplicates('date_dt', keep='last')
    if df.empty:
        return {'available': False, 'latest': None, 'series': [], 'message': '市场宽度数据暂不可用'}

    series = []
    r20_hist = []
    r60_hist = []
    for _, r in df.iterrows():
        h20, l20 = _to_float(r.get('high20')), _to_float(r.get('low20'))
        h60, l60 = _to_float(r.get('high60')), _to_float(r.get('low60'))
        h120, l120 = _to_float(r.get('high120')), _to_float(r.get('low120'))
        close = _to_float(r.get('close'))
        r20 = _ratio_pct(h20, l20)
        r60 = _ratio_pct(h60, l60)
        r120 = _ratio_pct(h120, l120)
        if r20 is not None:
            r20_hist.append(r20)
        if r60 is not None:
            r60_hist.append(r60)

        w20 = r20_hist[-_BREADTH_PCT_WINDOW:]
        w60 = r60_hist[-_BREADTH_PCT_WINDOW:]
        pct20 = round(sum(1 for x in w20 if x <= r20) / len(w20) * 100.0, 1) if (r20 is not None and len(w20) >= 20) else None
        pct60 = round(sum(1 for x in w60 if x <= r60) / len(w60) * 100.0, 1) if (r60 is not None and len(w60) >= 20) else None

        series.append({
            'date': r['date_dt'].strftime('%Y-%m-%d'),
            'close': round(close, 2) if close is not None else None,
            'high20': int(h20) if h20 is not None else None,
            'low20': int(l20) if l20 is not None else None,
            'high60': int(h60) if h60 is not None else None,
            'low60': int(l60) if l60 is not None else None,
            'high120': int(h120) if h120 is not None else None,
            'low120': int(l120) if l120 is not None else None,
            'hl20_ratio': r20,
            'hl60_ratio': r60,
            'hl120_ratio': r120,
            'hl20_pct_1y': pct20,
            'hl60_pct_1y': pct60,
        })

    latest = dict(series[-1])
    latest['zone'] = classify_breadth_zone(latest['hl20_ratio'], latest['hl60_ratio'])
    return {
        'available': True,
        'latest': latest,
        'history_count': len(series),
        'series': series[-history_days:],
        'message': '',
    }


def compute_sector_crowding(rows, top_n=25):
    """纯计算：从行业汇总表计算成交额占比拥挤度、行业内上涨宽度与全市场集中度。"""
    if not rows:
        return {
            'available': False,
            'summary': None,
            'items': [],
            'crowded_items': [],
            'message': '行业成交额拥挤度暂不可用',
        }

    cleaned = []
    for r in rows:
        name = str(r.get('name') or '').strip()
        turnover = _to_float(r.get('turnover'))
        if not name or turnover is None or turnover < 0:
            continue
        up = _to_float(r.get('up_count'))
        down = _to_float(r.get('down_count'))
        up_int = int(up) if up is not None and up >= 0 else None
        down_int = int(down) if down is not None and down >= 0 else None
        up_ratio = _ratio_pct(up_int, down_int) if (up_int is not None and down_int is not None) else None
        cleaned.append({
            'name': name,
            'turnover': round(turnover, 2),  # 亿元（同花顺原口径）
            'change_pct': round(_to_float(r.get('change_pct')), 2) if _to_float(r.get('change_pct')) is not None else None,
            'net_flow': round(_to_float(r.get('net_flow')), 2) if _to_float(r.get('net_flow')) is not None else None,
            'up_count': up_int,
            'down_count': down_int,
            'up_ratio': up_ratio,
            'leader': str(r.get('leader') or '').strip(),
        })

    if not cleaned:
        return {
            'available': False,
            'summary': None,
            'items': [],
            'crowded_items': [],
            'message': '行业成交额数据为空',
        }

    # 按成交额降序排序，计算占比与集中度
    cleaned.sort(key=lambda x: x['turnover'], reverse=True)
    total_turnover = sum(x['turnover'] for x in cleaned)
    if total_turnover <= 0:
        return {
            'available': False,
            'summary': None,
            'items': [],
            'crowded_items': [],
            'message': '行业总成交额异常',
        }

    hhi = 0.0
    crowded_items = []
    for rank, item in enumerate(cleaned, start=1):
        share = item['turnover'] / total_turnover * 100.0
        item['rank'] = rank
        item['turnover_share'] = round(share, 2)
        hhi += share * share
        if share >= _CROWD_HIGH_PCT or (rank <= 3 and share >= _CROWD_TOP3_PCT):
            level = 'crowded'
            level_label = '高拥挤'
        elif share >= _CROWD_WARM_PCT:
            level = 'warm'
            level_label = '偏活跃'
        else:
            level = 'normal'
            level_label = '正常'
        item['crowd_level'] = level
        item['crowd_label'] = level_label
        if level == 'crowded':
            crowded_items.append(item)

    top5_share = round(sum(x['turnover_share'] for x in cleaned[:5]), 1)
    top10_share = round(sum(x['turnover_share'] for x in cleaned[:10]), 1)
    total_up = sum(x['up_count'] for x in cleaned if x['up_count'] is not None)
    total_down = sum(x['down_count'] for x in cleaned if x['down_count'] is not None)
    market_up_ratio = _ratio_pct(total_up, total_down) if (total_up + total_down) > 0 else None

    concentration_alert = top5_share >= _TOP5_CROWD_ALERT
    summary = {
        'industry_count': len(cleaned),
        'total_turnover': round(total_turnover, 1),
        'top5_share': top5_share,
        'top10_share': top10_share,
        'hhi': round(hhi, 1),
        'concentration_alert': concentration_alert,
        'concentration_label': '高度抱团' if concentration_alert else '分布均衡',
        'crowded_count': len(crowded_items),
        'total_up': total_up if (total_up + total_down) > 0 else None,
        'total_down': total_down if (total_up + total_down) > 0 else None,
        'market_up_ratio': market_up_ratio,
    }
    return {
        'available': True,
        'summary': summary,
        'crowded_items': crowded_items[:10],
        'items': cleaned[:top_n],
        'message': '',
    }


def _fetch_breadth_rows():
    df = _safe_df_call(ak.stock_a_high_low_statistics, symbol='all', source_name='lg_high_low_all')
    if df is None or df.empty or 'date' not in df.columns:
        return []
    out = []
    for _, r in df.iterrows():
        out.append({
            'date': str(r.get('date'))[:10],
            'close': r.get('close'),
            'high20': r.get('high20'),
            'low20': r.get('low20'),
            'high60': r.get('high60'),
            'low60': r.get('low60'),
            'high120': r.get('high120'),
            'low120': r.get('low120'),
        })
    return out


def _fetch_ths_industry_rows():
    df = _safe_df_call(ak.stock_board_industry_summary_ths, source_name='ths_industry_summary')
    if df is None or df.empty or '板块' not in df.columns or '总成交额' not in df.columns:
        return []
    out = []
    for _, r in df.iterrows():
        out.append({
            'name': r.get('板块'),
            'turnover': r.get('总成交额'),
            'change_pct': r.get('涨跌幅'),
            'net_flow': r.get('净流入'),
            'up_count': r.get('上涨家数'),
            'down_count': r.get('下跌家数'),
            'leader': r.get('领涨股'),
        })
    return out


def _load_risk_raw():
    breadth = compute_breadth_metrics(_fetch_breadth_rows())
    crowding = compute_sector_crowding(_fetch_ths_industry_rows())
    any_ok = bool(breadth['available'] or crowding['available'])
    return {
        'available': any_ok,
        'breadth': breadth,
        'crowding': crowding,
        'message': '' if any_ok else '市场宽度与行业拥挤度上游均暂不可用',
    }


def get_risk_dashboard(force=False, ttl=_RISK_TTL):
    """获取 L2 中观风控全景（宽度 + 行业拥挤度 + 本地 ETF 份额异动）。"""
    cache_key = 'strategy_risk_dashboard'
    if force:
        raw = _load_risk_raw()
        cache_set(cache_key, raw)
    else:
        raw = _cache_get_or_load(cache_key, ttl, _load_risk_raw)

    # ETF 份额异动直接读本地快照，实时反映最新收盘落库（不冻结进内存缓存）
    etf_signals = get_etf_share_signals()
    breadth = raw.get('breadth') or {'available': False}
    crowding = raw.get('crowding') or {'available': False}

    src_date = None
    if breadth.get('available') and breadth.get('latest'):
        src_date = breadth['latest'].get('date')
    elif etf_signals.get('available'):
        src_date = etf_signals.get('date')

    payload = {
        'available': bool(raw.get('available') or etf_signals.get('available')),
        'message': raw.get('message', ''),
        'breadth': breadth,
        'crowding': crowding,
        'etf_signals': etf_signals,
    }
    return _attach_meta(
        payload,
        cache_key,
        ttl,
        '乐咕乐股新高新低统计 + 同花顺行业汇总 + 本站 ETF 份额快照',
        source_data_date=src_date,
        disclaimer=_DISCLAIMER,
    )
