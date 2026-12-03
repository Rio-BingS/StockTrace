"""自选分组。"""

from django.db import IntegrityError, transaction
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from ..common.envelope import list_response
from ..serializers import StockGroupSerializer


@api_view(['GET', 'POST'])
def stock_group_list(request):
    """分组列表（含各组活跃股票数）/ 新建"""
    from ..models import StockGroup

    if request.method == 'GET':
        from django.db.models import Count, Q

        groups = StockGroup.objects.annotate(
            active_stock_count=Count('stocks', filter=Q(stocks__is_active=True)),
        )
        # 列表查询用 annotate 算好活跃股票数（PERF-08：旧实现每组一次 count()）
        return list_response(request, StockGroupSerializer(groups, many=True).data)

    if not isinstance(request.data, dict):
        return Response({'detail': '请求体必须是 JSON 对象'}, status=status.HTTP_400_BAD_REQUEST)
    raw_name = request.data.get('name')
    if raw_name is not None and not isinstance(raw_name, str):
        return Response({'detail': '分组名称必须是字符串'}, status=status.HTTP_400_BAD_REQUEST)
    name = (raw_name or '').strip()
    if not name or len(name) > 50:
        return Response({'detail': '分组名称必填且不超过 50 字'}, status=status.HTTP_400_BAD_REQUEST)
    if StockGroup.objects.filter(name=name).exists():
        return Response({'detail': f'分组「{name}」已存在'}, status=status.HTTP_409_CONFLICT)
    try:
        with transaction.atomic():
            group = StockGroup.objects.create(name=name)
    except IntegrityError:  # 并发同名创建（PERF-06）
        return Response({'detail': f'分组「{name}」已存在'}, status=status.HTTP_409_CONFLICT)
    return Response(StockGroupSerializer(group).data, status=status.HTTP_201_CREATED)


@api_view(['PATCH', 'DELETE'])
def stock_group_detail(request, pk):
    """重命名/调序（PATCH {name?, order?}）；删除分组后组内股票变回未分组"""
    from ..models import StockGroup

    group = StockGroup.objects.filter(id=pk).first()
    if group is None:
        return Response({'detail': '分组不存在'}, status=status.HTTP_404_NOT_FOUND)
    if request.method == 'DELETE':
        group.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
    if not isinstance(request.data, dict):
        return Response({'detail': '请求体必须是 JSON 对象'}, status=status.HTTP_400_BAD_REQUEST)
    name = request.data.get('name')
    if name is not None:
        if not isinstance(name, str):
            return Response({'detail': '分组名称必须是字符串'}, status=status.HTTP_400_BAD_REQUEST)
        name = name.strip()
        if not name or len(name) > 50:
            return Response({'detail': '分组名称不能为空且不超过 50 字'}, status=status.HTTP_400_BAD_REQUEST)
        if StockGroup.objects.filter(name=name).exclude(id=group.id).exists():
            return Response({'detail': f'分组「{name}」已存在'}, status=status.HTTP_409_CONFLICT)
        group.name = name
    if 'order' in request.data:
        raw_order = request.data['order']
        if isinstance(raw_order, bool):
            return Response({'detail': 'order 必须是整数'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            order_val = int(raw_order)
        except (TypeError, ValueError):
            return Response({'detail': 'order 必须是整数'}, status=status.HTTP_400_BAD_REQUEST)
        if not (-2147483648 <= order_val <= 2147483647):
            return Response({'detail': 'order 超出整数范围'}, status=status.HTTP_400_BAD_REQUEST)
        group.order = order_val
    try:
        with transaction.atomic():
            group.save()
    except IntegrityError:  # 并发重命名撞名（PERF-06）
        return Response({'detail': f'分组「{name}」已存在'}, status=status.HTTP_409_CONFLICT)
    return Response(StockGroupSerializer(group).data)
