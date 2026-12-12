"""策略中心 L2 中观风控（市场宽度 + 行业成交额拥挤度 + ETF 异动）离线单元测试。"""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd
from django.test import SimpleTestCase, TestCase

from .strategy.risk import (
    classify_breadth_zone,
    compute_breadth_metrics,
    compute_sector_crowding,
)


class RiskComputationTests(SimpleTestCase):
    """纯计算校验：宽度分区、无前视 1 年分位、行业拥挤度占比与集中度告警。"""

    def test_classify_breadth_zone_boundaries(self):
        self.assertEqual(classify_breadth_zone(None, None)['code'], 'unknown')
        self.assertEqual(classify_breadth_zone(12.0, 40.0)['code'], 'ice')
        self.assertEqual(classify_breadth_zone(30.0, 18.0)['code'], 'ice')
        self.assertEqual(classify_breadth_zone(90.0, 88.0)['code'], 'overheat')
        self.assertEqual(classify_breadth_zone(60.0, 62.0)['code'], 'healthy')
        self.assertEqual(classify_breadth_zone(40.0, 45.0)['code'], 'weak')

    def test_breadth_metrics_zero_lookahead_and_ratio(self):
        rows = [
            {
                'date': f'2026-01-{i + 1:02d}',
                'close': 3500 + i,
                'high20': 100 + i * 5,
                'low20': 100,
                'high60': 80 + i * 4,
                'low60': 120,
                'high120': 50,
                'low120': 50,
            }
            for i in range(25)
        ]
        res = compute_breadth_metrics(rows, history_days=10)
        self.assertTrue(res['available'])
        self.assertEqual(len(res['series']), 10)
        self.assertEqual(res['latest']['hl120_ratio'], 50.0)
        self.assertIsNotNone(res['latest']['hl60_pct_1y'])

        # 追加极端未来行不影响先前行的 1 年分位
        ext_rows = list(rows) + [{
            'date': '2026-01-26', 'close': 3000, 'high20': 1, 'low20': 999,
            'high60': 1, 'low60': 999, 'high120': 1, 'low120': 999,
        }]
        ext = compute_breadth_metrics(ext_rows, history_days=30)
        self.assertEqual(ext['series'][-2]['hl60_pct_1y'], res['latest']['hl60_pct_1y'])

    def test_sector_crowding_ranks_and_flags_crowded_industries(self):
        rows = [
            {'name': '半导体', 'turnover': 120.0, 'change_pct': 3.5, 'net_flow': 20.0, 'up_count': 80, 'down_count': 20},
            {'name': '人工智能', 'turnover': 100.0, 'change_pct': 2.1, 'net_flow': 15.0, 'up_count': 70, 'down_count': 30},
            {'name': '银行', 'turnover': 60.0, 'change_pct': -0.5, 'net_flow': -5.0, 'up_count': 10, 'down_count': 30},
            {'name': '煤炭', 'turnover': 40.0, 'change_pct': 0.2, 'net_flow': 1.0, 'up_count': 15, 'down_count': 15},
            {'name': '医药', 'turnover': 80.0, 'change_pct': 1.0, 'net_flow': 4.0, 'up_count': 60, 'down_count': 40},
            {'name': '旅游', 'turnover': 20.0, 'change_pct': -1.0, 'net_flow': -2.0, 'up_count': 5, 'down_count': 25},
        ]
        res = compute_sector_crowding(rows)
        self.assertTrue(res['available'])
        self.assertEqual(res['items'][0]['name'], '半导体')
        self.assertEqual(res['items'][0]['crowd_level'], 'crowded')
        self.assertEqual(res['items'][0]['up_ratio'], 80.0)
        self.assertTrue(res['summary']['concentration_alert'])
        self.assertEqual(res['summary']['total_up'], 240)
        self.assertEqual(res['summary']['total_down'], 160)
        self.assertEqual(res['summary']['market_up_ratio'], 60.0)


class StrategyRiskApiTests(TestCase):
    """REST 接口 /api/strategy/risk/ 集成测试（全量 mock，不触网）。"""

    def _mock_hl_df(self):
        dates = pd.bdate_range('2026-08-01', periods=30)
        return pd.DataFrame({
            'date': [d.date() for d in dates],
            'close': [3600.0 + i for i in range(30)],
            'high20': [200] * 30,
            'low20': [100] * 30,
            'high60': [150] * 30,
            'low60': [100] * 30,
            'high120': [100] * 30,
            'low120': [100] * 30,
        })

    def _mock_ths_df(self):
        return pd.DataFrame({
            '板块': ['半导体', '银行', '医药'],
            '总成交额': [200.0, 150.0, 100.0],
            '涨跌幅': [2.5, -0.4, 0.8],
            '净流入': [18.0, -4.0, 3.0],
            '上涨家数': [90, 12, 60],
            '下跌家数': [10, 28, 40],
            '领涨股': ['中芯国际', '招商银行', '恒瑞医药'],
        })

    def test_risk_endpoint_success(self):
        with patch('stocks.strategy.risk.ak.stock_a_high_low_statistics', return_value=self._mock_hl_df()), \
                patch('stocks.strategy.risk.ak.stock_board_industry_summary_ths', return_value=self._mock_ths_df()), \
                patch('stocks.strategy.risk.get_etf_share_signals', return_value={'available': False, 'message': '待积累'}):
            resp = self.client.get('/api/strategy/risk/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body['available'])
        self.assertTrue(body['meta']['available'])
        self.assertTrue(body['breadth']['available'])
        self.assertTrue(body['crowding']['available'])
        self.assertEqual(body['breadth']['latest']['zone']['code'], 'healthy')
        self.assertEqual(body['crowding']['items'][0]['name'], '半导体')
        self.assertFalse(body['etf_signals']['available'])

    def test_risk_endpoint_degrades_gracefully_when_upstreams_fail(self):
        with patch('stocks.strategy.risk.ak.stock_a_high_low_statistics', side_effect=RuntimeError('down')), \
                patch('stocks.strategy.risk.ak.stock_board_industry_summary_ths', side_effect=RuntimeError('down')), \
                patch('stocks.strategy.risk.get_etf_share_signals', return_value={'available': False, 'message': '待积累'}):
            resp = self.client.get('/api/strategy/risk/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body['available'])
        self.assertFalse(body['meta']['available'])
        self.assertEqual(body['meta']['cache_status'], 'unavailable')
