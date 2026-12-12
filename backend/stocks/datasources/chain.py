"""个股数据源优先级与多源 failover（从 services 拆出，ARC-01）。

数据源优先级（自动切换）：东方财富 → 新浪 → BaoStock → 腾讯；名称查询优先轻量源。
failover 本身走 market._sources.SourceChain（ARC-03，全项目唯一实现）。
"""

import logging
import time

import pandas as pd

from .baostock import BaoStockSource
from .base import _filter_minute_range
from .eastmoney import EastMoneySource
from .sina import SinaSource
from .tencent import TencentSource

logger = logging.getLogger(__name__)

# 数据源列表（按优先级排序）
DATA_SOURCES = [EastMoneySource(), SinaSource(), BaoStockSource(), TencentSource()]
# 名称查询优先轻量源，避免东财全市场快照拖垮 1H2G
NAME_SOURCES = [BaoStockSource(), SinaSource(), EastMoneySource()]


def _stock_backoff(attempt):
    """个股链路换源前的等待：第 1、2 个源失败后 1s，之后 2s（与原顺序重试一致）"""
    return min(2 ** attempt, 2)


def _source_call(source, method_name, attempts=None):
    """把数据源方法包成 SourceChain 候选；分钟线按请求区间过滤（DAT-01）

    attempts：可选列表，每次真正调用追加 (源名, 异常或 None)，供 _try_sources
    在全部失败时区分「有源抛异常」与「都只是返回空」。
    """
    def call(*args, **kwargs):
        try:
            result = getattr(source, method_name)(*args, **kwargs)
        except Exception as e:
            # 只记录后原样抛出，由 SourceChain 统一做 failover 与冷却
            if attempts is not None:
                attempts.append((source.name, e))
            raise
        if attempts is not None:
            attempts.append((source.name, None))
        if method_name == 'fetch_minute' and len(args) >= 3:
            # 按请求区间过滤；过滤后为空（源返回的全是别的日子）视为该源无数据
            before = len(result) if isinstance(result, pd.DataFrame) else 0
            result = _filter_minute_range(result, args[1], args[2])
            if before and (result is None or result.empty):
                logger.info(
                    "数据源 %s 分钟线 %s 根均不在 "
                    "%s~%s 内，尝试下一个",
                    source.name, before, args[1], args[2]
                )
        return result
    return call


def _try_sources(method_name, *args, sources=None, predicate=None, **kwargs):
    """
    依次尝试多个数据源，成功则返回 (source, result)，全部失败返回 (None, None)

    走统一的 SourceChain（ARC-03）：保持原有顺序与换源退避（1s, 1s, 2s），并获得
    源冷却——同一源同一方法连续抛异常 2 次后冷却 180s，冷却期内直接跳过。
    空结果（该区间确实无数据）只换下一个源，不计入冷却。
    predicate: 可选结果完整性校验（如已收盘日 K 必须包含 end_date）；不满足时继续
    尝试下一个源，若所有源均不满足则回退到首个非空结果，避免接受「缺当天」而漏试备用源（M5）。

    Args:
        method_name: 数据源方法名 'fetch_daily' / 'fetch_minute' / 'fetch_stock_name'
        sources: 可选数据源列表，默认 DATA_SOURCES
    """
    from ..market._sources import SourceChain

    source_list = sources if sources is not None else DATA_SOURCES
    by_name = {}
    candidates = []
    attempts = []
    partial_fallback = [None, None]  # (source, result)

    def _wrap_predicate(source, fn):
        if predicate is None:
            return fn

        def checked(*a, **kw):
            res = fn(*a, **kw)
            if res is None or (isinstance(res, pd.DataFrame) and res.empty):
                return res
            if predicate(res):
                return res
            logger.info("数据源 %s 返回的 %s 缺少目标日期，继续尝试下一个源", source.name, method_name)
            if partial_fallback[0] is None:
                partial_fallback[0], partial_fallback[1] = source, res
            return None

        return checked

    for source in source_list:
        chain_name = f'stock_{source.name}_{method_name}'
        by_name[chain_name] = source
        candidates.append((_wrap_predicate(source, _source_call(source, method_name, attempts)), chain_name))
    chain = SourceChain(
        backoff=_stock_backoff, empty_is_failure=False,
        sleep=lambda sec: time.sleep(sec),  # 运行时取 time.sleep（测试可打桩）
    )
    result, chain_name = chain.run(candidates, *args, **kwargs)
    if chain_name is None:
        if partial_fallback[0] is not None:
            logger.info("所有数据源均未包含完整目标日期，沿用 %s 返回的已有数据", partial_fallback[0].name)
            return partial_fallback[0], partial_fallback[1]
        errors = [(name, e) for name, e in attempts if e is not None]
        if errors:
            name, err = errors[-1]
            logger.error(
                "所有数据源获取 %s 均失败（%s 个源抛异常），"
                "最后错误 [%s]: %s",
                method_name, len(errors), name, err
            )
        elif attempts:
            # 源都正常返回、只是没有数据（如该区间无成交、北交所不支持）：不是故障
            logger.warning("所有数据源获取 %s 均返回空数据（无异常）", method_name)
        else:
            logger.warning("所有数据源获取 %s 均处于冷却，本次未请求上游", method_name)
        return None, None
    source = by_name[chain_name]
    logger.info("数据源 %s 获取 %s 成功", source.name, method_name)
    return source, result
