"""批次 2 审核修复回归测试：H2、M1–M4、M13 及行情中心低危项。"""

import sys
import threading
import time
from datetime import date, datetime
from unittest.mock import patch

import pandas as pd
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from .market import etf, etf_flow, flows, holders, indices, sectors, sentiment, snapshots
from .market.periods import PeriodWindow
from .models import MarketDailySnapshot

cache_mod = sys.modules['stocks.market._cache']


class EtfStaleCacheTests(SimpleTestCase):
    """H2 + 负缓存哨兵 + 自定义缓存限额。"""

    def setUp(self):
        cache_mod._cache.clear()
        from .market import _sources
        _sources._source_state.clear()

    def test_etf_spot_failure_preserves_old_ts_and_reports_stale(self):
        old_df = pd.DataFrame([{'代码': '510300', '名称': '沪深300ETF', '最新价': 4.0}])
        cache_mod.cache_set('etf_spot_df', old_df)
        old_ts = time.time() - 3600
        cache_mod._cache['etf_spot_df']['ts'] = old_ts

        with patch('stocks.market.etf.ak.fund_etf_spot_em', side_effect=RuntimeError('down')):
            res = etf._fetch_etf_spot_df(ttl=180)

        self.assertIsNotNone(res)
        self.assertEqual(len(res), 1)
        # 绝不能用当前时间覆盖旧 ts
        self.assertEqual(cache_mod._cache['etf_spot_df']['ts'], old_ts)
        meta = cache_mod._cache_meta('etf_spot_df', 180, 'em_etf_spot', True)
        self.assertEqual(meta['cache_status'], 'stale')

    def test_etf_hist_failure_preserves_old_ts(self):
        start, end = date(2026, 8, 1), date(2026, 9, 1)
        key = etf._history_cache_key('510300', 'custom', start, end)
        old_payload = {
            'available': True,
            'items': [{'date': '2026-08-28', 'close': 4.0}],
            'source': 'em_etf_hist',
        }
        cache_mod.cache_set(key, old_payload)
        old_ts = time.time() - 3600
        cache_mod._cache[key]['ts'] = old_ts

        with patch('stocks.market.etf.ak.fund_etf_hist_em', side_effect=RuntimeError('down')), \
                patch('stocks.market.etf.ak.fund_etf_hist_sina', side_effect=RuntimeError('down')):
            items = etf._etf_history('510300', 'custom', start, end, ttl=180)

        self.assertEqual(len(items), 1)
        self.assertEqual(cache_mod._cache[key]['ts'], old_ts)
        meta = cache_mod._cache_meta(key, 180, 'em_etf_hist', True)
        self.assertEqual(meta['cache_status'], 'stale')

    def test_none_negative_cache_hits_without_reloading(self):
        calls = 0

        def loader():
            nonlocal calls
            calls += 1
            return None

        self.assertIsNone(cache_mod._cache_get_or_load('neg_none_key', 60, loader))
        self.assertIsNone(cache_mod._cache_get_or_load('neg_none_key', 60, loader))
        self.assertEqual(calls, 1)

    def test_custom_cache_quota_does_not_evict_hot_keys(self):
        cache_mod.cache_set('etf_spot_df', {'hot': True})
        for i in range(40):
            cache_mod.cache_set(f'market_ff_win_custom_2025-01-{i + 1:02d}_2025-02-01', {'i': i})
        self.assertIn('etf_spot_df', cache_mod._cache)
        custom_count = sum(1 for k in cache_mod._cache if cache_mod._is_custom_key(k))
        self.assertLessEqual(custom_count, cache_mod._CUSTOM_CACHE_MAX_ENTRIES)


