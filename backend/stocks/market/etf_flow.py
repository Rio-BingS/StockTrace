"""国家队 ETF 区间资金流向。

数据源：东方财富 fflow 历史资金流日线（公开接口，未走 akshare——
本机/代理对该域名的 TLS 握手存在间歇性失败，因此用原生 requests
做 https 重试 + http 兜底，并接入源冷却）。

镜像：push2his 为完整历史（约 120 交易日）；push2delay 为可达镜像但
仅当日一根——2026-09 起 push2his 对境外来源被上游掐断，push2delay
作应急兜底（当日值不空白，具体见 fetch_flow_klines）。

边界（如实标注在 meta）：
- push2his 仅提供最近约 120 个交易日的资金流历史，更早无法计算；
- 主力净流入为当日资金快照口径，不代表真实持仓变化；
- ETF 行字段与股票不同：日期、主力、小单、中单、大单、超大单、
  各占比、收盘、涨跌幅（已按 主力=超大单+大单 校验）。
"""

from __future__ import annotations

import logging
import os
import time

import requests

from ..common.upstream import current_cancel_event, is_cancelled, remaining_deadline
from ._cache import cache_get, _cache_meta, cache_set, _to_float
from ._sources import _source_is_cool, _source_mark_fail, _source_mark_ok
from .etf import NATIONAL_TEAM_ETFS
from .periods import resolve_period

logger = logging.getLogger(__name__)

_FLOW_APIS = ('push2his.eastmoney.com', 'push2delay.eastmoney.com')
# 最近一次成功供数的镜像（仅用于 meta.source 如实标注；线程间竞态最多错标标签）
_FLOW_LAST_HOST = {'host': _FLOW_APIS[0]}
_FLOW_FIELDS = 'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65'
_FLOW_UT = 'b2884a393a59ad64002292a3e90d46a5'
_FLOW_HIST_TTL = 1800
_FLOW_REQUEST_TIMEOUT = 12
# 本机/代理对东财 TLS 存在间歇性干扰：https 多次退避重试，http 作最后兜底
_FLOW_ATTEMPTS = (('https', 2.0), ('https', 4.0), ('http', 0.0))
_FLOW_FETCH_INTERVAL = 1.2

# period -> 往回推的自然日数；ytd 为年初至今。1d/3d/5d 按交易日取尾部。
_FLOW_PERIODS = {'1d': 1, '3d': 3, '5d': 5, '1w': 7, '1m': 30, '3m': 90, '6m': 180, 'ytd': None}
_FLOW_TRADING_DAY_PERIODS = ('1d', '3d', '5d')

_NTF_CONSECUTIVE_FAIL_LIMIT = 3
# 区间校验走 periods.resolve_period（ARC-04）；400 文案保持旧版，前端直接展示
_FLOW_PERIOD_MESSAGES = {
    'bad_period': 'period 必须是 1d、3d、5d、1w、1m、3m、6m 或 ytd',
    'bad_date': 'start/end 必须是 YYYY-MM-DD',
    'too_long': '自定义区间最长约 400 天',
}


def _flow_source():
    return f'eastmoney.{_FLOW_LAST_HOST["host"]} fflow daykline'


def _flow_hosts():
    """镜像优先级：允许通过 STOCKTRACE_FFLOW_HOSTS 覆盖（境外 VPS 可把 push2delay 提前）。"""
    raw = os.environ.get('STOCKTRACE_FFLOW_HOSTS', '').strip()
    if raw:
        hosts = tuple(h.strip() for h in raw.split(',') if h.strip())
        if hosts:
            return hosts
    return _FLOW_APIS


_ORIG_SLEEP = time.sleep


def _sleep_cancelable(seconds):
    if seconds <= 0:
        return
    # 若单测对 etf_flow.time.sleep 打桩，直接走 time.sleep 避免真睡
    if time.sleep is not _ORIG_SLEEP:
        time.sleep(seconds)
        return
    ev = current_cancel_event()
    if ev is not None:
        ev.wait(seconds)
    else:
        time.sleep(seconds)


