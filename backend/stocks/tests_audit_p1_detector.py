"""P1 探测器算法、回测口径与扫描事务回归测试（DET-H1 ~ DET-H7）。"""

import random
from contextlib import contextmanager
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from django.db import transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from stocks.detector import constants, dimensions, review, scan
from stocks.detector.backtest import metrics as bt_metrics, synthetic as bt_syn
from stocks.models import DetectorSignal


class DetectorBaselineAndTuningTests(TestCase):
    """DET-H1 / DET-H2 / DET-H3 / DET-H6（sh000300 自减超额）。"""

    def test_baseline_local_sigma_avoids_calm_day_lookahead(self):
        # 前 50 日高波（±3% 交替），最后 20 日低波平静（±0.1% 交替）
        d0 = date(2026, 1, 1)
        bars = []
        price = 100.0
        for i in range(70):
            pct = (3.0 if i % 2 == 0 else -3.0) if i < 50 else (0.1 if i % 2 == 0 else -0.1)
            price *= 1 + pct / 100.0
            bars.append((d0 + timedelta(days=i), price, price))
        calm_thr = review._threshold(review._sigma([b[2] for b in bars]))
        biased = review._baseline(bars, 'up', thr=calm_thr, base_is_open=True)
        local = review._baseline(bars, 'up', thr=None, base_is_open=True)
        self.assertIsNotNone(biased)
        self.assertIsNotNone(local)
        # 局部无前视阈值基线应显著低于平静日低波阈值算出的前视基线
        self.assertLess(local, biased)

    def test_weight_floor_cannot_deadlock_two_group_vote(self):
        self.assertGreaterEqual(constants.WEIGHT_BOUNDS[0] * 2, constants.VOTE_MIN_WEIGHT)

    def test_overlapping_consecutive_days_are_thinned_by_lookback(self):
        today = timezone.localdate()
        dims = {'ma_relation': {'available': True, 'direction': 'up', 'counted': True}}
        for i in range(10):
            DetectorSignal.objects.create(
                target_kind='stock', target_code=f'600{i:03d}', target_name='x',
                trade_date=today - timedelta(days=10 + i),
                direction='up', cycles=2, status=DetectorSignal.STATUS_CONFIRMED,
                review_hit=True, review_version=2, review_baseline=0.2, dimensions=dims,
            )
        with patch('stocks.trading_calendar.is_trading_day', return_value=True):
            samples = review._dim_samples(today)
        # 连续 10 天按 5 日非重叠步长抽稀后最多保留 2 个独立窗口（day 0 和 day 5）
        self.assertEqual(len(samples['ma_relation']), 2)

    def test_hs300_benchmark_signal_does_not_record_self_excess(self):
        d0 = date(2026, 3, 1)
        before = [(d0 + timedelta(days=i), 4000.0, 4000.0) for i in range(30)]
        after = [(d0 + timedelta(days=30 + i), 4000.0, 4000.0 * (1.02 ** (i + 1))) for i in range(5)]
        sig = SimpleNamespace(trade_date=before[-1][0], direction='up', target_code=constants.BENCHMARK_CODE)
        bench = {after[0][0]: (4000.0, 4000.0), after[-1][0]: (4400.0, 4400.0)}
        with patch('stocks.trading_calendar.is_trading_day', return_value=True):
            out = review._evaluate_bars(sig, before, after, base_is_open=True, bench=bench)
        self.assertIsNotNone(out)
        self.assertIsNone(out['bench_return'])
        self.assertIsNone(out['excess_return'])