class DynamicMetaStaleTests(SimpleTestCase):
    """M1：缓存不冻结 meta / is_live；stale 返回如实更新。"""

    def setUp(self):
        cache_mod._cache.clear()
        from .market import _sources
        _sources._source_state.clear()

    def test_zt_sentiment_stale_next_day_clears_is_live_and_marks_stale(self):
        zt_df = pd.DataFrame([{'代码': '000001', '名称': '甲', '连板数': 2, '所属行业': '电子', '最新价': 10.0, '涨跌幅': 10.0}])
        day1 = date(2026, 9, 3)
        day2 = date(2026, 9, 4)

        with patch('stocks.market.sentiment.timezone.localdate', return_value=day1), \
                patch('stocks.market.sentiment._recent_day_candidates', return_value=[day1]), \
                patch('stocks.market.sentiment.ak.stock_zt_pool_em', return_value=zt_df), \
                patch('stocks.market.sentiment.ak.stock_zt_pool_dtgc_em', return_value=pd.DataFrame()), \
                patch('stocks.market.sentiment.ak.stock_zt_pool_zbgc_em', return_value=pd.DataFrame()):
            r1 = sentiment.fetch_zt_sentiment(ttl=600)
        self.assertTrue(r1['is_live'])
        self.assertEqual(r1['meta']['cache_status'], 'fresh')

        # 模拟缓存过期且次日上游不可用
        cache_mod._cache['zt_sentiment']['ts'] = time.time() - 3600
        with patch('stocks.market.sentiment.timezone.localdate', return_value=day2), \
                patch('stocks.market.sentiment._recent_day_candidates', return_value=[day2]), \
                patch('stocks.market.sentiment.ak.stock_zt_pool_em', side_effect=RuntimeError('down')):
            r2 = sentiment.fetch_zt_sentiment(ttl=600)

        self.assertTrue(r2['available'])
        self.assertFalse(r2['is_live'])
        self.assertEqual(r2['meta']['cache_status'], 'stale')

    def test_holders_failure_sets_negative_cache(self):
        with patch('stocks.market.holders.requests.get', side_effect=holders.requests.RequestException('boom')) as m:
            r1 = holders.fetch_holder_structure('510300')
            r2 = holders.fetch_holder_structure('510300')
        self.assertFalse(r1['available'])
        self.assertFalse(r2['available'])
        self.assertEqual(m.call_count, 1)


class NationalEtfDateAlignmentTests(SimpleTestCase):
    """M2：1d/3d/5d 按统一目标交易日对齐，不混加不同日期。"""

    def setUp(self):
        cache_mod._cache.clear()

    def test_1d_excludes_lagging_etf_from_grand_total(self):
        today_rows = [{'date': '2026-09-04', 'main_net': 100.0, 'close': 4.0}]
        lagging_rows = [{'date': '2026-09-03', 'main_net': 999.0, 'close': 3.9}]
        first_code = etf_flow.NATIONAL_TEAM_ETFS[0][0]

        def fake_hist(code):
            return today_rows if code == first_code else lagging_rows

        with patch.object(etf_flow, 'flow_history', side_effect=fake_hist), \
                patch.object(etf_flow.time, 'sleep'):
            res = etf_flow.get_national_team_flow(period='1d')

        self.assertEqual(res['summary']['available_count'], 1)
        self.assertEqual(res['summary']['total_main_net'], 100.0)
        self.assertEqual(res['end'], '2026-09-04')
        self.assertIn('缺少目标交易日', res['note'])


class MarketFlowAndTrendPeriodTests(SimpleTestCase):
    """M3 & M4：ytd 精确起点、周末 1d 交易日对齐、缺天披露与未来日期拒绝。"""

    def setUp(self):
        cache_mod._cache.clear()

    def test_trend_ytd_uses_jan_first_start_date(self):
        fixed_today = date(2026, 12, 12)
        with patch('stocks.market.periods.timezone.localdate', return_value=fixed_today), \
                patch('stocks.views.market.get_market_trend', return_value={'series': []}) as mock_trend:
            resp = self.client.get('/api/market/trend/?period=ytd')
        self.assertEqual(resp.status_code, 200)
        mock_trend.assert_called_once_with(start='2026-01-01', end='2026-12-12')

    def test_market_flow_rejects_future_end_date(self):
        resp = self.client.get('/api/market/market-flow/?start=2026-09-01&end=2099-01-01')
        self.assertEqual(resp.status_code, 400)
        resp2 = self.client.get('/api/market/northbound/?start=2026-09-01&end=2099-01-01')
        self.assertEqual(resp2.status_code, 400)

    @override_settings(STOCKTRACE_MARKET_CALENDAR_ENABLED=True)
    def test_market_flow_1d_on_weekend_aligns_and_reports_missing_days(self):
        # 2026-09-05 为周六，recent_trading_days(1) 对齐到周五 2026-09-04
        w = PeriodWindow('1d', date(2026, 9, 5), date(2026, 9, 5))
        merged = {
            '2026-09-04': {'date': '2026-09-04', 'main_net': 123.0},
        }
        with patch('stocks.trading_calendar.recent_trading_days', return_value=[date(2026, 9, 4)]), \
                patch('stocks.market.snapshots.fetch_market_ff_merged_rows', return_value=(merged, [])), \
                patch('stocks.market.snapshots.market_ff_snapshot_rows', return_value=[]):
            res = flows.get_market_fund_flow_window(w)
        self.assertTrue(res['available'])
        self.assertEqual(res['summary']['total_main_net'], 123.0)

        # 中间缺 2026-09-02 交易日时披露 missing_days
        w2 = PeriodWindow('custom', date(2026, 9, 1), date(2026, 9, 3))
        merged2 = {
            '2026-09-01': {'date': '2026-09-01', 'main_net': 10.0},
            '2026-09-03': {'date': '2026-09-03', 'main_net': 20.0},
        }
        with patch('stocks.trading_calendar.is_trading_day', return_value=True), \
                patch('stocks.market.snapshots.fetch_market_ff_merged_rows', return_value=(merged2, [])), \
                patch('stocks.market.snapshots.market_ff_snapshot_rows', return_value=[]):
            res2 = flows.get_market_fund_flow_window(w2)
        self.assertEqual(res2['missing_days'], 1)
        self.assertIn('缺失 1 个交易日', res2['note'])