def fetch_flow_klines(secid):
    """东财 fflow 历史日线原始 klines；push2his 失败时退 push2delay（仅当日一根）。

    接入 _sources 冷却与上游池取消信号（BE-H5）：
    - 境外 VPS 长期不可达的镜像触发冷却后直接跳过，避免每次 42s 空等；
    - 请求超时取消时立即中止重试，释放 4 线程上游池。
    """
    params = {
        'lmt': '0', 'klt': '101', 'secid': secid,
        'fields1': 'f1,f2,f3,f7',
        'fields2': _FLOW_FIELDS,
        'ut': _FLOW_UT,
    }
    hosts = _flow_hosts()
    errors = []
    # 未冷却镜像优先；若全部已冷却仍保留最后一个作兜底探活
    hot = [h for h in hosts if not _source_is_cool(f'em_fflow_{h}')]
    if not hot and hosts:
        hot = [hosts[-1]]
    skipped = [h for h in hosts if h not in hot]
    for h in skipped:
        errors.append(f'{h}: cooled')

    for host in hot:
        if is_cancelled():
            raise RuntimeError('request cancelled')
        src_name = f'em_fflow_{host}'
        last = None
        for scheme, backoff in _FLOW_ATTEMPTS:
            if is_cancelled():
                raise RuntimeError('request cancelled')
            timeout = remaining_deadline(_FLOW_REQUEST_TIMEOUT)
            if timeout is not None and timeout <= 0:
                raise RuntimeError('request deadline exceeded')
            try:
                resp = requests.get(
                    f'{scheme}://{host}/api/qt/stock/fflow/daykline/get',
                    params=params, timeout=timeout or _FLOW_REQUEST_TIMEOUT,
                )
                klines = (resp.json().get('data') or {}).get('klines') or []
                if klines:
                    _FLOW_LAST_HOST['host'] = host
                    _source_mark_ok(src_name)
                    return klines
                last = RuntimeError('empty klines')
            except Exception as e:  # noqa: BLE001  网络/限流逐级降级
                last = e
            if backoff:
                _sleep_cancelable(backoff)
        _source_mark_fail(src_name, last)
        errors.append(f'{host}: {last}')
    raise RuntimeError('; '.join(errors))


def _fetch_klines(code):
    return fetch_flow_klines(('1' if code.startswith('5') else '0') + '.' + code)


def parse_flow_kline(row):
    """资金流行 -> dict；字段不足或非数值时返回 None。"""
    parts = row.split(',')
    if len(parts) < 13:
        return None
    return {
        'date': parts[0][:10],
        'main_net': _to_float(parts[1]),
        'small_net': _to_float(parts[2]),
        'mid_net': _to_float(parts[3]),
        'large_net': _to_float(parts[4]),
        'super_net': _to_float(parts[5]),
        'close': _to_float(parts[11]),
        'change_pct': _to_float(parts[12]),
    }


def _flow_history_with_hit(code, ttl=_FLOW_HIST_TTL):
    """返回 (rows, from_cache)，便于外层在命中缓存时跳过限流 sleep（BE-H5）。"""
    cache_key = f'em_fflow_hist_{code}'
    cached = cache_get(cache_key, ttl)
    if cached is not None:
        return cached, True
    rows = [r for r in (parse_flow_kline(k) for k in _fetch_klines(code)) if r]
    if rows:
        cache_set(cache_key, rows)
    return rows, False


def flow_history(code, ttl=_FLOW_HIST_TTL):
    """单只 ETF 的历史每日资金流（进程内缓存，日历感知保鲜）。"""
    rows, _ = _flow_history_with_hit(code, ttl=ttl)
    return rows


