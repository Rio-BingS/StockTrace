"""策略模块 REST 视图（四层个人投研体系：L1 宏观 / L2 风控 / L3 ETF / L4 PEAD）。"""

from __future__ import annotations

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..ai import jobs as ai_jobs
from ..ai.prompts import DISCLAIMER as AI_DISCLAIMER
from ..ai.views import _job_llm, _run_llm, _submit_job, _wants_async
from ..common.params import parse_bool, positive_int
from ..models import Stock
from .etf_allocation import (
    DEFAULT_POOL,
    ETF_POOLS,
    VALID_MA_DAYS,
    VALID_REBAL,
    VALID_TOP_K,
    get_etf_allocation,
)
from .macro import DEFAULT_INDEX, ERP_INDICES, get_macro_erp
from .pead import (
    VALID_MODES as PEAD_MODES,
    VALID_SORTS as PEAD_SORTS,
    build_pead_ai_messages,
    get_pead_screener,
    is_valid_code,
    is_valid_period,
    lookup_pead_record,
)
from .risk import get_risk_dashboard

PEAD_AI_PURPOSE = 'pead_analysis'
JOB_PEAD_ANALYSIS = 'pead_analysis'


def _parse_float_param(params, key, default, lo, hi):
    raw = params.get(key)
    if raw in (None, ''):
        return default, None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None, f'{key} 必须是数字'
    if val < lo or val > hi:
        return None, f'{key} 须在 {lo} 到 {hi} 之间'
    return val, None


def _parse_optional_bool(params, key, default):
    raw = params.get(key)
    if raw in (None, ''):
        return default
    return parse_bool(raw)


