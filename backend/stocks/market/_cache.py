"""进程内 TTL 缓存、交易日历感知新鲜度与统一 meta 构造（market 包共享）。

新鲜度规则（is_fresh）：
- TTL 内：新鲜。
- TTL 外：若缓存写入时刻已覆盖「最近已完成交易日的收盘」，且当前不在
  数据变化窗口（交易日 09:15–21:00 之外：盘前/夜间/非交易日），也视为
  新鲜——周末与节假日不再触发上游重拉，数据本就不会变。

空结果负缓存（DAT-10）：cache_set 收到空结果（None/空容器/空 DataFrame/
available=False）时只做 60 秒负缓存，不走上面的收盘后保鲜；已有好数据时不覆盖，
只记下失败时刻，60 秒内 cache_get 返回旧的好数据（meta 显示 stale），避免上游
故障期间每个请求都重打上游，也避免一次失败把空结果「保鲜」到下个交易日。
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from datetime import datetime, time as dt_time, timedelta, timezone as dt_timezone
from decimal import InvalidOperation

import pandas as pd

logger = logging.getLogger(__name__)

# 进程内缓存条目上限（LRU）：部分 key 含用户可控输入（个股代码、自定义区间日期），
# 无上限时可被异常/恶意请求撑爆内存（1H2G 红线）
_CACHE_MAX_ENTRIES = 256
# 自定义区间/高基数缓存键独立上限：防止大体积自定义窗口挤掉热点键（如 etf_spot_df）
_CUSTOM_CACHE_MAX_ENTRIES = 32
# 空结果（上游失败）负缓存秒数（DAT-10）
_NEG_TTL = 60
_MISS = object()
_cache = OrderedDict()
# 调度线程与请求线程共享缓存（REL-07）：结构变更持锁；新鲜度判断可能查交易日历
# （触网），放在锁外做
_cache_lock = threading.RLock()
# single-flight：key -> [Lock, 等待者计数]，同一 key 只有一个线程打上游
_inflight = {}


def _calendar_enabled():
    """是否用交易日历判断新鲜度（settings 开关，测试 runner 关闭；ARC-02 不再嗅探 sys.argv）"""
    from django.conf import settings

    return getattr(settings, 'STOCKTRACE_MARKET_CALENDAR_ENABLED', True)


def _is_empty_payload(data):
    """空结果：None、空容器、空 DataFrame，或显式 available=False 的 payload"""
    if data is None:
        return True
    if isinstance(data, pd.DataFrame):
        return data.empty
    if isinstance(data, (list, tuple, dict)) and not data:
        return True
    return isinstance(data, dict) and data.get('available') is False


def _touch(key, item):
    """命中即视为最近使用（真 LRU）；条目已被替换/淘汰则不动"""
    with _cache_lock:
        if _cache.get(key) is item:
            _cache.move_to_end(key)


def _is_custom_key(key):
    """自定义区间或高基数日期组合键（可能体积较大且受请求参数驱动）。"""
    if not isinstance(key, str):
        return False
    if 'custom' in key:
        return True
    if key.startswith('trend_') and not key.endswith('__'):
        return True
    if key.startswith('ntf_flow_') and key.count('_') >= 3:
        return True
    return False


def _cache_lookup(key, ttl):
    """区分「未命中」与「命中值为 None 的负缓存」（避免单飞等待者重复回源）。"""
    with _cache_lock:
        item = _cache.get(key)
    if not item:
        return False, _MISS
    now = time.time()
    if item.get('neg'):
        # 负缓存只认 60 秒，不走收盘后保鲜
        return (True, item['data']) if now - item['ts'] <= _NEG_TTL else (False, _MISS)
    if is_fresh(item['ts'], ttl):
        _touch(key, item)
        return True, item['data']
    if now - (item.get('neg_ts') or 0) <= _NEG_TTL:
        # 好数据已过期但上游刚失败：短时间内沿用旧数据，不重打上游
        return True, item['data']
    return False, _MISS


def cache_get(key, ttl):
    hit, data = _cache_lookup(key, ttl)
    return data if hit else None


def cache_set(key, data):
    now = time.time()
    with _cache_lock:
        if _is_empty_payload(data):
            item = _cache.get(key)
            if item and not item.get('neg'):
                item['neg_ts'] = now  # 不覆盖已有好数据
                return
            _cache[key] = {'ts': now, 'data': data, 'neg': True}
        else:
            _cache[key] = {'ts': now, 'data': data}
        _cache.move_to_end(key)
        if _is_custom_key(key):
            custom_keys = [k for k in _cache if _is_custom_key(k)]
            while len(custom_keys) > _CUSTOM_CACHE_MAX_ENTRIES:
                evict = custom_keys.pop(0)
                _cache.pop(evict, None)
        while len(_cache) > _CACHE_MAX_ENTRIES:
            _cache.popitem(last=False)


def _cache_get_or_load(key, ttl, loader):
    """取缓存，未命中时调用 loader() 加载并写入；同一 key 并发只加载一次（single-flight）。

    其余线程等待首个线程加载完成后直接读缓存结果（含 60 秒负缓存，支持 data=None）。
    loader 抛异常时向调用方抛出，不写缓存。
    """
    hit, cached = _cache_lookup(key, ttl)
    if hit:
        return cached
    with _cache_lock:
        entry = _inflight.setdefault(key, [threading.Lock(), 0])
        entry[1] += 1
    try:
        with entry[0]:
            hit, cached = _cache_lookup(key, ttl)
            if hit:
                return cached
            data = loader()
            cache_set(key, data)
            return data
    finally:
        with _cache_lock:
            entry[1] -= 1
            if entry[1] == 0 and _inflight.get(key) is entry:
                del _inflight[key]


def _cache_written_at(key):
    """好数据的写入时间戳（秒）；无条目或仅有负缓存返回 None（DAT-09 快照时效校验用）"""
    with _cache_lock:
        item = _cache.get(key)
    if not item or item.get('neg'):
        return None
    return item['ts']


def stale_or(key, default):
    with _cache_lock:
        item = _cache.get(key)
    return item['data'] if item and not item.get('neg') else default


def _last_session_close():
    """最近已完成交易日的 15:00（薄包装，实现见 trading_calendar，ARC-02）"""
    from .. import trading_calendar

    return trading_calendar.last_session_close()


def _session_date_at(ts):
    """写入时刻 ts 时数据所属的交易日（ISO 字符串）：当日开盘（09:15）后写入算当日，
    否则算之前最近一个交易日；日历未知时返回 None。最多回看 20 天。"""
    from django.utils import timezone

    from ..trading_calendar import is_trading_day

    at = timezone.localtime(datetime.fromtimestamp(ts, tz=dt_timezone.utc))
    day = at.date()
    for _ in range(20):
        if day < at.date() or at.time() >= dt_time(9, 15):
            verdict = is_trading_day(day)
            if verdict is None:
                return None
            if verdict:
                return day.isoformat()
        day -= timedelta(days=1)
    return None


def _data_changing_now(now):
    """交易日 09:15–21:00 数据仍可能变化，沿用 TTL（薄包装，见 trading_calendar）"""
    from .. import trading_calendar

    return trading_calendar.data_changing_now(now)


def is_fresh(ts, ttl):
    if time.time() - ts <= ttl:
        return True
    if not _calendar_enabled():
        return False
    try:
        from django.utils import timezone

        if _data_changing_now(timezone.localtime()):
            return False
        close = _last_session_close()
        return close is not None and ts >= close.timestamp()
    except Exception:
        # 日历推算意外失败按「不新鲜」处理（触发重拉），留痕
        logger.debug("缓存新鲜度的日历判定失败，按不新鲜处理", exc_info=True)
        return False


def _cache_meta(
    cache_key, ttl, source, available, source_data_date=None, disclaimer='', fresh_uncached=False,
):
    """统一市场 API 元数据；缓存状态只使用 fresh/stale/unavailable。"""
    with _cache_lock:
        item = _cache.get(cache_key)
    if not available:
        # 响应本身已不可用时，绝不引用此前残留的好缓存元信息造成 available=False + stale 矛盾（BE-H4）
        cache_status = 'unavailable'
        fetched_at = None
    elif not item or item.get('neg'):
        if fresh_uncached:
            cache_status = 'fresh'
            fetched_at = _local_iso(time.time())
        else:
            cache_status = 'unavailable'
            fetched_at = None
    else:
        cache_status = 'fresh' if is_fresh(item['ts'], ttl) else 'stale'
        fetched_at = _local_iso(item['ts'])

    # data_as_of 是数据本身所属日期（DAT-19）：优先上游给的数据日期；没有时按缓存
    # 写入时刻推算所属交易日；都不知道给 null。不再用「日历上最近收盘日」——
    # stale_or 返回几天前的旧数据时会被误标成最新交易日
    data_as_of = str(source_data_date)[:10] if source_data_date else None
    if data_as_of is None and available and item and not item.get('neg') and _calendar_enabled():
        try:
            data_as_of = _session_date_at(item['ts'])
        except Exception:
            logger.debug("按缓存时刻推算数据所属交易日失败", exc_info=True)
            data_as_of = None

    return {
        'available': bool(available),
        'source': source,
        'source_data_date': source_data_date or None,
        'data_as_of': data_as_of,
        'fetched_at': fetched_at,
        'cache_status': cache_status,
        'disclaimer': disclaimer,
    }


def _attach_meta(
    raw, cache_key, ttl, source, *, source_data_date=None, disclaimer='',
    fresh_uncached=False, force_stale=False,
):
    """浅拷贝纯净业务数据并现算 meta（M1：不把 meta 冻结在缓存对象里）。"""
    out = dict(raw)
    meta = _cache_meta(
        cache_key, ttl, source, bool(out.get('available')),
        source_data_date=source_data_date, disclaimer=disclaimer,
        fresh_uncached=fresh_uncached,
    )
    if force_stale and out.get('available'):
        meta['cache_status'] = 'stale'
    out['meta'] = meta
    return out


def _to_float(val):
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return None
    try:
        return float(val)
    except (TypeError, ValueError, InvalidOperation):
        return None


def _local_iso(ts):
    """时间戳 → 显式按 settings.TIME_ZONE 的 ISO 字符串（DAT-18：不依赖进程 TZ 环境变量）"""
    from django.utils import timezone

    return timezone.localtime(
        datetime.fromtimestamp(ts, tz=dt_timezone.utc),
    ).isoformat(timespec='seconds')


def _now_str():
    """当前本地时间字符串；显式按 settings.TIME_ZONE，不依赖 Django 注入的 TZ（DAT-18）"""
    from django.utils import timezone

    return timezone.localtime().strftime('%Y-%m-%d %H:%M:%S')

