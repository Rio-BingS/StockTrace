"""策略中心 L3 跨资产 ETF 配置（全天候逆波动率 + 双动量轮动）离线单元测试。"""

from __future__ import annotations

from unittest.mock import patch

import numpy as np
import pandas as pd
from django.test import SimpleTestCase, TestCase

from .strategy.etf_allocation import (
    ETF_POOLS,
    calc_perf_metrics,
    compute_etf_allocation,
    weighted_slope_r2,
)


def _synth_etf_df(n_days=300, daily_drift=0.0005, vol=0.01, seed=1):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range('2023-01-03', periods=n_days)
    rets = daily_drift + vol * rng.standard_normal(n_days)
    closes = 1.0 * np.cumprod(1.0 + rets)
    opens = closes * (1.0 - 0.001)
    return pd.DataFrame({'open': opens, 'close': closes}, index=dates)


class EtfAllocationComputationTests(SimpleTestCase):
    """纯函数校验：斜率×R²单调性、逆波动率权重反比、全跌市切防守国债、无前视性。"""

    def test_weighted_slope_r2_distinguishes_clean_uptrend_from_noise(self):
        # 完美单调上涨 R² 接近 1 且得分为正
        clean_up = np.exp(np.linspace(0.0, 0.15, 25))
        score_up, r2_up = weighted_slope_r2(clean_up)
        self.assertGreater(score_up, 0.5)
        self.assertGreater(r2_up, 0.99)

        # 完美下跌得分为负
        clean_down = np.exp(np.linspace(0.15, 0.0, 25))
        score_dn, r2_dn = weighted_slope_r2(clean_down)
        self.assertLess(score_dn, 0.0)
        self.assertGreater(r2_dn, 0.99)

        # 剧烈锯齿噪声 R² 极低
        zigzag = np.array([1.0 + (0.05 if i % 2 else -0.05) for i in range(25)])
        _sc_z, r2_z = weighted_slope_r2(zigzag)
        self.assertLess(r2_z, 0.2)

    def test_inverse_vol_gives_highest_weight_to_lowest_vol_asset(self):
        pool = ETF_POOLS['domestic']
        series_map = {
            'sh510300': _synth_etf_df(260, 0.0003, 0.015, seed=1),
            'sz159915': _synth_etf_df(260, 0.0004, 0.025, seed=2),
            'sh510880': _synth_etf_df(260, 0.0002, 0.012, seed=3),
            'sh518880': _synth_etf_df(260, 0.0004, 0.010, seed=4),
            'sh511010': _synth_etf_df(260, 0.0001, 0.002, seed=5),  # 最低波动防守债
        }
        res = compute_etf_allocation(pool, series_map, backtest_start='2023-06-01')
        self.assertTrue(res['available'])
        weights = {r['symbol']: r['aw_weight'] for r in res['assets']}
        self.assertAlmostEqual(sum(weights.values()), 100.0, delta=0.5)
        # 最低波动的国债权重应显著高于最高波动的创业板
        self.assertGreater(weights['sh511010'], weights['sz159915'] * 3)

    def test_dual_momentum_switches_to_safe_bond_when_all_risk_falling(self):
        pool = ETF_POOLS['domestic']
        series_map = {
            'sh510300': _synth_etf_df(260, -0.003, 0.005, seed=11),
            'sz159915': _synth_etf_df(260, -0.004, 0.005, seed=12),
            'sh510880': _synth_etf_df(260, -0.002, 0.005, seed=13),
            'sh518880': _synth_etf_df(260, -0.002, 0.005, seed=14),
            'sh511010': _synth_etf_df(260, 0.0002, 0.001, seed=15),
        }
        res = compute_etf_allocation(pool, series_map, backtest_start='2023-06-01')
        self.assertTrue(res['available'])
        self.assertTrue(res['recommendation']['satellite_defensive'])
        picks = res['recommendation']['satellite_picks']
        self.assertEqual([p['code'] for p in picks], ['511010'])
        self.assertEqual(picks[0]['weight'], 100.0)

    def test_calc_perf_metrics_on_flat_and_monotonic_series(self):
        dates = pd.bdate_range('2024-01-01', periods=252)
        nav = pd.Series(np.linspace(1.0, 1.1, 252), index=dates)
        m = calc_perf_metrics(nav, annual_turnover=0.5)
        self.assertAlmostEqual(m['total_return'], 10.0, places=1)
        self.assertEqual(m['max_drawdown'], 0.0)
        self.assertEqual(m['annual_turnover'], 0.5)


class StrategyEtfApiTests(TestCase):
    """REST 接口 /api/strategy/etf-allocation/ 集成测试（全量 mock，不触网）。"""

    def _mock_tx_df(self, symbol, **_kwargs):
        seed = sum(ord(c) for c in symbol)
        vol = 0.002 if symbol == 'sh511010' else 0.014
        df = _synth_etf_df(320, daily_drift=0.0004, vol=vol, seed=seed)
        return pd.DataFrame({
            'date': [d.date() for d in df.index],
            'open': df['open'].values,
            'close': df['close'].values,
            'high': df['close'].values * 1.01,
            'low': df['close'].values * 0.99,
            'amount': [1e6] * len(df),
        })

    def test_etf_allocation_endpoint_success_and_meta(self):
        with patch('stocks.strategy.etf_allocation.ak.stock_zh_a_hist_tx', side_effect=self._mock_tx_df):
            resp = self.client.get('/api/strategy/etf-allocation/', {
                'pool': 'domestic', 'lookback': 25, 'ma_days': 120, 'rebal': 'W', 'top_k': 1,
            })
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body['available'])
        self.assertTrue(body['meta']['available'])
        self.assertEqual(len(body['assets']), 5)
        self.assertEqual(len(body['comparison']), 4)
        self.assertGreater(len(body['curves']['dates']), 10)

    def test_etf_allocation_rejects_invalid_params(self):
        self.assertEqual(self.client.get('/api/strategy/etf-allocation/', {'pool': 'bad'}).status_code, 400)
        self.assertEqual(self.client.get('/api/strategy/etf-allocation/', {'rebal': 'D'}).status_code, 400)
        self.assertEqual(self.client.get('/api/strategy/etf-allocation/', {'ma_days': '99'}).status_code, 400)
        self.assertEqual(self.client.get('/api/strategy/etf-allocation/', {'top_k': '5'}).status_code, 400)

    def test_etf_allocation_degrades_when_upstream_fails(self):
        with patch('stocks.strategy.etf_allocation.ak.stock_zh_a_hist_tx', side_effect=RuntimeError('down')):
            resp = self.client.get('/api/strategy/etf-allocation/')
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertFalse(body['available'])
        self.assertFalse(body['meta']['available'])
        self.assertEqual(body['meta']['cache_status'], 'unavailable')
