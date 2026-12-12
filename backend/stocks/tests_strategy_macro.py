"""策略中心 L1 宏观水位（ERP 股债性价比）离线单元测试。"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import patch

import pandas as pd
from django.test import SimpleTestCase, TestCase

from .strategy.macro import (
    ERP_INDICES,
    classify_erp_zone,
    compute_erp_series,
)


def _monthly_pe_rows(n_months, start_year=2020, base_pe=12.0, step_pe=0.1, base_close=4000.0):
    rows = []
    y, m = start_year, 1
    for i in range(n_months):
        d = date(y, m, 28)
        rows.append({
            'date': d.isoformat(),
            'pe': round(base_pe + (i % 12) * step_pe, 4),
            'close': round(base_close * (1.0 + 0.01 * i), 2),
        })
        m += 1
        if m > 12:
            m = 1
            y += 1
    return rows


def _daily_bond_rows(start_date, n_days, y10=2.5):
    return [
        {'date': (start_date + timedelta(days=i)).isoformat(), 'y10': y10}
        for i in range(n_days)
    ]


class ErpComputationTests(SimpleTestCase):
    """纯函数测试：公式口径、严格无前视分位、前瞻赔率统计与边界处理。"""

    def test_classify_erp_zone_boundaries(self):
        self.assertEqual(classify_erp_zone(None)['code'], 'unknown')
        self.assertEqual(classify_erp_zone(0.0)['code'], 'expensive')
        self.assertEqual(classify_erp_zone(19.9)['code'], 'expensive')
        self.assertEqual(classify_erp_zone(20.0)['code'], 'neutral_high')
        self.assertEqual(classify_erp_zone(50.0)['code'], 'cheap')
        self.assertEqual(classify_erp_zone(80.0)['code'], 'very_cheap')
        self.assertEqual(classify_erp_zone(100.0)['code'], 'very_cheap')

    def test_erp_formula_and_zero_lookahead(self):
        pe_rows = _monthly_pe_rows(40, start_year=2020, base_pe=10.0, step_pe=0.5)
        bond_rows = _daily_bond_rows(date(2020, 1, 1), 1600, y10=2.0)

        base = compute_erp_series(pe_rows, bond_rows, window_months=30, min_months=12)
        self.assertEqual(len(base['series']), 40)
        # 首月 PE=10.0, y10=2.0 -> ERP = 100/10 - 2 = 8.0
        self.assertEqual(base['series'][0]['erp'], 8.0)
        # 前 min_months - 1 个月样本不足，分位必须为 None
        self.assertIsNone(base['series'][10]['erp_pct_5y'])
        self.assertIsNotNone(base['series'][11]['erp_pct_5y'])

        # 在末尾追加极端未来数据：不能改变任何历史月份的分位（严格无前视）
        extended_pe = list(pe_rows) + [
            {'date': '2023-05-28', 'pe': 5.0, 'close': 2000.0},
            {'date': '2023-06-28', 'pe': 50.0, 'close': 8000.0},
        ]
        ext = compute_erp_series(extended_pe, bond_rows, window_months=30, min_months=12)
        for i in range(len(pe_rows)):
            self.assertEqual(base['series'][i]['erp_pct_5y'], ext['series'][i]['erp_pct_5y'])
            self.assertEqual(base['series'][i]['erp_pct_all'], ext['series'][i]['erp_pct_all'])

    def test_backward_asof_bond_alignment_no_future_yield(self):
        pe_rows = [{'date': '2024-01-31', 'pe': 10.0, 'close': 3500.0}]
        bond_rows = [
            {'date': '2024-01-30', 'y10': 2.4},
            {'date': '2024-02-01', 'y10': 9.9},  # 未来一天，绝不能被匹配
        ]
        res = compute_erp_series(pe_rows, bond_rows, min_months=1)
        self.assertEqual(res['latest']['y10'], 2.4)
        self.assertEqual(res['latest']['erp'], 7.6)

    def test_payoff_stats_only_count_realized_forward_windows(self):
        pe_rows = _monthly_pe_rows(36, start_year=2020, base_pe=12.0, step_pe=0.2)
        bond_rows = _daily_bond_rows(date(2020, 1, 1), 1500, y10=2.5)
        res = compute_erp_series(pe_rows, bond_rows, window_months=24, min_months=12)
        total_months = sum(r['months'] for r in res['payoff_stats'])
        total_12m = sum(r['samples_12m'] for r in res['payoff_stats'])
        # 36 个月里前 11 个月无分位，有效 25 个月；末尾 12 个月未走完 12M 窗口
        self.assertEqual(total_months, 25)
        self.assertEqual(total_12m, 13)


class StrategyMacroApiTests(TestCase):
    """REST 接口 /api/strategy/macro/ 集成测试（全量 mock，不触网）。"""

    def _mock_bond_df(self):
        dates = pd.date_range('2020-01-01', '2025-12-31', freq='ME')
        return pd.DataFrame({
            '日期': [d.date() for d in dates],
            '中国国债收益率2年': [1.8] * len(dates),
            '中国国债收益率10年': [2.2] * len(dates),
            '中国国债收益率30年': [2.6] * len(dates),
            '美国国债收益率10年': [4.1] * len(dates),
        })

    def _mock_pe_df(self):
        dates = pd.date_range('2020-01-31', '2025-12-31', freq='ME')
        return pd.DataFrame({
            '日期': [d.date() for d in dates],
            '指数': [3500.0 + i * 10.0 for i in range(len(dates))],
            '滚动市盈率': [12.0 + (i % 6) * 0.4 for i in range(len(dates))],
        })

    def _mock_market_pe_df(self):
        return pd.DataFrame({
            'date': ['2025-12-31'],
            'middlePETTM': [31.5],
            'averagePETTM': [48.2],
            'quantileInAllHistoryMiddlePeTtm': [0.42],
            'quantileInRecent10YearsMiddlePeTtm': [0.55],
        })

    def test_macro_endpoint_success_and_meta(self):
        with patch('stocks.strategy.macro.ak.bond_zh_us_rate', return_value=self._mock_bond_df()), \
                patch('stocks.strategy.macro.ak.stock_index_pe_lg', return_value=self._mock_pe_df()), \
                patch('stocks.strategy.macro.ak.stock_a_ttm_lyr', return_value=self._mock_market_pe_df()):
            resp = self.client.get('/api/strategy/macro/', {'index': '中证500'})
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body['available'])
        self.assertTrue(body['meta']['available'])
        self.assertEqual(body['selected_index'], '中证500')
        self.assertEqual(len(body['indices']), len(ERP_INDICES))
        self.assertEqual(body['bond']['cn_10y'], 2.2)
        self.assertEqual(body['bond']['spread_10_2'], 0.4)
        self.assertEqual(body['market_pe']['middle_pe_ttm'], 31.5)
        self.assertEqual(body['market_pe']['quantile_10y'], 55.0)
        self.assertEqual(len(body['selected']['payoff_stats']), 4)

    def test_macro_endpoint_rejects_invalid_index(self):
        resp = self.client.get('/api/strategy/macro/', {'index': '不存在指数'})
        self.assertEqual(resp.status_code, 400)

    def test_macro_endpoint_degrades_gracefully_when_bond_upstream_fails(self):
        with patch('stocks.strategy.macro.ak.bond_zh_us_rate', side_effect=RuntimeError('down')), \
                patch('stocks.strategy.macro.ak.stock_a_ttm_lyr', return_value=self._mock_market_pe_df()):
            resp = self.client.get('/api/strategy/macro/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body['available'])
        self.assertFalse(body['meta']['available'])
        self.assertEqual(body['meta']['cache_status'], 'unavailable')
        self.assertIn('国债收益率', body['message'])
        self.assertEqual(body['indices'], [])
