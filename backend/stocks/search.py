"""股票代码/名称搜索（A 股全量列表带 30 分钟进程内缓存 + 单飞 + 失败冷却 + 超时保护，M11）。"""

import logging
import threading
import time

import akshare as ak
import pandas as pd

from .common.upstream import call_with_deadline

logger = logging.getLogger(__name__)

# A股列表缓存（30分钟过期；失败冷却 5 分钟，避免反复阻塞请求线程）
_stock_list_cache = {'df': None, 'expires': 0, 'fail_until': 0}
_stock_list_lock = threading.Lock()
_STOCK_LIST_TTL = 1800
_STOCK_LIST_FAIL_TTL = 300


def _get_stock_list():
    """获取A股全量列表（带缓存、单飞锁、失败冷却与超时边界，M11）。"""
    now = time.time()
    if _stock_list_cache['df'] is not None and now < _stock_list_cache['expires']:
        return _stock_list_cache['df']
    if now < _stock_list_cache.get('fail_until', 0):
        return _stock_list_cache['df'] if _stock_list_cache['df'] is not None else pd.DataFrame(columns=['code', 'name'])

    with _stock_list_lock:
        now = time.time()
        if _stock_list_cache['df'] is not None and now < _stock_list_cache['expires']:
            return _stock_list_cache['df']
        if now < _stock_list_cache.get('fail_until', 0):
            return _stock_list_cache['df'] if _stock_list_cache['df'] is not None else pd.DataFrame(columns=['code', 'name'])
        try:
            df = call_with_deadline(ak.stock_info_a_code_name, 'A股列表搜索')
            _stock_list_cache['df'] = df
            _stock_list_cache['expires'] = time.time() + _STOCK_LIST_TTL
            _stock_list_cache['fail_until'] = 0
            logger.info("A股列表缓存刷新，共 %s 条", len(df))
            return df
        except Exception as e:
            # 上游边界：akshare/超时异常类型不固定；进入 5 分钟失败冷却，有旧缓存沿用旧缓存
            _stock_list_cache['fail_until'] = time.time() + _STOCK_LIST_FAIL_TTL
            logger.warning("获取A股列表失败（%ss 内冷却）: %s", _STOCK_LIST_FAIL_TTL, e, exc_info=True)
            if _stock_list_cache['df'] is not None:
                return _stock_list_cache['df']
            return pd.DataFrame(columns=['code', 'name'])


def search_stocks(keyword, limit=20):
    """
    按代码或名称模糊搜索股票

    Args:
        keyword: 搜索关键词
        limit: 最多返回条数

    Returns:
        list[dict]: [{'code': '000001', 'name': '平安银行'}, ...]
    """
    if not keyword or len(keyword.strip()) < 2:
        return []

    df = _get_stock_list()
    if df.empty:
        return []

    kw = keyword.strip()
    # regex=False：关键词是用户输入，按字面匹配，避免非法/恶意正则 500 或回溯
    mask = df['name'].str.contains(kw, case=False, na=False, regex=False) | \
           df['code'].str.contains(kw, case=False, na=False, regex=False)
    matches = df[mask].head(limit)
    return matches.to_dict('records')