class DetectorAlignmentAndDividendTests(SimpleTestCase):
    """DET-H4（停牌日历轴对齐）与 DET-H5（高比例现金分红不误判送转）。"""

    def test_align_price_items_inserts_none_bars_for_suspended_trading_days(self):
        items = [
            {'date': '2026-09-01', 'open': 10.0, 'high': 10.2, 'low': 9.9, 'close': 10.1, 'volume': 100.0, 'amount': 1000.0},
            # 跳过 2026-09-02（周三）与 2026-09-03（周四）
            {'date': '2026-09-04', 'open': 10.1, 'high': 10.3, 'low': 10.0, 'close': 10.2, 'volume': 120.0, 'amount': 1200.0},
        ]
        with patch('stocks.trading_calendar.is_trading_day', return_value=True):
            aligned = dimensions._align_price_items(items)
        self.assertEqual([it['date'] for it in aligned], ['2026-09-01', '2026-09-02', '2026-09-03', '2026-09-04'])
        self.assertIsNone(aligned[1]['close'])
        self.assertIsNone(aligned[2]['volume'])

    def test_high_cash_dividend_does_not_false_positive_as_split(self):
        rng = random.Random(11)
        n = 70
        dates = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(n)]
        closes, vols, amounts, shares = [], [], [], []
        for i in range(n):
            raw_p = 10.0 * (1 + rng.gauss(0, 0.005))
            v = 1e6 * (1 + rng.gauss(0, 0.03))
            # 20% 现金分红：除息前 qfq_close 下调 20%，但成交量与流通股本完全不变
            if i < 55:
                amounts.append(raw_p * v)
                closes.append(raw_p * 0.8)
            else:
                amounts.append(raw_p * 0.8 * v)
                closes.append(raw_p * 0.8)
            vols.append(v)
            shares.append(1e8)
        ctx = {
            'kind': 'stock', 'dates': dates, 'close': closes, 'volume': vols,
            'amount': amounts, 'float_shares': shares,
        }
        self.assertIsNone(dimensions._share_basis_break(ctx, 60, 1.2))
        adj, basis = dimensions.adjusted_volume_series({**ctx, 'float_shares': None})
        self.assertEqual(basis, 'volume')
        self.assertEqual(adj, vols)


class DetectorBacktestAndScanTxTests(TestCase):
    """DET-H6（回测口径）与 DET-H7（只读复盘移出 SQLite 写事务）。"""

    def test_backtest_segment_heads_keeps_cycles_ge_3_and_stratifies_group_pools(self):
        rows = []
        # 构造 2024（牛市命中率高）与 2025（熊市命中率低）两年平静日，并在 cycles=3 首次出信号
        for y_idx, (yr, hit_val) in enumerate([(2024, 1), (2025, 0)]):
            for i in range(25):
                ci = y_idx * 30 + i
                rows.append({
                    'code': '600000', 'kind': 'stock', 'date': f'{yr}-03-{i + 1:02d}', 'ci': ci,
                    'year': yr, 'regime': 'bull' if yr == 2024 else 'bear',
                    'calm': 1, 'calm_reason': '',
                    'sig_dir': 'up' if i == 10 else '',
                    'cycles': 3 if i == 10 else 0,
                    'severity': 'medium' if i == 10 else '',
                    'hit_up': hit_val, 'hit_down': 1 - hit_val,
                    'r5': 1.0, 'r10': 1.0, 'r20': 1.0,
                    'b5': 0.5, 'b10': 0.5, 'b20': 0.5,
                })
        summary = bt_metrics.summarize(rows, dims=[], n_resample=0)
        # 两个 cycles=3 起步的段首都不应被漏掉
        self.assertEqual(summary['signals']['all']['segment_heads']['n'], 2)
        # 分层随机基线：2024 组基线应等于 1.0（该年全命中），2025 组基线应等于 0.0
        self.assertAlmostEqual(summary['signals']['all']['by_year']['2024']['rand_baseline'], 1.0)
        self.assertAlmostEqual(summary['signals']['all']['by_year']['2025']['rand_baseline'], 0.0)
        self.assertGreater(bt_syn.PATTERNS['distribute_down']['volume_growth'], 0)

    def test_scan_prepares_reviews_outside_atomic_transaction(self):
        events = []
        orig_prepare = review.prepare_pending_reviews
        orig_apply = review.apply_prepared_reviews
        orig_atomic = transaction.atomic

        def spy_prepare(*args, **kwargs):
            events.append('prepare')
            return orig_prepare(*args, **kwargs)

        def spy_apply(*args, **kwargs):
            events.append('apply')
            return orig_apply(*args, **kwargs)

        @contextmanager
        def spy_atomic(*args, **kwargs):
            events.append('atomic_enter')
            with orig_atomic(*args, **kwargs):
                yield

        with patch('stocks.trading_calendar.is_trading_day', return_value=True), \
                patch('stocks.detector.scan._collect_targets', return_value=[]), \
                patch('stocks.detector.scan._warm_review_sources'), \
                patch('stocks.detector.scan._cleanup'), \
                patch('stocks.detector.scan.save_margin_snapshot', return_value=0), \
                patch('stocks.detector.scan.transaction.atomic', side_effect=spy_atomic), \
                patch('stocks.detector.review.prepare_pending_reviews', side_effect=spy_prepare), \
                patch('stocks.detector.review.apply_prepared_reviews', side_effect=spy_apply):
            scan.run_scan(trade_date=timezone.localdate() - timedelta(days=1))
        self.assertEqual(events[:3], ['prepare', 'atomic_enter', 'apply'])