def get_national_team_flow(period='3m', start=None, end=None, ttl=1800):
    """国家队 ETF 在指定区间的主力净流入聚合。

    period 1d/3d/5d 按交易日取尾部，1w/1m/3m/6m 按自然日回推，ytd 年初至今；
    也可传 start/end（YYYY-MM-DD）自定义区间。上游深度约 120 个交易日，
    起点早于覆盖范围时如实截断并在 note 标注。
    """
    window = resolve_period(
        {'period': period, 'start': start, 'end': end}.get, list(_FLOW_PERIODS), default='3m',
        max_days=400, allow_future_end=False, custom_default_days=90, messages=_FLOW_PERIOD_MESSAGES,
    )
    custom = window.preset == 'custom'
    if custom:
        cache_key = f'ntf_flow_{start or "begin"}_{end or "now"}'
        cached = cache_get(cache_key, ttl)
        if cached is not None:
            return cached
        window_start = window.start.isoformat()
        window_end = window.end.isoformat()
        trading_tail = None
    else:
        period = window.preset
        cache_key = f'ntf_flow_{period}'
        cached = cache_get(cache_key, ttl)
        if cached is not None:
            return cached
        days = _FLOW_PERIODS[period]
        # 与 periods.py 统一：非交易日预设直接采用 window.start/window.end，消除差 1 天口径偏差
        window_start = window.start.isoformat()
        window_end = window.end.isoformat()
        trading_tail = days if period in _FLOW_TRADING_DAY_PERIODS else None

    items = []
    daily_total = {}
    failed_codes = []
    fetched = 0
    consecutive_fail = 0
    coverage_start = None
    fetched_rows = []  # [(code, name, rows)]

    # 探针：整条线路不可达时立即返回，避免 18 连发空耗
    try:
        flow_history(NATIONAL_TEAM_ETFS[0][0])
    except Exception as e:  # noqa: BLE001 上游边界：探针任何失败都视为线路不可达
        logger.warning('国家队资金流探针失败，跳过本轮: %s', e)
        return _unavailable_payload(cache_key, ttl, 'custom' if custom else period, window_start, str(e))

    for code, name in NATIONAL_TEAM_ETFS:
        if is_cancelled():
            logger.warning('国家队资金流请求已超时取消，中止剩余标的抓取')
            break
        if consecutive_fail >= _NTF_CONSECUTIVE_FAIL_LIMIT:
            logger.error('国家队资金流连续失败 %d 只，提前终止', consecutive_fail)
            break
        try:
            was_cached = cache_get(f'em_fflow_hist_{code}', _FLOW_HIST_TTL) is not None
            rows = flow_history(code)
        except Exception as e:  # noqa: BLE001  单只失败不阻断整体
            failed_codes.append(code)
            consecutive_fail += 1
            logger.warning('资金流历史 %s 获取失败: %s', code, e)
            continue
        consecutive_fail = 0
        fetched += 1
        if rows:
            coverage_start = min(coverage_start or rows[0]['date'], rows[0]['date'])
        fetched_rows.append((code, name, rows))
        if not was_cached:
            _sleep_cancelable(_FLOW_FETCH_INTERVAL)

    # 1d/3d/5d 统一按所有成功标的的共同最新交易日集合对齐（红线 7：不把 A 的今天和 B 的昨天相加，M2）
    target_dates = None
    if trading_tail and fetched_rows:
        all_dates = sorted({r['date'] for _c, _n, rs in fetched_rows for r in rs if r.get('date')})
        target_dates = set(all_dates[-trading_tail:]) if all_dates else set()

    incomplete_codes = []
    for code, name, rows in fetched_rows:
        if target_dates is not None:
            win_rows = [r for r in rows if r.get('date') in target_dates]
            is_complete = len(win_rows) == len(target_dates) and len(target_dates) > 0
        else:
            win_rows = [r for r in rows if window_start <= r['date'] <= window_end]
            is_complete = bool(win_rows)

        if target_dates is not None and not is_complete:
            # 窗口日期不齐（例如 push2delay 滞后只给前一日）：如实标不可用，不混入跨标的合计
            incomplete_codes.append(code)
            items.append({
                'code': code,
                'name': name,
                'available': False,
                'days': len(win_rows),
                'total_main_net': None,
                'up_days': 0,
                'down_days': 0,
                'last_close': win_rows[-1]['close'] if win_rows else None,
                'window_change_pct': None,
            })
            continue

        main_vals = [r['main_net'] for r in win_rows if r.get('main_net') is not None]
        total_main = sum(main_vals) if main_vals else None
        for r in win_rows:
            if r.get('main_net') is not None:
                daily_total[r['date']] = daily_total.get(r['date'], 0.0) + r['main_net']
        closes = [r['close'] for r in win_rows if r.get('close') is not None]
        window_change = (
            round((closes[-1] / closes[0] - 1) * 100, 3)
            if len(closes) >= 2 and closes[0] else None
        )
        items.append({
            'code': code,
            'name': name,
            'available': bool(win_rows),
            'days': len(win_rows),
            'total_main_net': total_main,
            'up_days': sum(1 for v in main_vals if v > 0),
            'down_days': sum(1 for v in main_vals if v < 0),
            'last_close': closes[-1] if closes else None,
            'window_change_pct': window_change,
        })

    items.sort(key=lambda x: (x['total_main_net'] is not None, x['total_main_net'] or 0), reverse=True)
    daily_series = [
        {'date': d, 'main_net': round(v, 2)}
        for d, v in sorted(daily_total.items())
    ]
    valued = [i for i in items if i['available'] and i['total_main_net'] is not None]
    grand_total = sum(i['total_main_net'] for i in valued) if valued else None
    end_date = daily_series[-1]['date'] if daily_series else None

    notes = []
    if coverage_start and window_start < coverage_start:
        notes.append(f'区间起点早于上游覆盖范围，实际自 {coverage_start} 起计算')
    if incomplete_codes:
        notes.append(f'{len(incomplete_codes)} 只标的缺少目标交易日数据，已排除出合计')

    data = {
        'period': 'custom' if custom else period,
        'start': window_start,
        'end_requested': window_end if custom else None,
        'coverage_start': coverage_start,
        'end': end_date,
        'truncated': bool(coverage_start and window_start < coverage_start),
        'available': fetched > 0,
        'items': items,
        'total_daily': daily_series,
        'summary': {
            'etf_count': len(NATIONAL_TEAM_ETFS),
            'fetched_count': fetched,
            'available_count': len(valued),
            'total_main_net': grand_total,
            'inflow_count': sum(1 for i in valued if i['total_main_net'] > 0),
            'outflow_count': sum(1 for i in valued if i['total_main_net'] < 0),
        },
        'failed_codes': failed_codes,
        'message': '' if fetched else '历史资金流暂不可用（上游限流或网络异常）',
        'note': '；'.join(notes),
    }
    # 先写缓存再取 meta（meta 读缓存状态，顺序颠倒会把本次写入标成 unavailable）
    # 只缓存完整结果；部分失败时下次请求仅重试失败标的（成功的走单只缓存）
    is_partial = 0 < fetched < len(NATIONAL_TEAM_ETFS)
    if fetched == len(NATIONAL_TEAM_ETFS):
        cache_set(cache_key, data)
    data['meta'] = _cache_meta(
        cache_key, ttl,
        _flow_source(),
        fetched > 0,
        source_data_date=end_date,
        disclaimer=(
            '历史主力净流入来自东方财富，上游仅提供最近约 120 个交易日，'
            '更早区间无法计算；为当日资金快照口径，不代表真实持仓变化。'
        ),
        **({'fresh_uncached': True} if is_partial else {}),
    )
    return data


def _unavailable_payload(cache_key, ttl, period, start, reason):
    """上游整条线路不可达时的快速失败响应（不缓存，便于网络恢复后重试）。"""
    return {
        'period': period,
        'start': start,
        'coverage_start': None,
        'end': None,
        'available': False,
        'items': [],
        'total_daily': [],
        'summary': {
            'etf_count': len(NATIONAL_TEAM_ETFS),
            'fetched_count': 0,
            'available_count': 0,
            'total_main_net': None,
            'inflow_count': 0,
            'outflow_count': 0,
        },
        'failed_codes': [],
        # reason 只进日志（调用方已记录），不回显上游异常原文（SEC-07）
        'message': '东财资金流线路当前不可达，稍后可重试',
        'meta': _cache_meta(
            cache_key, ttl, _flow_source(), False,
            disclaimer='历史主力净流入来自东方财富，上游仅提供最近约 120 个交易日。',
        ),
    }
