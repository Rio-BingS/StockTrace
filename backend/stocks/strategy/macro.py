"""L1 宏观水位：股债性价比（ERP）+ 宽基估值分位 + 历史前瞻赔率统计。

口径说明（数据诚信与无前视纪律）：
- 股债性价比 ERP = (100 / 滚动市盈率 PE_TTM) - 中国 10 年期国债收益率（百分点）；
- 历史分位：严格使用 ≤ 当期日期的历史数据计算滚动 5 年（60 个月，最少 24 个月）分位
  与全史扩展分位，绝不引入未来信息；
- 前瞻收益统计：仅纳入截至最新数据日已走完 6 个月 / 12 个月窗口的历史月份，
  如实展示各 ERP 分位区间的均值、胜率与最差回撤，供仓位参考，非短期买卖点。
"""

from __future__ import annotations

import logging

import akshare as ak
import pandas as pd

from ..market._cache import _attach_meta, _cache_get_or_load, _to_float, cache_set
from ..market._sources import _safe_df_call

logger = logging.getLogger(__name__)

# 乐咕乐股提供月度历史 PE 的宽基指数（最早自 2005 年）
ERP_INDICES = ('沪深300', '上证50', '中证500', '中证1000')
DEFAULT_INDEX = '沪深300'

# 缓存 TTL（秒）：国债收益率与宽基 PE 为日/月频低变化数据，6 小时 TTL + 交易日历保鲜
_MACRO_TTL = 21600
_BOND_START_DATE = '20050101'

# 5 年滚动分位窗口（月）与最少样本数
_ROLLING_WINDOW_MONTHS = 60
_MIN_ROLLING_MONTHS = 24

# 温度区间划分（按 5 年无前视滚动分位；纯客观参考，非买卖建议）
_ZONES = (
    (80.0, 101.0, 'very_cheap', '极高性价比', '80%–100%', '1.5×–2.0×'),
    (50.0, 80.0, 'cheap', '偏便宜', '60%–80%', '1.0×–1.2×'),
    (20.0, 50.0, 'neutral_high', '中性偏高', '40%–60%', '0.5×–0.8×'),
    (0.0, 20.0, 'expensive', '偏贵警戒', '20%–40%', '暂停/分批止盈'),
)

_DISCLAIMER = (
    'ERP = 100/PE_TTM − 中国10年期国债收益率（百分点），分位为严格无前视的 5 年滚动分位。'
    '参考仓位与定投倍率仅作中长期赔率温度计，不构成短期买卖建议；经济下行或利率快速走低期可能出现低位钝化。'
)


def classify_erp_zone(pct):
    """按 ERP 5 年分位（0–100）映射水位区间与参考仓位。pct 为 None 时返回未知。"""
    if pct is None:
        return {
            'code': 'unknown',
            'label': '样本不足',
            'position_hint': '-',
            'dca_hint': '-',
        }
    for lo, hi, code, label, pos, dca in _ZONES:
        if lo <= pct < hi:
            return {
                'code': code,
                'label': label,
                'position_hint': pos,
                'dca_hint': dca,
            }
    # 极端边界 pct == 100.0 已由 hi=101.0 覆盖；兜底处理异常负值
    return {
        'code': 'expensive',
        'label': '偏贵警戒',
        'position_hint': '20%–40%',
        'dca_hint': '暂停/分批止盈',
    }


def _percentile_rank(values, current):
    """严格 ≤ current 的历史排名占比（0–100）。"""
    if not values:
        return None
    count = sum(1 for v in values if v <= current)
    return round(count / len(values) * 100.0, 1)


