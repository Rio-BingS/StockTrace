"""L3 跨资产 ETF 配置：全天候逆波动率底仓 + 双动量轮动参考 + 无前视历史回测。

口径说明（Phase 0 实证结论与数据诚信纪律）：
- 价格源采用腾讯前复权日线（akshare.stock_zh_a_hist_tx adjust='qfq'），消除 ETF 份额
  拆分与分红跳空（如 513100 2022-01-14 1拆5、510880 年度分红），并避开境外不可达的 push2his；
- 回测严格无前视：T 日收盘计算目标权重，T+1 日开盘成交（缺开盘价退回 T 日收盘价），
  计单边万五（0.05%）摩擦成本；
- 同期并列展示「沪深300ETF 买入持有」「资产池等权月度再平衡」「全天候逆波动率」
  「双动量轮动参考」四条曲线与指标，透明呈现波动、回撤与换手代价。
"""

from __future__ import annotations

import logging
import math

import akshare as ak
import numpy as np
import pandas as pd
from django.utils import timezone

from ..market._cache import _attach_meta, _cache_get_or_load, cache_set
from ..market._sources import _safe_df_call

logger = logging.getLogger(__name__)

# 预设低相关跨资产 ETF 池（均在 2014 年前上市，无幸存者偏差；末项固定为防守债券 ETF）
ETF_POOLS = {
    'domestic': {
        'label': '纯国内 5 资产（免 QDII 溢价）',
        'safe_symbol': 'sh511010',
        'assets': [
            {'symbol': 'sh510300', 'code': '510300', 'name': '沪深300ETF', 'role': '大盘权益'},
            {'symbol': 'sz159915', 'code': '159915', 'name': '创业板ETF', 'role': '成长权益'},
            {'symbol': 'sh510880', 'code': '510880', 'name': '红利ETF', 'role': '高股息价值'},
            {'symbol': 'sh518880', 'code': '518880', 'name': '黄金ETF', 'role': '避险/抗通胀'},
            {'symbol': 'sh511010', 'code': '511010', 'name': '国债ETF', 'role': '防守债券'},
        ],
    },
    'global': {
        'label': '含海外 6 资产（+ 纳指 ETF）',
        'safe_symbol': 'sh511010',
        'assets': [
            {'symbol': 'sh510300', 'code': '510300', 'name': '沪深300ETF', 'role': '大盘权益'},
            {'symbol': 'sz159915', 'code': '159915', 'name': '创业板ETF', 'role': '成长权益'},
            {'symbol': 'sh510880', 'code': '510880', 'name': '红利ETF', 'role': '高股息价值'},
            {'symbol': 'sh518880', 'code': '518880', 'name': '黄金ETF', 'role': '避险/抗通胀'},
            {'symbol': 'sh513100', 'code': '513100', 'name': '纳指ETF', 'role': '海外科技'},
            {'symbol': 'sh511010', 'code': '511010', 'name': '国债ETF', 'role': '防守债券'},
        ],
    },
}

DEFAULT_POOL = 'domestic'
BENCHMARK_SYMBOL = 'sh510300'

# 历史拉取起点（留足 MA200 预热）与回测统一起点
_FETCH_START = '20170101'
_BACKTEST_START = '2018-01-01'
_ONE_WAY_COST = 0.0005  # ETF 免印花税，按单边万五估算佣金+滑点
_RISK_FREE_RATE = 0.02
_ETF_CACHE_TTL = 21600  # 6 小时 + 交易日历保鲜

# 合法参数范围
VALID_REBAL = ('W', '2W', 'M')
VALID_MA_DAYS = (0, 60, 120, 200)
VALID_TOP_K = (1, 2)

_DISCLAIMER = (
    '基于腾讯前复权日线测算（单边万五摩擦成本，T 日收盘信号 → T+1 开盘成交）。'
    '全天候逆波动率偏向低回撤底仓配置；双动量轮动存在明显参数敏感性与震荡市回撤风险，'
    '仅作客观规则参考，历史回测不代表未来表现。'
)


