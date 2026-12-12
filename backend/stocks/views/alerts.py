"""价格提醒：规则 CRUD 与触发记录。"""

from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..common.envelope import list_response
from ..common.params import parse_bool
from ..models import Stock
from ..serializers import AlertSerializer


_MAX_READ_IDS = 500


def _parse_positive_int(raw):
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw if 0 < raw <= 2**63 - 1 else None
    if isinstance(raw, str) and raw.strip().isdigit():
        val = int(raw.strip())
        return val if 0 < val <= 2**63 - 1 else None
    return None


def _alert_rule_error(stock_id, rule_type, threshold_raw):
    """校验创建提醒的入参；通过返回 None，否则返回错误消息。"""
    from decimal import Decimal, InvalidOperation

    from ..models import PriceAlert as _PA

    if stock_id is None or stock_id == '':
        return '缺少 stock_id'
    parsed_id = _parse_positive_int(stock_id)
    if parsed_id is None:
        return 'stock_id 必须是正整数'
    if not Stock.objects.filter(id=parsed_id, is_active=True).exists():
        return 'stock_id 不存在或未关注'
    if rule_type not in dict(_PA.RULE_CHOICES):
        return f'rule_type 不支持，可选：{", ".join(k for k, _ in _PA.RULE_CHOICES)}'
    if isinstance(threshold_raw, bool):
        return 'threshold 必须是数字'
    try:
        threshold = Decimal(str(threshold_raw))
    except (TypeError, InvalidOperation):
        return 'threshold 必须是数字'
    if not threshold.is_finite():
        return 'threshold 必须是数字'
    if abs(threshold) >= Decimal('1e8'):
        return 'threshold 超出范围'
    # 先按模型 4 位小数精度量化再校验 >0 / !=0，避免 0.00001 量化成 0 变成每日必触发
    quantized = _normalize_threshold(rule_type, threshold)
    if rule_type in (_PA.PRICE_ABOVE, _PA.PRICE_BELOW) and quantized <= 0:
        return '价格阈值必须大于 0'
    if rule_type in (_PA.DAILY_PCT_ABOVE, _PA.DAILY_PCT_BELOW) and quantized == 0:
        return '涨跌幅阈值不能为 0'
    return None


def _normalize_threshold(rule_type, raw):
    """阈值统一为 4 位小数的 Decimal（模型 decimal_places=4）；涨跌幅规则存绝对值。

    旧实现把请求里的原值直接交给 ORM（ALG-14）：字符串/浮点各走各的转换，
    超精度的值在 SQLite 下原样落库；涨跌幅规则的负数阈值则让「涨幅达到 -2%」
    几乎每天触发。评估端已按绝对值判断，这里存绝对值让展示与判断一致。
    """
    from decimal import ROUND_HALF_UP, Decimal

    from ..models import PriceAlert as _PA

    value = Decimal(str(raw)).quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)
    if rule_type in (_PA.DAILY_PCT_ABOVE, _PA.DAILY_PCT_BELOW):
        value = abs(value)
    return value


@api_view(['GET', 'POST'])
def alert_list(request):
    """提醒规则列表 / 创建（同一股同一规则类型允许并存，由用户自己管理）"""
    from ..models import AlertEvent, PriceAlert

    if request.method == 'GET':
        alerts = PriceAlert.objects.select_related('stock').all()
        unread = AlertEvent.objects.filter(is_read=False).count()
        return Response({'unread_count': unread, 'items': AlertSerializer(alerts, many=True).data})

    if not isinstance(request.data, dict):
        return Response({'detail': '请求体必须是 JSON 对象'}, status=status.HTTP_400_BAD_REQUEST)
    stock_id = request.data.get('stock_id')
    rule_type = request.data.get('rule_type')
    raw_note = request.data.get('note')
    if raw_note is not None and not isinstance(raw_note, str):
        return Response({'detail': 'note 必须是字符串'}, status=status.HTTP_400_BAD_REQUEST)
    error = _alert_rule_error(stock_id, rule_type, request.data.get('threshold'))
    if error:
        return Response({'detail': error}, status=status.HTTP_400_BAD_REQUEST)
    alert = PriceAlert.objects.create(
        stock_id=_parse_positive_int(stock_id),
        rule_type=rule_type,
        threshold=_normalize_threshold(rule_type, request.data.get('threshold')),
        note=(raw_note or '').strip()[:100],
    )
    return Response(AlertSerializer(alert).data, status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'DELETE'])