def _quantile_value(values, q):
    """线性插值分位数（q in 0..1），空序列返回 None。"""
    s = sorted(v for v in values if v is not None)
    if not s:
        return None
    if len(s) == 1:
        return round(s[0], 2)
    pos = q * (len(s) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    frac = pos - lo
    return round(s[lo] * (1.0 - frac) + s[hi] * frac, 2)


def compute_erp_series(
    pe_rows,
    bond_rows,
    window_months=_ROLLING_WINDOW_MONTHS,
    min_months=_MIN_ROLLING_MONTHS,
):
    """计算单只宽基指数的 ERP 历史序列、严格无前视分位与各分位区间历史前瞻赔率。

    参数：
    - pe_rows: [{'date': 'YYYY-MM-DD', 'close': float|None, 'pe': float}]
    - bond_rows: [{'date': 'YYYY-MM-DD', 'y10': float}]

    返回：
    - {'series': [...], 'latest': {...}|None, 'bands_5y': {...}, 'payoff_stats': [...]}
    """
    if not pe_rows or not bond_rows:
        return {'series': [], 'latest': None, 'bands_5y': {}, 'payoff_stats': []}

    pe_df = pd.DataFrame(pe_rows)
    pe_df['date_dt'] = pd.to_datetime(pe_df['date'], errors='coerce')
    pe_df['pe'] = pd.to_numeric(pe_df['pe'], errors='coerce')
    pe_df['close'] = pd.to_numeric(pe_df.get('close'), errors='coerce')
    pe_df = pe_df.dropna(subset=['date_dt', 'pe'])
    pe_df = pe_df[pe_df['pe'] > 0].sort_values('date_dt').drop_duplicates('date_dt', keep='last')

    bond_df = pd.DataFrame(bond_rows)
    bond_df['date_dt'] = pd.to_datetime(bond_df['date'], errors='coerce')
    bond_df['y10'] = pd.to_numeric(bond_df['y10'], errors='coerce')
    bond_df = bond_df.dropna(subset=['date_dt', 'y10']).sort_values('date_dt').drop_duplicates('date_dt', keep='last')

    if pe_df.empty or bond_df.empty:
        return {'series': [], 'latest': None, 'bands_5y': {}, 'payoff_stats': []}

    # 严格向后对齐：每个 PE 日期只匹配 <= 当日的最新 10Y 国债收益率（绝无前视）
    merged = pd.merge_asof(
        pe_df[['date_dt', 'close', 'pe']],
        bond_df[['date_dt', 'y10']],
        on='date_dt',
        direction='backward',
    ).dropna(subset=['y10'])
    if merged.empty:
        return {'series': [], 'latest': None, 'bands_5y': {}, 'payoff_stats': []}

    merged = merged.reset_index(drop=True)
    erps = (100.0 / merged['pe'] - merged['y10']).tolist()
    pes = merged['pe'].tolist()
    closes = merged['close'].tolist()
    y10s = merged['y10'].tolist()
    dates = [d.strftime('%Y-%m-%d') for d in merged['date_dt']]

    n = len(erps)
    series = []
    for i in range(n):
        erp_val = erps[i]
        # 无前视 5 年滚动分位（含当期，最多 window_months 个月）
        hist_5y = erps[max(0, i - window_months + 1):i + 1]
        pct_5y = _percentile_rank(hist_5y, erp_val) if len(hist_5y) >= min_months else None
        # 无前视全史扩展分位
        hist_all = erps[:i + 1]
        pct_all = _percentile_rank(hist_all, erp_val) if len(hist_all) >= min_months else None
        pe_pct_all = _percentile_rank(pes[:i + 1], pes[i]) if len(hist_all) >= min_months else None

        c_val = closes[i]
        series.append({
            'date': dates[i],
            'close': round(float(c_val), 2) if pd.notna(c_val) else None,
            'pe': round(float(pes[i]), 2),
            'pe_pct_all': pe_pct_all,
            'y10': round(float(y10s[i]), 3),
            'erp': round(float(erp_val), 2),
            'erp_pct_5y': pct_5y,
            'erp_pct_all': pct_all,
        })

    # 近 5 年 ERP 的 20% / 50% / 80% 水平线（用于图表水平参考带）
    tail_5y = erps[-window_months:] if len(erps) >= min_months else erps
    bands_5y = {
        'p20': _quantile_value(tail_5y, 0.2),
        'p50': _quantile_value(tail_5y, 0.5),
        'p80': _quantile_value(tail_5y, 0.8),
        'window_months': len(tail_5y),
    }

    # 历史前瞻赔率统计（月频 shift 6 / 12；仅统计已兑现的历史月份）
    payoff_stats = []
    fwd6 = [
        ((closes[i + 6] / closes[i] - 1.0) * 100.0)
        if i + 6 < n and pd.notna(closes[i]) and pd.notna(closes[i + 6]) and closes[i] > 0
        else None
        for i in range(n)
    ]
    fwd12 = [
        ((closes[i + 12] / closes[i] - 1.0) * 100.0)
        if i + 12 < n and pd.notna(closes[i]) and pd.notna(closes[i + 12]) and closes[i] > 0
        else None
        for i in range(n)
    ]

    for lo, hi, code, label, pos, dca in _ZONES:
        idxs = [
            i for i, row in enumerate(series)
            if row['erp_pct_5y'] is not None and lo <= row['erp_pct_5y'] < hi
        ]
        s6 = [fwd6[i] for i in idxs if fwd6[i] is not None]
        s12 = [fwd12[i] for i in idxs if fwd12[i] is not None]
        payoff_stats.append({
            'code': code,
            'label': label,
            'range_label': f'≥{int(lo)}%' if hi > 100 else f'{int(lo)}%–{int(hi)}%',
            'position_hint': pos,
            'dca_hint': dca,
            'months': len(idxs),
            'samples_6m': len(s6),
            'avg_6m': round(sum(s6) / len(s6), 1) if s6 else None,
            'win_6m': round(sum(1 for x in s6 if x > 0) / len(s6) * 100.0, 1) if s6 else None,
            'samples_12m': len(s12),
            'avg_12m': round(sum(s12) / len(s12), 1) if s12 else None,
            'win_12m': round(sum(1 for x in s12 if x > 0) / len(s12) * 100.0, 1) if s12 else None,
            'worst_12m': round(min(s12), 1) if s12 else None,
        })

    latest = dict(series[-1])
    latest['zone'] = classify_erp_zone(latest['erp_pct_5y'])
    latest['history_count'] = n
    latest['start_date'] = dates[0]
    return {
        'series': series,
        'latest': latest,
        'bands_5y': bands_5y,
        'payoff_stats': payoff_stats,
    }


def _fetch_bond_yields():
    """拉取中美国债收益率历史（自 2005 年起，日频）。"""
    df = _safe_df_call(
        ak.bond_zh_us_rate,
        start_date=_BOND_START_DATE,
        source_name='em_bond_zh_us_rate',
    )
    if df is None or df.empty or '日期' not in df.columns or '中国国债收益率10年' not in df.columns:
        return None
    work = df.copy()
    work['date'] = pd.to_datetime(work['日期'], errors='coerce')
    work['y10'] = pd.to_numeric(work['中国国债收益率10年'], errors='coerce')
    work['y2'] = pd.to_numeric(work.get('中国国债收益率2年'), errors='coerce')
    work['y30'] = pd.to_numeric(work.get('中国国债收益率30年'), errors='coerce')
    work['us10'] = pd.to_numeric(work.get('美国国债收益率10年'), errors='coerce')
    work = work.dropna(subset=['date', 'y10']).sort_values('date').drop_duplicates('date', keep='last')
    if work.empty:
        return None

    rows = [
        {'date': d.strftime('%Y-%m-%d'), 'y10': float(y)}
        for d, y in zip(work['date'], work['y10'])
    ]
    last = work.iloc[-1]
    y10 = _to_float(last['y10'])
    y2 = _to_float(last['y2'])
    y30 = _to_float(last['y30'])
    us10 = _to_float(last['us10'])
    spread_10_2 = round(y10 - y2, 3) if y10 is not None and y2 is not None else None
    spread_cn_us = round(y10 - us10, 3) if y10 is not None and us10 is not None else None
    return {
        'rows': rows,
        'latest': {
            'date': last['date'].strftime('%Y-%m-%d'),
            'cn_10y': round(y10, 3) if y10 is not None else None,
            'cn_2y': round(y2, 3) if y2 is not None else None,
            'cn_30y': round(y30, 3) if y30 is not None else None,
            'us_10y': round(us10, 3) if us10 is not None else None,
            'spread_10_2': spread_10_2,
            'spread_cn_us': spread_cn_us,
        },
    }


def _fetch_index_pe_rows(name):
    """拉取单只宽基指数月度 PE 与指数点位（乐咕乐股）。"""
    df = _safe_df_call(ak.stock_index_pe_lg, symbol=name, source_name=f'lg_index_pe_{name}')
    if df is None or df.empty or '日期' not in df.columns or '滚动市盈率' not in df.columns:
        return []
    work = pd.DataFrame({
        'date': pd.to_datetime(df['日期'], errors='coerce'),
        'pe': pd.to_numeric(df['滚动市盈率'], errors='coerce'),
        'close': pd.to_numeric(df['指数'], errors='coerce') if '指数' in df.columns else None,
    }).dropna(subset=['date', 'pe']).sort_values('date')
    return [
        {
            'date': r['date'].strftime('%Y-%m-%d'),
            'pe': float(r['pe']),
            'close': float(r['close']) if pd.notna(r['close']) else None,
        }
        for _, r in work.iterrows()
    ]


def _fetch_market_middle_pe():
    """全 A 股滚动市盈率中位数与 10 年/全史分位（乐咕乐股）。"""
    df = _safe_df_call(ak.stock_a_ttm_lyr, source_name='lg_stock_a_ttm_lyr')
    if df is None or df.empty or 'date' not in df.columns or 'middlePETTM' not in df.columns:
        return None
    work = df.copy()
    work['date_dt'] = pd.to_datetime(work['date'], errors='coerce')
    work = work.dropna(subset=['date_dt']).sort_values('date_dt')
    if work.empty:
        return None
    last = work.iloc[-1]
    mid_pe = _to_float(last.get('middlePETTM'))
    avg_pe = _to_float(last.get('averagePETTM'))
    q_all = _to_float(last.get('quantileInAllHistoryMiddlePeTtm'))
    q_10y = _to_float(last.get('quantileInRecent10YearsMiddlePeTtm'))
    return {
        'date': last['date_dt'].strftime('%Y-%m-%d'),
        'middle_pe_ttm': round(mid_pe, 2) if mid_pe is not None else None,
        'average_pe_ttm': round(avg_pe, 2) if avg_pe is not None else None,
        'quantile_all': round(q_all * 100.0, 1) if q_all is not None else None,
        'quantile_10y': round(q_10y * 100.0, 1) if q_10y is not None else None,
    }


def _load_macro_raw():
    """加载全部 4 只宽基 ERP、国债收益率与全 A 中位 PE（供缓存复用）。"""
    bond = _fetch_bond_yields()
    market_pe = _fetch_market_middle_pe()
    if bond is None:
        return {
            'available': False,
            'message': '10 年期国债收益率上游暂不可用，无法计算股债性价比（ERP）',
            'bond': None,
            'market_pe': market_pe,
            'by_index': {},
        }

    by_index = {}
    for name in ERP_INDICES:
        pe_rows = _fetch_index_pe_rows(name)
        if not pe_rows:
            continue
        res = compute_erp_series(pe_rows, bond['rows'])
        if res['latest'] is not None:
            by_index[name] = res

    if not by_index:
        return {
            'available': False,
            'message': '宽基指数市盈率上游暂不可用，无法计算股债性价比（ERP）',
            'bond': bond['latest'],
            'market_pe': market_pe,
            'by_index': {},
        }

    return {
        'available': True,
        'message': '',
        'bond': bond['latest'],
        'market_pe': market_pe,
        'by_index': by_index,
    }


def get_macro_erp(selected_index=DEFAULT_INDEX, force=False, ttl=_MACRO_TTL):
    """获取 L1 宏观水位数据（带交易日历感知缓存与统一 meta）。"""
    cache_key = 'strategy_macro_erp'
    if force:
        raw = _load_macro_raw()
        cache_set(cache_key, raw)
    else:
        raw = _cache_get_or_load(cache_key, ttl, _load_macro_raw)

    by_index = raw.get('by_index') or {}
    summaries = []
    for name in ERP_INDICES:
        entry = by_index.get(name)
        if not entry or not entry.get('latest'):
            continue
        latest = entry['latest']
        summaries.append({
            'name': name,
            'date': latest['date'],
            'close': latest['close'],
            'pe': latest['pe'],
            'pe_pct_all': latest['pe_pct_all'],
            'y10': latest['y10'],
            'erp': latest['erp'],
            'erp_pct_5y': latest['erp_pct_5y'],
            'erp_pct_all': latest['erp_pct_all'],
            'zone': latest['zone'],
            'history_count': latest['history_count'],
            'start_date': latest['start_date'],
        })

    # 若用户指定的指数当日缺数据，回退到首个可用指数并如实标注 selected_index
    active_name = selected_index if selected_index in by_index else (summaries[0]['name'] if summaries else selected_index)
    selected_entry = by_index.get(active_name)

    dates = [s['date'] for s in summaries if s.get('date')]
    bond = raw.get('bond')
    if bond and bond.get('date'):
        dates.append(bond['date'])
    src_date = min(dates) if dates else None

    payload = {
        'available': bool(raw.get('available') and summaries),
        'message': raw.get('message', ''),
        'bond': bond,
        'market_pe': raw.get('market_pe'),
        'supported_indices': list(ERP_INDICES),
        'indices': summaries,
        'selected_index': active_name,
        'selected': (
            {
                'name': active_name,
                'latest': selected_entry['latest'],
                'bands_5y': selected_entry['bands_5y'],
                'payoff_stats': selected_entry['payoff_stats'],
                'series': selected_entry['series'],
            }
            if selected_entry
            else None
        ),
    }
    return _attach_meta(
        payload,
        cache_key,
        ttl,
        '东方财富中美国债收益率 + 乐咕乐股宽基 PE_TTM（自 2005 年）',
        source_data_date=src_date,
        disclaimer=_DISCLAIMER,
    )
