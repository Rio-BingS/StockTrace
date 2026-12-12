"""新浪数据源（日线走 AkShare；分钟线直连 quotes.sina.cn 避免 akshare 额外跑全量日线，M12）。"""

import json
import logging

import akshare as ak
import pandas as pd
import requests

from ..common.codes import exchange_prefix
from .base import DAILY_ALIASES, MINUTE_ALIASES, DataSource, _normalize_ohlcv, _to_numeric_cols

logger = logging.getLogger(__name__)

_ORIG_AK_MINUTE = ak.stock_zh_a_minute
_SINA_MINUTE_URL = 'https://quotes.sina.cn/cn/api/jsonp_v2.php/=/CN_MarketDataService.getKLineData'
_SINA_MINUTE_TIMEOUT = 15


def _fetch_sina_minute_direct(bs_code, period='1', datalen='1970'):
    """直连新浪分钟线 JSONP 接口：不触发 akshare 内部无用的 stock_zh_a_daily(qfq) 与 V8 实例（M12）。"""
    resp = requests.get(
        _SINA_MINUTE_URL,
        params={'symbol': bs_code, 'scale': str(period), 'ma': 'no', 'datalen': str(datalen)},
        headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://finance.sina.com.cn/'},
        timeout=_SINA_MINUTE_TIMEOUT,
    )
    resp.raise_for_status()
    text = resp.text or ''
    start = text.find('(')
    end = text.rfind(')')
    if start < 0 or end <= start:
        return pd.DataFrame()
    payload = text[start + 1:end].strip()
    if not payload or payload == 'null':
        return pd.DataFrame()
    rows = json.loads(payload)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows)


class SinaSource(DataSource):
    """新浪数据源"""
    name = 'sina'

    def fetch_daily(self, symbol, start_date, end_date):
        # 新浪接口需要 sh/sz 前缀
        # 注意：akshare stock_zh_a_daily 内部已把 OHLC round 到 2 位，ETF 走此源时
        # 第 3 位小数已丢失；库字段虽为 3 位（DAT-11），此源无法恢复精度
        bs_code = exchange_prefix(symbol)
        df = ak.stock_zh_a_daily(
            symbol=bs_code, start_date=start_date,
            end_date=end_date, adjust="qfq"
        )
        return _normalize_ohlcv(df, DAILY_ALIASES)

    def fetch_minute(self, symbol, start_dt, end_dt):
        # 新浪分钟线需要 sh/sz 前缀
        bs_code = exchange_prefix(symbol)
        # 注意：该接口固定返回最近 1970 根 bar（约 8 个交易日），不接受日期参数；
        # 按请求区间过滤在 _try_sources 统一做（DAT-01）。
        # 测试若对 ak.stock_zh_a_minute 打桩则沿用桩，生产直连跳过 akshare 附带的全量日线调用（M12）。
        if ak.stock_zh_a_minute is not _ORIG_AK_MINUTE:
            df = ak.stock_zh_a_minute(symbol=bs_code, period="1")
        else:
            df = _fetch_sina_minute_direct(bs_code, period="1")
        df = _normalize_ohlcv(df, MINUTE_ALIASES)
        # 新浪分钟线成交量为「股」、成交额为「元」，原样保留；值为字符串，转数值
        return _to_numeric_cols(df)

    def fetch_stock_name(self, code):
        try:
            df = ak.stock_zh_a_spot()
            # 新浪返回列名编码可能不同，用位置匹配
            code_col = df.columns[0]  # 代码列
            name_col = df.columns[1]  # 名称列
            bs_code = exchange_prefix(code)
            row = df[df[code_col] == bs_code]
            if not row.empty:
                return row.iloc[0][name_col]
        except Exception as e:  # noqa: BLE001 上游边界：akshare 异常类型不固定，失败交给下一个名称源
            logger.warning("新浪获取 %s 名称失败: %s", code, e)
        return None