def weighted_slope_r2(prices):
    """近 N 日对数收盘价加权线性回归年化斜率 × 拟合优度 R²（0~1 衡量趋势纯净度）。

    返回 (score, r2)：score 为年化趋势收益 × R²，r2 为拟合优度；数据不足返回 (0.0, 0.0)。
    """
    arr = np.asarray(prices, dtype=float)
    if len(arr) < 5 or np.any(~np.isfinite(arr)) or np.any(arr <= 0):
        return 0.0, 0.0
    y = np.log(arr)
    n = len(y)
    x = np.arange(n, dtype=float)
    # 近期赋予更高线性权重（1 → 2）
    w = np.linspace(1.0, 2.0, n)
    w /= w.sum()
    xm = float((w * x).sum())
    ym = float((w * y).sum())
    cov = float((w * (x - xm) * (y - ym)).sum())
    varx = float((w * (x - xm) ** 2).sum())
    vary = float((w * (y - ym) ** 2).sum())
    if varx <= 0 or vary <= 0:
        return 0.0, 0.0
    slope = cov / varx
    r2 = (cov ** 2) / (varx * vary)
    # 防止极端斜率溢出 exp
    ann_slope = max(-5.0, min(5.0, slope * 252.0))
    return (math.exp(ann_slope) - 1.0) * r2, r2


def calc_perf_metrics(nav: pd.Series, annual_turnover=0.0):
    """计算策略核心绩效：年化收益、年化波动、最大回撤、夏普、卡玛、年换手。"""
    if nav is None or len(nav) < 2:
        return {
            'total_return': None,
            'cagr': None,
            'volatility': None,
            'max_drawdown': None,
            'sharpe': None,
            'calmar': None,
            'annual_turnover': round(float(annual_turnover), 2),
        }
    rets = nav.pct_change().dropna()
    days = (nav.index[-1] - nav.index[0]).days
    years = max(days / 365.25, 1.0 / 252.0)
    total_ret = float(nav.iloc[-1] / nav.iloc[0] - 1.0)
    cagr = float((nav.iloc[-1] / nav.iloc[0]) ** (1.0 / years) - 1.0) if nav.iloc[-1] > 0 else -1.0
    vol = float(rets.std() * math.sqrt(252)) if len(rets) >= 2 else 0.0
    sharpe = float((rets.mean() * 252.0 - _RISK_FREE_RATE) / vol) if vol > 1e-12 else None
    mdd = float((nav / nav.cummax() - 1.0).min())
    calmar = float(cagr / abs(mdd)) if mdd < -1e-9 else None
    return {
        'total_return': round(total_ret * 100.0, 2),
        'cagr': round(cagr * 100.0, 2),
        'volatility': round(vol * 100.0, 2),
        'max_drawdown': round(mdd * 100.0, 2),
        'sharpe': round(sharpe, 2) if sharpe is not None else None,
        'calmar': round(calmar, 2) if calmar is not None else None,
        'annual_turnover': round(float(annual_turnover), 2),
    }


def _rebalance_dates(dates: pd.DatetimeIndex, freq: str):
    if freq == 'M':
        return set(dates.to_series().groupby(dates.to_period('M')).last().values)
    if freq == 'W':
        return set(dates.to_series().groupby(dates.to_period('W')).last().values)
    if freq == '2W':
        wk = list(dates.to_series().groupby(dates.to_period('W')).last().values)
        return set(wk[::2])
    return set(dates.values)


def _inverse_vol_weights(df_c: pd.DataFrame, idx: int, vol_window: int):
    start = max(0, idx - vol_window)
    rets = df_c.iloc[start:idx + 1].pct_change().dropna()
    n = df_c.shape[1]
    if len(rets) < 5:
        return np.ones(n) / n
    vols = rets.std().values
    inv = np.where(np.isfinite(vols) & (vols > 1e-12), 1.0 / vols, 0.0)
    total = float(inv.sum())
    return inv / total if total > 0 else np.ones(n) / n


def _dual_momentum_weights(df_c: pd.DataFrame, idx: int, risk_n: int, lookback: int, ma_days: int, top_k: int):
    """末列固定为防守国债 ETF；仅从前 risk_n 只风险资产中按斜率×R²选 Top-K，未过绝对动量则切国债。"""
    n_all = df_c.shape[1]
    w = np.zeros(n_all)
    if idx + 1 < lookback:
        w[-1] = 1.0
        return w
    scored = []
    for j in range(risk_n):
        arr = df_c.iloc[idx - lookback + 1:idx + 1, j].values
        score, _r2 = weighted_slope_r2(arr)
        ma_ok = True
        if ma_days > 0 and idx + 1 >= ma_days:
            ma_val = float(df_c.iloc[idx - ma_days + 1:idx + 1, j].mean())
            ma_ok = float(df_c.iloc[idx, j]) > ma_val
        if score > 0 and ma_ok:
            scored.append((score, j))
    scored.sort(reverse=True)
    chosen = [j for _, j in scored[:top_k]]
    if not chosen:
        w[-1] = 1.0
    else:
        for j in chosen:
            w[j] = 1.0 / len(chosen)
    return w


