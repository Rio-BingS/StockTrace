"""批次 3 审核修复回归测试：M5–M8、M11、M12 及抓取/入库/提醒低危项。"""

import json
import threading
import time
from datetime import date, datetime, time as dt_time
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import alerts, ingest, scheduler, search
from .datasources import float_shares, sina
from .models import DailyQuote, MinuteBar, PriceAlert, Stock


class StockPatchAndAlertValidationTests(TestCase):
    """M8（禁止 PATCH 改 code）与提醒阈值先量化后校验。"""

    def setUp(self):
        self.stock = Stock.objects.create(code='600000', name='浦发银行')

    def test_patch_cannot_change_stock_code(self):
        resp = self.client.patch(
            f'/api/stocks/{self.stock.id}/',
            json.dumps({'code': '000001'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)
        self.stock.refresh_from_db()
        self.assertEqual(self.stock.code, '600000')

        # 同代码或改名称应放行
        resp_ok = self.client.patch(
            f'/api/stocks/{self.stock.id}/',
            json.dumps({'code': '600000', 'name': '浦发银行A'}),
            content_type='application/json',
        )
        self.assertEqual(resp_ok.status_code, 200)

    def test_alert_threshold_quantized_to_zero_rejected(self):
        for rule_type in (PriceAlert.DAILY_PCT_ABOVE, PriceAlert.PRICE_ABOVE):
            resp = self.client.post(
                '/api/alerts/',
                json.dumps({
                    'stock_id': self.stock.id,
                    'rule_type': rule_type,
                    'threshold': '0.00001',
                }),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400, rule_type)


class AlertFreshnessAndExRightsTests(TestCase):
    """M6（盘中忽略 is_final=False 日线）与 M7（昨收新鲜度 + 除权防护）。"""

    def setUp(self):
        self.stock = Stock.objects.create(code='600000', name='浦发银行')
        self.today = date(2026, 9, 4)
        self.yesterday = date(2026, 9, 3)

    def test_intraday_ignores_unfinal_daily_change_pct(self):
        DailyQuote.objects.create(
            stock=self.stock, trade_date=self.yesterday,
            open_price=Decimal('10'), close_price=Decimal('10'),
            high_price=Decimal('10'), low_price=Decimal('10'),
            open_close_diff=Decimal('0'), open_close_pct=Decimal('0'),
            high_low_diff=Decimal('0'), high_low_pct=Decimal('0'),
            is_final=True,
        )
        # 盘中写入的非定稿日线冻结在 +0.5%
        DailyQuote.objects.create(
            stock=self.stock, trade_date=self.today,
            open_price=Decimal('10'), close_price=Decimal('10.05'),
            high_price=Decimal('10.1'), low_price=Decimal('10'),
            open_close_diff=Decimal('0.05'), open_close_pct=Decimal('0.5'),
            high_low_diff=Decimal('0.1'), high_low_pct=Decimal('1.0'),
            change_pct=Decimal('0.5000'), is_final=False,
        )
        # 分钟线已涨至 10.60（+6%）
        MinuteBar.objects.create(
            stock=self.stock,
            datetime=timezone.make_aware(datetime.combine(self.today, dt_time(14, 0))),
            open=Decimal('10.5'), close=Decimal('10.60'),
            high=Decimal('10.6'), low=Decimal('10.5'), volume=100,
        )
        with patch('stocks.trading_calendar.is_trading_day', return_value=True):
            pct = alerts._current_pct(self.stock, self.today)
        self.assertIsNotNone(pct)
        self.assertAlmostEqual(pct, 6.0, places=2)

    def test_prev_close_rejects_stale_gap_and_ex_rights_jump(self):
        # 只有两天前的日 K，缺少昨天
        DailyQuote.objects.create(
            stock=self.stock, trade_date=date(2026, 9, 2),
            open_price=Decimal('10'), close_price=Decimal('10'),
            high_price=Decimal('10'), low_price=Decimal('10'),
            open_close_diff=Decimal('0'), open_close_pct=Decimal('0'),
            high_low_diff=Decimal('0'), high_low_pct=Decimal('0'),
            is_final=True,
        )
        with patch('stocks.trading_calendar.is_trading_day', return_value=True):
            self.assertIsNone(alerts._prev_close(self.stock, self.today))

        # 昨收 20，今日 10 送 10 除权跌至 10（-50%），应跳过防误报
        DailyQuote.objects.create(
            stock=self.stock, trade_date=self.yesterday,
            open_price=Decimal('20'), close_price=Decimal('20'),
            high_price=Decimal('20'), low_price=Decimal('20'),
            open_close_diff=Decimal('0'), open_close_pct=Decimal('0'),
            high_low_diff=Decimal('0'), high_low_pct=Decimal('0'),
            is_final=True,
        )
        MinuteBar.objects.create(
            stock=self.stock,
            datetime=timezone.make_aware(datetime.combine(self.today, dt_time(10, 0))),
            open=Decimal('10'), close=Decimal('10'),
            high=Decimal('10'), low=Decimal('10'), volume=100,
        )
        with patch('stocks.trading_calendar.is_trading_day', return_value=True):
            self.assertIsNone(alerts._current_pct(self.stock, self.today))


class IngestCompletenessAndNullVolumeTests(TestCase):
    """M5（缺当日切下一源 + 高低点反推回填）与低危（非定稿不触发复权、分钟量可空）。"""

    def setUp(self):
        self.stock = Stock.objects.create(code='600000', name='浦发银行')
        from .market import _sources
        _sources._source_state.clear()

    def test_daily_missing_today_falls_through_and_backfills_high_low_times(self):
        today = date(2026, 9, 4)
        # 分钟线先入库
        t_high = timezone.make_aware(datetime(2026, 9, 4, 10, 15))
        t_low = timezone.make_aware(datetime(2026, 9, 4, 14, 20))
        MinuteBar.objects.create(
            stock=self.stock, datetime=t_high,
            open=Decimal('10.2'), close=Decimal('10.5'), high=Decimal('10.8'), low=Decimal('10.1'),
            volume=None,
        )
        MinuteBar.objects.create(
            stock=self.stock, datetime=t_low,
            open=Decimal('10.0'), close=Decimal('10.0'), high=Decimal('10.1'), low=Decimal('9.7'),
            volume=None,
        )

        class SourceMissingToday:
            name = 'src_old'

            def fetch_daily(self, symbol, start_date, end_date):
                return pd.DataFrame([{
                    '日期': '2026-09-03', '开盘': 10.0, '收盘': 10.1, '最高': 10.2, '最低': 9.9,
                    '成交量': 1000, '成交额': 10000,
                }])

        class SourceHasToday:
            name = 'src_full'

            def fetch_daily(self, symbol, start_date, end_date):
                return pd.DataFrame([
                    {'日期': '2026-09-03', '开盘': 10.0, '收盘': 10.1, '最高': 10.2, '最低': 9.9,
                     '成交量': 1000, '成交额': 10000},
                    {'日期': '2026-09-04', '开盘': 10.1, '收盘': 10.4, '最高': 10.8, '最低': 9.7,
                     '成交量': 2000, '成交额': 20000},
                ])

        after_close = timezone.make_aware(datetime(2026, 9, 4, 16, 0))
        with patch('stocks.ingest.timezone.now', return_value=after_close), \
                patch('stocks.trading_calendar.is_trading_day', return_value=True), \
                patch('stocks.datasources.chain.time.sleep'):
            n = ingest.fetch_daily_data(
                self.stock, start_date='20260903', end_date='20260904',
                sources=[SourceMissingToday(), SourceHasToday()],
            )
        self.assertEqual(n, 2)
        q = DailyQuote.objects.get(stock=self.stock, trade_date=today)
        self.assertEqual(q.source, 'src_full')
        self.assertEqual(q.high_time, t_high)
        self.assertEqual(q.low_time, t_low)

    def test_adjust_basis_ignores_unfinal_rows_and_minute_volume_allows_none(self):
        DailyQuote.objects.create(
            stock=self.stock, trade_date=date(2026, 9, 3),
            open_price=Decimal('10'), close_price=Decimal('10.00'),
            high_price=Decimal('10'), low_price=Decimal('10'),
            open_close_diff=Decimal('0'), open_close_pct=Decimal('0'),
            high_low_diff=Decimal('0'), high_low_pct=Decimal('0'),
            is_final=False,
        )
        df = pd.DataFrame([{'日期': '2026-09-03', '收盘': 10.50}])
        self.assertEqual(ingest._adjust_basis_changed(self.stock, df, today=date(2026, 9, 4)), [])

        mdf = pd.DataFrame([{
            '时间': '2026-09-04 09:31:00', '开盘': 10.0, '收盘': 10.1,
            '最高': 10.2, '最低': 9.9, '成交量': None, '成交额': None,
        }])
        written = ingest._save_minute_bars(self.stock, mdf, date(2026, 9, 4), 'sina', 1)
        self.assertEqual(written, 1)
        bar = MinuteBar.objects.get(stock=self.stock)
        self.assertIsNone(bar.volume)


class SinaDirectSearchAndFloatSharesTests(SimpleTestCase):
    """M12（新浪分钟线直连）、M11（搜索单飞冷却）、流通股本防误熔断与调度锁忙评估。"""

    def test_sina_direct_minute_parses_jsonp_without_daily_call(self):
        fake_resp = MagicMock()
        fake_resp.text = (
            '/*comment*/=([{"day":"2026-09-04 09:31:00","open":"10.1","high":"10.2",'
            '"low":"10.0","close":"10.15","volume":"12000"}]);'
        )
        with patch('stocks.datasources.sina.requests.get', return_value=fake_resp) as mget, \
                patch('stocks.datasources.sina.ak.stock_zh_a_daily') as mdaily:
            df = sina.SinaSource().fetch_minute('600000', '2026-09-04 09:30:00', '2026-09-04 15:00:00')
        mget.assert_called_once()
        mdaily.assert_not_called()
        self.assertEqual(len(df), 1)
        self.assertEqual(float(df.iloc[0]['收盘']), 10.15)

    def test_search_single_flight_and_failure_cooldown(self):
        search._stock_list_cache.update({'df': None, 'expires': 0, 'fail_until': 0})
        calls = 0
        barrier = threading.Barrier(2)

        def slow_list():
            nonlocal calls
            calls += 1
            time.sleep(0.05)
            return pd.DataFrame([{'code': '600000', 'name': '浦发银行'}])

        out = []

        def worker():
            barrier.wait()
            out.append(search.search_stocks('浦发'))

        with patch('stocks.search.ak.stock_info_a_code_name', side_effect=slow_list):
            t1 = threading.Thread(target=worker)
            t2 = threading.Thread(target=worker)
            t1.start()
            t2.start()
            t1.join()
            t2.join()
        self.assertEqual(calls, 1)
        self.assertEqual(len(out[0]), 1)

        # 失败进入冷却，不再重复打上游
        search._stock_list_cache.update({'df': None, 'expires': 0, 'fail_until': 0})
        with patch('stocks.search.ak.stock_info_a_code_name', side_effect=RuntimeError('down')) as m:
            self.assertEqual(search.search_stocks('浦发'), [])
            self.assertEqual(search.search_stocks('浦发'), [])
        self.assertEqual(m.call_count, 1)

    def test_float_shares_drops_zero_row_and_parse_error_no_circuit_break(self):
        text = 'var x=([{"date":"2020-01-01","amount":0},{"date":"2025-01-01","amount":1000}]);'
        hist = float_shares.parse_share_history(text)
        self.assertEqual(hist, [(date(2025, 1, 1), 1000 * 1e4)])

        float_shares._cache.clear()
        float_shares._fail_state.update({'count': 0, 'until': 0.0})
        bad_resp = MagicMock(text='<html>bad</html>')
        ok_resp = MagicMock(text='var x=([{"date":"2025-01-01","amount":500}]);')
        with override_settings(STOCKTRACE_FLOAT_SHARES_ENABLED=True), \
                patch('stocks.datasources.float_shares.requests.get',
                      side_effect=[bad_resp, bad_resp, bad_resp, ok_resp]):
            for code in ('000001', '000002', '000003'):
                self.assertIsNone(float_shares.fetch_float_share_history(code))
            # 3 只解析失败不应触发全局熔断，第 4 只仍能正常请求
            self.assertIsNotNone(float_shares.fetch_float_share_history('600000'))

    def test_guarded_on_busy_runs_alert_eval_when_lock_occupied(self):
        ran_main = []
        ran_busy = []
        wrapped = scheduler._guarded(
            lambda: ran_main.append(1), 'stock_quotes', wait=0,
            on_busy=lambda: ran_busy.append(1),
        )
        with patch('stocks.task_lock.TaskLock.acquire', return_value=False):
            wrapped()
        self.assertEqual(ran_main, [])
        self.assertEqual(ran_busy, [1])