def alert_detail(request, pk):
    """启用/停用（PATCH {is_active}）或删除提醒规则"""
    from ..models import PriceAlert

    alert = PriceAlert.objects.filter(id=pk).select_related('stock').first()
    if alert is None:
        return Response({'detail': '提醒不存在'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'DELETE':
        alert.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    if not isinstance(request.data, dict):
        return Response({'detail': '请求体必须是 JSON 对象'}, status=status.HTTP_400_BAD_REQUEST)
    update_fields = []
    if 'is_active' in request.data:
        # 按 DRF 布尔口径解析（ALG-14）：bool("false") 是 True，旧实现会把停用请求当启用
        from rest_framework import serializers as drf_serializers

        try:
            alert.is_active = drf_serializers.BooleanField().to_internal_value(request.data['is_active'])
        except drf_serializers.ValidationError:
            return Response({'detail': 'is_active 必须是布尔值'}, status=status.HTTP_400_BAD_REQUEST)
        update_fields.append('is_active')
    if 'note' in request.data:
        raw_note = request.data.get('note')
        if raw_note is not None and not isinstance(raw_note, str):
            return Response({'detail': 'note 必须是字符串'}, status=status.HTTP_400_BAD_REQUEST)
        alert.note = (raw_note or '').strip()[:100]
        update_fields.append('note')
    if update_fields:
        alert.save(update_fields=update_fields)
    return Response(AlertSerializer(alert).data)


ALERT_EVENT_LIMIT = 100


@api_view(['GET'])
def alert_event_list(request):
    """提醒触发记录（最近 100 条）；?unread=1 只看未读"""
    from ..models import AlertEvent

    events = AlertEvent.objects.select_related('alert', 'stock')
    # 旧口径只认小写 '1'/'true'，保持不变
    unread_only = parse_bool(request.query_params.get('unread'), truthy=('1', 'true'), ignore_case=False)
    if unread_only:
        events = events.filter(is_read=False)
    # 多取一条判断是否截断，外壳模式通过 meta.truncated 告知前端（ARC-04）
    rows = list(events[:ALERT_EVENT_LIMIT + 1])
    truncated = len(rows) > ALERT_EVENT_LIMIT
    return list_response(request, [{
        'id': event.id,
        'alert_id': event.alert_id,
        'stock_id': event.stock_id,
        'code': event.stock.code if event.stock else None,
        'name': event.stock.name if event.stock else None,
        'message': event.message,
        'trade_date': event.trade_date,
        'is_read': event.is_read,
        'created_at': event.created_at,
    } for event in rows[:ALERT_EVENT_LIMIT]], meta={
        'limit': ALERT_EVENT_LIMIT,
        'truncated': truncated,
        'unread_only': unread_only,
    })


@api_view(['POST'])
def alert_event_read(request):
    """标记已读：POST {ids: [..]} 或不传 ids 全部已读"""
    from ..models import AlertEvent

    if not isinstance(request.data, dict):
        return Response({'detail': '请求体必须是 JSON 对象'}, status=status.HTTP_400_BAD_REQUEST)
    ids = request.data.get('ids')
    qs = AlertEvent.objects.all()
    if ids is not None:
        if not isinstance(ids, list):
            return Response({'detail': 'ids 必须是数组'}, status=status.HTTP_400_BAD_REQUEST)
        if len(ids) > _MAX_READ_IDS:
            return Response({'detail': f'ids 单次最多 {_MAX_READ_IDS} 条'}, status=status.HTTP_400_BAD_REQUEST)
        parsed = []
        for item in ids:
            val = _parse_positive_int(item)
            if val is None:
                return Response({'detail': 'ids 元素必须是正整数'}, status=status.HTTP_400_BAD_REQUEST)
            parsed.append(val)
        qs = qs.filter(id__in=parsed)
    updated = qs.filter(is_read=False).update(is_read=True)
    return Response({'marked': updated})