def simulate_portfolio(
    close_df: pd.DataFrame,
    open_df: pd.DataFrame,
    weight_fn,
    rebal_freq: str = 'M',
    start_date: str = _BACKTEST_START,
    cost: float = _ONE_WAY_COST,
):
    """严格无前视组合回测：T 日收盘算目标权重，T+1 日开盘调仓成交。"""
    dates = close_df.index
    start_idx = int(dates.searchsorted(pd.Timestamp(start_date)))
    if start_idx >= len(dates) - 2:
        start_idx = max(0, min(60, len(dates) - 2))
    sub_dates = dates[start_idx:]
    rebal_set = _rebalance_dates(sub_dates, rebal_freq)

    n_assets = close_df.shape[1]
    nav = [1.0]
    nav_dates = [dates[start_idx]]
    cur_w = np.zeros(n_assets)
    cur_w[-1] = 1.0
    pending_w = None
    total_turnover = 0.0

    for i in range(start_idx, len(dates) - 1):
        if i == start_idx or dates[i] in rebal_set:
            pending_w = weight_fn(close_df, i)
        c_i = close_df.iloc[i].values
        o_next = open_df.iloc[i + 1].values
        c_next = close_df.iloc[i + 1].values
        o_next = np.where(np.isfinite(o_next) & (o_next > 0), o_next, c_i)

        v = nav[-1] * (1.0 + float(np.dot(cur_w, (o_next / c_i - 1.0))))
        if pending_w is not None:
            to = float(np.abs(pending_w - cur_w).sum() / 2.0)
            if to > 0.01:
                v *= 1.0 - to * 2.0 * cost
                total_turnover += to
                cur_w = pending_w.copy()
            pending_w = None
        v *= 1.0 + float(np.dot(cur_w, (c_next / o_next - 1.0)))
        nav.append(v)
        nav_dates.append(dates[i + 1])

    years = max((nav_dates[-1] - nav_dates[0]).days / 365.25, 1.0 / 252.0)
    return pd.Series(nav, index=nav_dates), total_turnover / years