class SectorsAndIndicesLowRiskTests(TestCase):
    """M13（板块单飞/取消）+ 快照 updated_at + 指数缺席/估值对齐。"""

    def setUp(self):
        cache_mod._cache.clear()
        from .market import _sources
        _sources._source_state.clear()

    def test_sectors_single_flight_dedupes_concurrent_loads(self):
        calls = 0
        barrier = threading.Barrier(2)

        def fake_fetch(_board, _src):
            nonlocal calls
            calls += 1
            time.sleep(0.05)
            return pd.DataFrame([{
                '行业': '电子', '净额': '1亿', '流入资金': '2亿', '流出资金': '1亿',
                '行业-涨跌幅': '1.0', '公司家数': 10, '领涨股': '甲', '领涨股-涨跌幅': '5.0',
            }])

        out = []

        def worker():
            barrier.wait()
            out.append(sectors.fetch_industry_fund_flow('day'))

        with patch.object(sectors, '_ths_fund_flow_df', side_effect=fake_fetch):
            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join()
            t2.join()

        self.assertEqual(calls, 1)
        self.assertEqual(len(out), 2)

    def test_snapshot_meta_uses_updated_at(self):
        snap = MarketDailySnapshot.objects.create(
            kind=MarketDailySnapshot.KIND_INDUSTRY_FF,
            trade_date=date(2026, 9, 4),
            payload=[{'name': '电子', 'net': 1.0}],
        )
        t1 = timezone.make_aware(datetime(2026, 9, 4, 15, 35, 0))
        t2 = timezone.make_aware(datetime(2026, 9, 4, 21, 5, 0))
        MarketDailySnapshot.objects.filter(pk=snap.pk).update(created_at=t1, updated_at=t2)
        snap.refresh_from_db()
        meta = snapshots.snapshot_meta('test', True, latest=snap)
        self.assertEqual(meta['fetched_at'], t2.isoformat(timespec='seconds'))

    def test_index_trend_reports_missing_and_valuation_aligns_pe_date(self):
        ok_df = pd.DataFrame({'date': ['2026-09-03', '2026-09-04'], 'close': [3000.0, 3030.0], 'volume': [1, 2]})

        def fake_idx(symbol):
            return ok_df if symbol == 'sh000001' else pd.DataFrame()

        with patch('stocks.market.indices.ak.stock_zh_index_daily', side_effect=fake_idx):
            res = indices.fetch_index_trend(days=10)
        self.assertTrue(res['available'])
        self.assertEqual(len(res['missing']), len(indices.TREND_INDICES) - 1)
        self.assertIn('部分指数日线暂不可用', res['message'])

        pe_df = pd.DataFrame({
            '日期': ['2026-08-01', '2026-09-01', '2026-10-01'],
            '滚动市盈率': [12.0, 14.0, None],
        })
        with patch('stocks.market.indices.ak.stock_index_pe_lg', return_value=pe_df):
            val = indices.fetch_index_valuations(force=True)
        self.assertEqual(val['items'][0]['pe'], 14.0)
        self.assertEqual(val['items'][0]['date'], '2026-09-01')
        self.assertEqual(val['meta']['source_data_date'], '2026-09-01')