@api_view(['GET'])
def strategy_macro(request):
    """L1 宏观水位：股债性价比 ERP + 宽基估值分位 + 历史前瞻赔率。

    可选查询参数：
    - index: 沪深300 / 上证50 / 中证500 / 中证1000（默认 沪深300）
    - force: 1/true 强制绕过缓存重拉上游
    """
    index_name = (request.query_params.get('index') or DEFAULT_INDEX).strip()
    if index_name not in ERP_INDICES:
        return Response(
            {'detail': f'index 仅支持：{" / ".join(ERP_INDICES)}'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    force = parse_bool(request.query_params.get('force'))
    data = get_macro_erp(selected_index=index_name, force=force)
    return Response(data)


@api_view(['GET'])
def strategy_risk(request):
    """L2 中观风控：市场宽度（新高新低）+ 行业成交额拥挤度 + 宽基 ETF 份额异动。"""
    force = parse_bool(request.query_params.get('force'))
    data = get_risk_dashboard(force=force)
    return Response(data)


@api_view(['GET'])
def strategy_etf_allocation(request):
    """L3 跨资产 ETF 配置：全天候逆波动率核心底仓 + 双动量卫星参考 + 无前视回测。

    可选查询参数：
    - pool: domestic / global（默认 domestic）
    - vol_window: 全天候波动率窗口（20–120，默认 60）
    - lookback: 双动量斜率窗口（10–60，默认 25）
    - ma_days: 绝对动量均线（0/60/120/200，默认 120）
    - top_k: 双动量持仓只数（1/2，默认 1）
    - rebal: 双动量调仓频率（W/2W/M，默认 W）
    - force: 1/true 强制绕过缓存重拉
    """
    pool = (request.query_params.get('pool') or DEFAULT_POOL).strip()
    if pool not in ETF_POOLS:
        return Response(
            {'detail': f'pool 仅支持：{" / ".join(ETF_POOLS)}'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    rebal = (request.query_params.get('rebal') or 'W').strip().upper()
    if rebal not in VALID_REBAL:
        return Response(
            {'detail': f'rebal 仅支持：{" / ".join(VALID_REBAL)}'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    ma_raw = request.query_params.get('ma_days')
    if ma_raw in (None, ''):
        ma_days = 120
    else:
        try:
            ma_days = int(ma_raw)
        except (TypeError, ValueError):
            ma_days = -1
        if ma_days not in VALID_MA_DAYS:
            return Response(
                {'detail': f'ma_days 仅支持：{", ".join(str(x) for x in VALID_MA_DAYS)}'},
                status=status.HTTP_400_BAD_REQUEST,
            )
    top_k_raw = request.query_params.get('top_k')
    if top_k_raw in (None, ''):
        top_k = 1
    else:
        try:
            top_k = int(top_k_raw)
        except (TypeError, ValueError):
            top_k = -1
        if top_k not in VALID_TOP_K:
            return Response(
                {'detail': f'top_k 仅支持：{", ".join(str(x) for x in VALID_TOP_K)}'},
                status=status.HTTP_400_BAD_REQUEST,
            )

    vol_window = max(20, min(120, positive_int(request.query_params, 'vol_window', 60)))
    lookback = max(10, min(60, positive_int(request.query_params, 'lookback', 25)))
    force = parse_bool(request.query_params.get('force'))

    data = get_etf_allocation(
        pool=pool,
        vol_window=vol_window,
        lookback=lookback,
        ma_days=ma_days,
        top_k=top_k,
        rebal=rebal,
        force=force,
    )
    return Response(data)


@api_view(['GET'])
def strategy_pead(request):
    """L4 业绩超预期（PEAD）筛选：业绩预告/正式财报 + 质量滤网。

    可选查询参数：
    - mode: forecast（业绩预告+质量底表）/ report（正式财报高增），默认 forecast
    - period: YYYY0331 / YYYY0630 / YYYY0930 / YYYY1231（不传则自动选最近有效报告期）
    - only_positive: 1/0（forecast 模式仅看预增/略增/扭亏/续盈，默认 1）
    - min_growth: 最低净利润同比增速（%，默认 30）
    - min_roe: 最低 ROE（%，默认 5）
    - require_positive_ocf: 1/0（要求每股经营现金流 > 0，默认 1）
    - require_qoq: 1/0（report 模式要求季度环比 > 0，默认 1）
    - require_deducted_ok: 1/0（forecast 模式剔除扣非为负或显著落后归母，默认 0）
    - exclude_st: 1/0（排除 ST/退市股，默认 1）
    - sort_by: announce_date / growth / roe（默认 announce_date）
    - q: 代码/简称/行业模糊筛选
    - limit: 返回上限（10–150，默认 60）
    - force: 1/true 强制绕过缓存重拉
    """
    qp = request.query_params
    mode = (qp.get('mode') or 'forecast').strip().lower()
    if mode not in PEAD_MODES:
        return Response(
            {'detail': f'mode 仅支持：{" / ".join(PEAD_MODES)}'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    period = (qp.get('period') or '').strip() or None
    if period is not None and not is_valid_period(period):
        return Response(
            {'detail': 'period 格式须为报告期 YYYY0331 / YYYY0630 / YYYY0930 / YYYY1231'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    sort_by = (qp.get('sort_by') or 'announce_date').strip().lower()
    if sort_by not in PEAD_SORTS:
        return Response(
            {'detail': f'sort_by 仅支持：{" / ".join(PEAD_SORTS)}'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    min_growth, err = _parse_float_param(qp, 'min_growth', 30.0, 0.0, 2000.0)
    if err:
        return Response({'detail': err}, status=status.HTTP_400_BAD_REQUEST)
    min_roe, err = _parse_float_param(qp, 'min_roe', 5.0, -100.0, 200.0)
    if err:
        return Response({'detail': err}, status=status.HTTP_400_BAD_REQUEST)

    only_positive = _parse_optional_bool(qp, 'only_positive', True)
    require_positive_ocf = _parse_optional_bool(qp, 'require_positive_ocf', True)
    require_qoq = (
        None if qp.get('require_qoq') in (None, '') else parse_bool(qp.get('require_qoq'))
    )
    require_deducted_ok = _parse_optional_bool(qp, 'require_deducted_ok', False)
    exclude_st = _parse_optional_bool(qp, 'exclude_st', True)
    search = (qp.get('q') or '').strip()[:40]
    limit = max(10, min(150, positive_int(qp, 'limit', 60)))
    force = parse_bool(qp.get('force'))

    data = get_pead_screener(
        mode=mode,
        period=period,
        only_positive=only_positive,
        min_growth=min_growth,
        min_roe=min_roe,
        require_positive_ocf=require_positive_ocf,
        require_qoq=require_qoq,
        require_deducted_ok=require_deducted_ok,
        exclude_st=exclude_st,
        sort_by=sort_by,
        search=search,
        limit=limit,
        force=force,
    )
    return Response(data)


def _pead_ai_invoke(messages):
    return lambda client: client.chat(messages, max_tokens=1000)


@ai_jobs.register(JOB_PEAD_ANALYSIS)
def _pead_ai_job(params):
    stock = (
        Stock.objects.filter(pk=params.get('stock_id')).first()
        if params.get('stock_id')
        else None
    )
    text, failed = _job_llm(
        PEAD_AI_PURPOSE, params, _pead_ai_invoke(params['messages']), stock=stock,
    )
    if failed:
        return failed
    return 200, {
        'code': params.get('code'),
        'name': params.get('name'),
        'period': params.get('period'),
        'period_label': params.get('period_label'),
        'announce_date': params.get('announce_date'),
        'analysis': text,
        'disclaimer': AI_DISCLAIMER,
    }


@api_view(['POST'])
def strategy_pead_ai_analyze(request):
    """L4 业绩超预期单股 AI 公告拆解：按需触发，支持 ?async=1 后台任务排队。

    入参 JSON：{"code": "600519", "period": "20260930", "mode": "forecast"}。
    所有财务数字与公告文本均由服务端按 (code, period, mode) 查数组装（AIX-01），不信任客户端数字。
    """
    body = request.data if isinstance(request.data, dict) else {}
    code = str(body.get('code') or '').strip()
    period = str(body.get('period') or '').strip()
    mode = str(body.get('mode') or 'forecast').strip().lower()

    if not is_valid_code(code):
        return Response({'detail': 'code 须为 6 位股票代码'}, status=status.HTTP_400_BAD_REQUEST)
    if not is_valid_period(period):
        return Response(
            {'detail': 'period 须为有效报告期（YYYY0331 / YYYY0630 / YYYY0930 / YYYY1231）'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if mode not in PEAD_MODES:
        return Response(
            {'detail': f'mode 仅支持：{" / ".join(PEAD_MODES)}'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    record = lookup_pead_record(code, period, mode=mode)
    if record is None:
        return Response(
            {'detail': f'{period} 期数据中未找到 {code}，请刷新列表后重试'},
            status=status.HTTP_404_NOT_FOUND,
        )

    messages = build_pead_ai_messages(record)
    stock = Stock.objects.filter(code=code, is_active=True).first()
    meta_fields = {
        'code': record['code'],
        'name': record.get('name') or '',
        'period': record['period'],
        'period_label': record.get('period_label') or '',
        'announce_date': record.get('announce_date'),
    }

    if _wants_async(request):
        return _submit_job(
            PEAD_AI_PURPOSE,
            JOB_PEAD_ANALYSIS,
            {'messages': messages, 'stock_id': stock.id if stock else None, **meta_fields},
            stock=stock,
        )

    text, failed = _run_llm(PEAD_AI_PURPOSE, _pead_ai_invoke(messages), stock=stock)
    if failed:
        return failed
    return Response({**meta_fields, 'analysis': text, 'disclaimer': AI_DISCLAIMER})