def compute_etf_allocation(
    pool_spec: dict,
    series_map: dict,
    *,
    vol_window: int = 60,
    lookback: int = 25,
    ma_days: int = 120,
    top_k: int = 1,
    rebal: str = 'W',
    backtest_start: str = _BACKTEST_START,
):
    """纯计算入口：基于各 ETF 前复权 OHLC 数据计算当前权重/排名与四套策略历史回测。"""
    assets_spec = pool_spec['assets']
    safe_sym = pool_spec['safe_symbol']
    ordered_specs = [a for a in assets_spec if a['symbol'] != safe_sym] + [
        a for a in assets_spec if a['symbol'] == safe_sym
    ]
    symbols = [a['symbol'] for a in ordered_specs if a['symbol'] in series_map]
    missing = [a['code'] for a in ordered_specs if a['symbol'] not in series_map]

    if safe_sym not in series_map or len(symbols) < 2:
        return {
            'available': False,
            'message': 'ETF 前复权历史数据不足（或防守国债 ETF 缺失），暂无法计算配置',
            'missing': missing,
        }

    close_cols = {}
    open_cols = {}
    for sym in symbols:
        df = series_map[sym]
        close_cols[sym] = df['close']
        open_cols[sym] = df['open']

    close_df = pd.DataFrame(close_cols).dropna()
    open_df = pd.DataFrame(open_cols).reindex(close_df.index)
    if len(close_df) < max(vol_window + 5, lookback + 5, 30):
        return {
            'available': False,
            'message': f'共同交易日仅 {len(close_df)} 天，不足以计算当前参数窗口',
            'missing': missing,
        }

    last_idx = len(close_df) - 1
    as_of = close_df.index[-1].strftime('%Y-%m-%d')
    risk_n = len(symbols) - 1

    # 1. 当日最新：全天候逆波动率目标权重 & 双动量评分/入选状态
    aw_weights = _inverse_vol_weights(close_df, last_idx, vol_window)
    dm_weights = _dual_momentum_weights(close_df, last_idx, risk_n, lookback, ma_days, top_k)

    spec_by_sym = {a['symbol']: a for a in ordered_specs}
    asset_rows = []
    for j, sym in enumerate(symbols):
        meta = spec_by_sym[sym]
        col = close_df.iloc[:, j]
        price = float(col.iloc[-1])
        ret_20d = float((col.iloc[-1] / col.iloc[-21] - 1.0) * 100.0) if len(col) >= 21 else None
        rets_vol = col.iloc[max(0, last_idx - vol_window):last_idx + 1].pct_change().dropna()
        ann_vol = float(rets_vol.std() * math.sqrt(252) * 100.0) if len(rets_vol) >= 5 else None

        ma_val = (
            float(col.iloc[-ma_days:].mean())
            if ma_days > 0 and len(col) >= ma_days
            else None
        )
        above_ma = (price > ma_val) if ma_val is not None else None
        ma_dist = round((price / ma_val - 1.0) * 100.0, 2) if ma_val else None

        is_safe = sym == safe_sym
        score, r2 = (None, None) if is_safe else weighted_slope_r2(col.iloc[-lookback:].values)
        asset_rows.append({
            'symbol': sym,
            'code': meta['code'],
            'name': meta['name'],
            'role': meta['role'],
            'is_safe': is_safe,
            'close': round(price, 3),
            'ret_20d': round(ret_20d, 2) if ret_20d is not None else None,
            'ann_vol': round(ann_vol, 2) if ann_vol is not None else None,
            'above_ma': above_ma,
            'ma_dist': ma_dist,
            'aw_weight': round(float(aw_weights[j]) * 100.0, 1),
            'dm_score': round(float(score) * 100.0, 1) if score is not None else None,
            'dm_r2': round(float(r2), 2) if r2 is not None else None,
            'dm_weight': round(float(dm_weights[j]) * 100.0, 1),
            'dm_selected': bool(dm_weights[j] > 0.01),
        })

    # 风险资产按动量分排序编号，防守债排末尾
    risk_sorted = sorted(
        [r for r in asset_rows if not r['is_safe']],
        key=lambda r: r['dm_score'] if r['dm_score'] is not None else -1e9,
        reverse=True,
    )
    for rank, r in enumerate(risk_sorted, start=1):
        r['dm_rank'] = rank
    for r in asset_rows:
        if r['is_safe']:
            r['dm_rank'] = None

    # 2. 四套策略严格无前视历史回测
    ew_nav, ew_to = simulate_portfolio(
        close_df, open_df, lambda d, _i: np.ones(d.shape[1]) / d.shape[1], 'M', backtest_start,
    )
    aw_nav, aw_to = simulate_portfolio(
        close_df, open_df, lambda d, i: _inverse_vol_weights(d, i, vol_window), 'M', backtest_start,
    )
    dm_nav, dm_to = simulate_portfolio(
        close_df,
        open_df,
        lambda d, i: _dual_momentum_weights(d, i, risk_n, lookback, ma_days, top_k),
        rebal,
        backtest_start,
    )

    bench_sym = BENCHMARK_SYMBOL if BENCHMARK_SYMBOL in close_df.columns else symbols[0]
    bench_series = close_df.loc[aw_nav.index, bench_sym]
    bench_nav = bench_series / bench_series.iloc[0]

    comparison = [
        {
            'key': 'all_weather',
            'label': f'全天候逆波动率（{vol_window}日·月频）',
            'tag': '核心底仓',
            **calc_perf_metrics(aw_nav, aw_to),
        },
        {
            'key': 'dual_momentum',
            'label': f'双动量轮动（{lookback}日·{rebal}·MA{ma_days}·Top{top_k}）',
            'tag': '卫星参考',
            **calc_perf_metrics(dm_nav, dm_to),
        },
        {
            'key': 'equal_weight',
            'label': '资产池等权（月度再平衡）',
            'tag': '分散基准',
            **calc_perf_metrics(ew_nav, ew_to),
        },
        {
            'key': 'benchmark',
            'label': f'{spec_by_sym[bench_sym]["name"]} 买入持有',
            'tag': '权益基准',
            **calc_perf_metrics(bench_nav, 0.0),
        },
    ]

    # 周频抽样净值曲线（保留每周最后一个交易日 + 最新交易日），减轻前端传输与渲染
    nav_frame = pd.DataFrame({
        'all_weather': aw_nav,
        'dual_momentum': dm_nav,
        'equal_weight': ew_nav,
        'benchmark': bench_nav,
    }).dropna()
    wk_mask = nav_frame.index.isin(
        nav_frame.index.to_series().groupby(nav_frame.index.to_period('W')).last().values,
    )
    sampled = nav_frame[wk_mask]
    if len(nav_frame) and (sampled.empty or sampled.index[-1] != nav_frame.index[-1]):
        sampled = pd.concat([sampled, nav_frame.iloc[[-1]]])

    curves = {
        'start_date': nav_frame.index[0].strftime('%Y-%m-%d'),
        'end_date': nav_frame.index[-1].strftime('%Y-%m-%d'),
        'dates': [d.strftime('%Y-%m-%d') for d in sampled.index],
        'all_weather': [round(float(v), 4) for v in sampled['all_weather']],
        'dual_momentum': [round(float(v), 4) for v in sampled['dual_momentum']],
        'equal_weight': [round(float(v), 4) for v in sampled['equal_weight']],
        'benchmark': [round(float(v), 4) for v in sampled['benchmark']],
    }

    dm_picks = [r for r in asset_rows if r['dm_selected']]
    dm_defensive = all(r['is_safe'] for r in dm_picks)

    return {
        'available': True,
        'message': f'部分 ETF 暂不可用已跳过：{", ".join(missing)}' if missing else '',
        'as_of': as_of,
        'missing': missing,
        'assets': asset_rows,
        'recommendation': {
            'core_summary': '按近 %d 日波动率倒数分配，月度再平衡' % vol_window,
            'core_weights': [
                {'code': r['code'], 'name': r['name'], 'weight': r['aw_weight'], 'role': r['role']}
                for r in sorted(asset_rows, key=lambda x: x['aw_weight'], reverse=True)
            ],
            'satellite_defensive': dm_defensive,
            'satellite_picks': [
                {
                    'code': r['code'],
                    'name': r['name'],
                    'weight': r['dm_weight'],
                    'dm_score': r['dm_score'],
                }
                for r in dm_picks
            ],
        },
        'comparison': comparison,
        'curves': curves,
    }


