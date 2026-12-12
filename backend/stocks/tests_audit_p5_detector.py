"""批次 5 审核修复回归测试：M14（过期终态）、M15（回测停牌/新股对齐）及探测器低危项。"""

from datetime import date, timedelta
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from .detector import dimensions, review, scan
from .detector.backtest import context as bt_context, engine as bt_engine
from .detector.backtest.tradedays import ListCalendar
from .models import DetectorDimConfig, DetectorSignal, MarketDailySnapshot


class DetectorExpiredStatusTests(TestCase):
    """M14：超龄未回看 active 信号转 expired 终态，且预热跳过超龄行。"""

    def test_stale_active_signal_expires_with_null_review_hit(self):
        scan_date = date(2026, 9, 4)
        old_day = scan_date - timedelta(days=review.REVIEW_MAX_AGE_DAYS + 5)
        recent_day = scan_date - timedelta(days=2)
        old_sig = DetectorSignal.objects.create(
            target_kind='stock', target_code='600000', target_name='浦发银行',
            trade_date=old_day, direction='up', cycles=2, score=60.0,
            severity='medium', status=DetectorSignal.STATUS_ACTIVE,
        )
        fresh_sig = DetectorSignal.objects.create(
            target_kind='stock', target_code='000001', target_name='平安银行',
            trade_date=recent_day, direction='up', cycles=2, score=60.0,
            severity='medium', status=DetectorSignal.STATUS_ACTIVE,
        )

        # 预热按年龄过滤：只剩超龄指数信号时不应拉取任何指数
        DetectorSignal.objects.create(
            target_kind='index', target_code='sh000001', target_name='上证指数',
            trade_date=old_day, direction='up', cycles=2, score=60.0,
            severity='medium', status=DetectorSignal.STATUS_ACTIVE,
        )
        with patch('stocks.market.indices.fetch_index_daily_series') as mfetch:
            # 把 fresh_sig 临时标成 watching，只留 old_sig 和超龄指数信号
            DetectorSignal.objects.filter(pk=fresh_sig.pk).update(status=DetectorSignal.STATUS_WATCHING)
            scan._warm_review_sources(trade_date=scan_date)
        mfetch.assert_not_called()

        DetectorSignal.objects.filter(pk=fresh_sig.pk).update(status=DetectorSignal.STATUS_ACTIVE)
        res = review.apply_prepared_reviews(scan_date, {}, [], note=None)
        old_sig.refresh_from_db()
        fresh_sig.refresh_from_db()
        self.assertEqual(old_sig.status, DetectorSignal.STATUS_EXPIRED)
        self.assertIsNone(old_sig.review_hit)
        self.assertEqual(fresh_sig.status, DetectorSignal.STATUS_ACTIVE)
        self.assertEqual(res['expired'], 2)


class BacktestAlignmentTests(SimpleTestCase):
    """M15：回测上下文停牌补 None 行 + listing_date 对齐生产 + 版本号递增。"""

    def test_build_ctx_inserts_none_on_suspension_and_sets_listing_date(self):
        cal = ListCalendar([
            '2026-08-03', '2026-08-04', '2026-08-05', '2026-08-06', '2026-08-07',
        ])
        # 2026-08-05 停牌缺失
        items = [
            {'date': '2026-08-03', 'open': 10.0, 'high': 10.2, 'low': 9.9, 'close': 10.1, 'volume': 100, 'amount': 1000},
            {'date': '2026-08-04', 'open': 10.1, 'high': 10.3, 'low': 10.0, 'close': 10.2, 'volume': 110, 'amount': 1100},
            {'date': '2026-08-06', 'open': 10.2, 'high': 10.4, 'low': 10.1, 'close': 10.3, 'volume': 120, 'amount': 1200},
            {'date': '2026-08-07', 'open': 10.3, 'high': 10.5, 'low': 10.2, 'close': 10.4, 'volume': 130, 'amount': 1300},
        ]
        share_hist = [(date(2026, 7, 1), 1e8)]
        ctx = bt_context.build_ctx(
            'stock', '600000', '测试', items, 3,
            share_hist=share_hist, calendar=cal,
        )
        self.assertEqual(ctx['dates'], cal.isos)
        self.assertIsNone(ctx['close'][2])  # 2026-08-05 停牌日插入 None
        self.assertEqual(ctx['listing_date'], date(2026, 7, 1))
        self.assertEqual(bt_engine.ROWS_FORMAT_VERSION, 3)


class DetectorReviewAndDimensionsLowRiskTests(TestCase):
    """低危：基线跳过缺 σ 起点、调参出窗回退默认值、两融日历未知不冒充、all_dates 截断标记。"""

    def test_baseline_skips_starts_without_local_sigma(self):
        # 只有 28 根：前 20 根局部 σ 缺失，有效起点仅 2 个（< MIN_BASELINE_WINDOWS），应返回 None
        bars = []
        d = date(2026, 1, 1)
        for i in range(28):
            bars.append((d + timedelta(days=i), 10.0, 10.0 + (i % 2) * 0.1))
        with patch('stocks.detector.review._next_trading_days', return_value=None):
            self.assertIsNone(review._baseline(bars, 'up', thr=None, base_is_open=True))

    def test_tune_dims_reverts_drifted_weight_to_default_when_out_of_window(self):
        configs = {c['key']: c for c in scan.load_configs()}
        key = 'turnover_pct'
        DetectorDimConfig.objects.filter(key=key).update(weight=0.75)

        with override_settings(DETECTOR_AUTO_TUNE=True):
            adj, _stats = review.tune_dims(date(2026, 9, 4), configs)

        reverted = [a for a in adj if a['dim'] == key]
        self.assertEqual(len(reverted), 1)
        self.assertEqual(reverted[0]['changes']['weight'], [0.75, 1.0])
        self.assertAlmostEqual(DetectorDimConfig.objects.get(key=key).weight, 1.0)

    def test_load_margin_series_returns_empty_when_calendar_unknown(self):
        MarketDailySnapshot.objects.create(
            kind=MarketDailySnapshot.KIND_MARGIN,
            trade_date=date(2026, 8, 25),
            payload=[{'rz': 15000.0, 'total': 15200.0}],
        )
        with patch('stocks.trading_calendar.is_trading_day', return_value=None):
            items, as_of = dimensions.load_margin_series(date(2026, 9, 4))
        self.assertEqual(items, [])
        self.assertIsNone(as_of)

    def test_signals_all_dates_reports_total_available_and_truncated(self):
        today = date(2026, 9, 4)
        DetectorSignal.objects.create(
            target_kind='stock', target_code='600000', target_name='甲',
            trade_date=today, direction='up', cycles=2, score=70.0,
            severity='medium', status=DetectorSignal.STATUS_ACTIVE,
        )
        with patch('stocks.detector.views.timezone.localdate', return_value=today):
            resp = self.client.get('/api/detector/signals/?all_dates=1')
        self.assertEqual(resp.status_code, 200)
        summary = resp.json()['summary']
        self.assertEqual(summary['total_available'], 1)
        self.assertFalse(summary['truncated'])
