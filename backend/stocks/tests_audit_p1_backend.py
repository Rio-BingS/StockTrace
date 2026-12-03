"""P1 后端审核修复回归测试（BE-H1 / BE-H4 / BE-H5 / M-03 / M-07）。"""

import importlib
import threading
import time
from datetime import date
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from stocks.common import upstream
from stocks.datasources.baostock import BaoStockSource
from stocks.market import _sources, etf_flow, overview, periods

cache_mod = importlib.import_module('stocks.market._cache')


class PostCloseWarmupScopeTests(SimpleTestCase):
    """BE-H1：独立调度进程只执行快照落库与自检，不再做 Web 不可见的内存缓存预热。"""

    def test_warm_post_close_only_runs_snapshots_and_verify(self):
        with patch('stocks.market.overview.get_market_overview') as ov, \
                patch('stocks.market.overview.fetch_hsgt_flow') as hsgt, \
                patch('stocks.market.snapshots.save_daily_snapshots', return_value={'etf_share': 10}) as save, \
                patch('stocks.market.snapshots.verify_daily_snapshots', return_value=[]):
            overview.warm_post_close_lagging()
        save.assert_called_once()
        ov.assert_not_called()
        hsgt.assert_not_called()


class CacheKeyAndMetaConsistencyTests(SimpleTestCase):
    """BE-H4：预设区间缓存键不随自然日变化；meta.cache_status 与 available 保持一致。"""

    def setUp(self):
        cache_mod._cache.clear()
        self.addCleanup(cache_mod._cache.clear)

    def test_preset_period_cache_key_stable_across_days(self):
        w1 = periods.PeriodWindow('1m', date(2026, 8, 5), date(2026, 9, 4))
        w2 = periods.PeriodWindow('1m', date(2026, 8, 6), date(2026, 9, 5))
        self.assertEqual(periods.period_cache_key('market_ff_win', w1), 'market_ff_win_1m')
        self.assertEqual(
            periods.period_cache_key('market_ff_win', w1),
            periods.period_cache_key('market_ff_win', w2),
        )
        wc = periods.PeriodWindow('custom', date(2026, 8, 1), date(2026, 8, 31))
        self.assertEqual(periods.period_cache_key('market_ff_win', wc), 'market_ff_win_custom_2026-08-01_2026-08-31')

    def test_unavailable_meta_never_reports_stale(self):
        cache_mod._cache['k1'] = {'ts': time.time() - 9999, 'data': {'available': True}}
        meta = cache_mod._cache_meta('k1', 60, 'src', available=False)
        self.assertEqual(meta['cache_status'], 'unavailable')
        self.assertIsNone(meta['fetched_at'])

    def test_fresh_uncached_partial_result_reports_fresh(self):
        meta = cache_mod._cache_meta('k_partial', 60, 'src', available=True, fresh_uncached=True)
        self.assertEqual(meta['cache_status'], 'fresh')
        self.assertIsNotNone(meta['fetched_at'])


class FflowCooldownAndCancelTests(SimpleTestCase):
    """BE-H5：push2his 冷却跳过、缓存命中跳过 sleep、上游池超时取消传播。"""

    def setUp(self):
        cache_mod._cache.clear()
        _sources._source_state.clear()
        self.addCleanup(cache_mod._cache.clear)
        self.addCleanup(_sources._source_state.clear)

    def test_cooled_push2his_is_skipped_on_subsequent_calls(self):
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            if 'push2his' in url:
                raise RuntimeError('blocked')
            resp = MagicMock()
            resp.json.return_value = {'data': {'klines': ['2026-09-07,10,1,2,3,4,0,0,0,0,0,1.0,0.5']}}
            return resp

        with patch('stocks.market.etf_flow.requests.get', side_effect=fake_get), \
                patch('stocks.market.etf_flow.time.sleep'):
            etf_flow.fetch_flow_klines('1.000001')
            etf_flow.fetch_flow_klines('1.000001')
            before_third = len(calls)
            etf_flow.fetch_flow_klines('1.000001')
        # 第 3 次调用时 push2his 已冷却，直接走 push2delay（仅 1 次请求）
        third_urls = calls[before_third:]
        self.assertEqual(len(third_urls), 1)
        self.assertIn('push2delay', third_urls[0])

    def test_cached_etf_flow_skips_interval_sleep(self):
        sample = [{'date': '2026-09-07', 'main_net': 100.0, 'close': 4.0, 'change_pct': 0.5}]
        for code, _ in etf_flow.NATIONAL_TEAM_ETFS:
            cache_mod.cache_set(f'em_fflow_hist_{code}', sample)
        with patch('stocks.market.etf_flow._sleep_cancelable') as slp:
            res = etf_flow.get_national_team_flow(period='1m')
        self.assertTrue(res['available'])
        slp.assert_not_called()

    def test_upstream_deadline_sets_cancel_event(self):
        saw_cancelled = threading.Event()

        def slow_loader():
            ev = upstream.current_cancel_event()
            if ev is not None and ev.wait(2.0):
                saw_cancelled.set()
            return 'done'

        with self.settings(STOCKTRACE_REQUEST_DEADLINE=0.05):
            with self.assertRaises(upstream.UpstreamTimeout):
                upstream.call_with_deadline(slow_loader, 'test_cancel_label')
        self.assertTrue(saw_cancelled.wait(1.0))


class BaoStockErrorAndSuspendTests(SimpleTestCase):
    """M-07 / DET-H4：BaoStock 非零 error_code 抛错触发冷却；停牌日（tradestatus=0）被过滤。"""

    def test_error_code_raises(self):
        rs = MagicMock()
        rs.error_code = '10001001'
        rs.error_msg = 'session timeout'
        bs = MagicMock()
        bs.query_history_k_data_plus.return_value = rs
        cm = MagicMock()
        cm.__enter__.return_value = bs
        cm.__exit__.return_value = False
        with patch('stocks.datasources.baostock._bs_session', return_value=cm):
            with self.assertRaises(RuntimeError):
                BaoStockSource().fetch_daily('600000', '20260901', '20260905')

    def test_suspended_tradestatus_filtered_out(self):
        class _RS:
            error_code = '0'
            fields = ['date', 'open', 'high', 'low', 'close', 'volume', 'amount', 'tradestatus']

            def __init__(self):
                self._rows = [
                    ['2026-09-01', '10', '11', '9', '10.5', '1000', '10000', '1'],
                    ['2026-09-02', '10.5', '10.5', '10.5', '10.5', '0', '0', '0'],
                ]
                self._i = -1

            def next(self):
                self._i += 1
                return self._i < len(self._rows)

            def get_row_data(self):
                return self._rows[self._i]

        bs = MagicMock()
        bs.query_history_k_data_plus.return_value = _RS()
        cm = MagicMock()
        cm.__enter__.return_value = bs
        cm.__exit__.return_value = False
        with patch('stocks.datasources.baostock._bs_session', return_value=cm):
            df = BaoStockSource().fetch_daily('600000', '20260901', '20260905')
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]['日期'], '2026-09-01')