def _fetch_etf_qfq_df(symbol: str, force: bool = False, ttl: int = _ETF_CACHE_TTL):
    """按单只 ETF 缓存腾讯前复权日线（切换池/参数零重复拉网）。"""
    cache_key = f'strategy_etf_qfq_{symbol}'

    def _load():
        end_str = timezone.localdate().strftime('%Y%m%d')
        df = _safe_df_call(
            ak.stock_zh_a_hist_tx,
            symbol=symbol,
            start_date=_FETCH_START,
            end_date=end_str,
            adjust='qfq',
            source_name=f'tx_etf_qfq_{symbol}',
        )
        if df is None or df.empty or 'date' not in df.columns or 'close' not in df.columns:
            return None
        work = df.copy()
        work['date'] = pd.to_datetime(work['date'], errors='coerce')
        work['close'] = pd.to_numeric(work['close'], errors='coerce')
        work['open'] = pd.to_numeric(work.get('open'), errors='coerce')
        work = work.dropna(subset=['date', 'close']).sort_values('date').drop_duplicates('date', keep='last')
        work = work[work['close'] > 0].set_index('date')
        return work[['open', 'close']] if not work.empty else None

    if force:
        res = _load()
        cache_set(cache_key, res)
        return res
    return _cache_get_or_load(cache_key, ttl, _load)


def get_etf_allocation(
    *,
    pool: str = DEFAULT_POOL,
    vol_window: int = 60,
    lookback: int = 25,
    ma_days: int = 120,
    top_k: int = 1,
    rebal: str = 'W',
    force: bool = False,
    ttl: int = _ETF_CACHE_TTL,
):
    """获取 L3 跨资产 ETF 配置数据（带单 ETF 缓存与统一 meta）。"""
    pool_spec = ETF_POOLS[pool]
    series_map = {}
    for asset in pool_spec['assets']:
        sym = asset['symbol']
        df = _fetch_etf_qfq_df(sym, force=force, ttl=ttl)
        if df is not None and not df.empty:
            series_map[sym] = df

    result = compute_etf_allocation(
        pool_spec,
        series_map,
        vol_window=vol_window,
        lookback=lookback,
        ma_days=ma_days,
        top_k=top_k,
        rebal=rebal,
    )
    payload = {
        'pool': pool,
        'pool_label': pool_spec['label'],
        'supported_pools': [{'key': k, 'label': v['label']} for k, v in ETF_POOLS.items()],
        'params': {
            'vol_window': vol_window,
            'lookback': lookback,
            'ma_days': ma_days,
            'top_k': top_k,
            'rebal': rebal,
        },
        **result,
    }
    first_sym = pool_spec['assets'][0]['symbol']
    return _attach_meta(
        payload,
        f'strategy_etf_qfq_{first_sym}',
        ttl,
        '腾讯财经前复权日线（akshare.stock_zh_a_hist_tx adjust=qfq）',
        source_data_date=result.get('as_of'),
        disclaimer=_DISCLAIMER,
    )
