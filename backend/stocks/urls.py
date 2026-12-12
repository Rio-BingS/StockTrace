from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    StockViewSet,
    dashboard,
    market_overview,
    market_trend,
    market_sectors,
    market_national_etf,
    market_national_etf_flow,
    market_fund_flow_window,
    market_northbound_window,
    market_etf_radar,
    market_etf_detail,
    market_stock_margin,
    market_institutions,
    alert_list,
    alert_detail,
    alert_event_list,
    alert_event_read,
    screener_preset_list,
    screener_preset_detail,
    stock_group_list,
    stock_group_detail,
)
from .ai.views import (
    AiProviderViewSet,
    ai_job_detail,
    stock_ai_analysis,
    screener,
    screener_ai,
    screener_ai_comment,
)
from .health import health
from .strategy.views import (
    strategy_etf_allocation,
    strategy_macro,
    strategy_pead,
    strategy_pead_ai_analyze,
    strategy_risk,
)

router = DefaultRouter()
router.register(r'stocks', StockViewSet, basename='stock')
router.register(r'ai-providers', AiProviderViewSet, basename='ai-provider')

urlpatterns = [
    path('health/', health, name='health'),
    path('', include(router.urls)),
    path('stocks/<int:pk>/ai-analysis/', stock_ai_analysis, name='stock-ai-analysis'),
    path('ai/jobs/<str:job_id>/', ai_job_detail, name='ai-job-detail'),
    path('screener/', screener, name='screener'),
    path('screener/ai/', screener_ai, name='screener-ai'),
    path('screener/ai/comment/', screener_ai_comment, name='screener-ai-comment'),
    path('screener/presets/', screener_preset_list, name='screener-preset-list'),
    path('screener/presets/<int:pk>/', screener_preset_detail, name='screener-preset-detail'),
    path('alerts/', alert_list, name='alert-list'),
    path('alerts/<int:pk>/', alert_detail, name='alert-detail'),
    path('alerts/events/', alert_event_list, name='alert-event-list'),
    path('alerts/events/read/', alert_event_read, name='alert-event-read'),
    path('stock-groups/', stock_group_list, name='stock-group-list'),
    path('stock-groups/<int:pk>/', stock_group_detail, name='stock-group-detail'),
    path('dashboard/', dashboard, name='dashboard'),
    path('market/', market_overview, name='market-overview'),
    path('market/trend/', market_trend, name='market-trend'),
    path('market/sectors/', market_sectors, name='market-sectors'),
    path('market/national-etf/', market_national_etf, name='market-national-etf'),
    path('market/national-etf/flow/', market_national_etf_flow, name='market-national-etf-flow'),
    path('market/market-flow/', market_fund_flow_window, name='market-fund-flow-window'),
    path('market/northbound/', market_northbound_window, name='market-northbound-window'),
    path('market/etf-radar/', market_etf_radar, name='market-etf-radar'),
    path('market/etfs/<str:code>/', market_etf_detail, name='market-etf-detail'),
    path('market/stock-margin/<str:code>/', market_stock_margin, name='market-stock-margin'),
    path('market/institutions/', market_institutions, name='market-institutions'),
    # 策略中心（四层个人投研体系）
    path('strategy/macro/', strategy_macro, name='strategy-macro'),
    path('strategy/risk/', strategy_risk, name='strategy-risk'),
    path('strategy/etf-allocation/', strategy_etf_allocation, name='strategy-etf-allocation'),
    path('strategy/pead/', strategy_pead, name='strategy-pead'),
    path('strategy/pead/ai-analyze/', strategy_pead_ai_analyze, name='strategy-pead-ai-analyze'),
]
