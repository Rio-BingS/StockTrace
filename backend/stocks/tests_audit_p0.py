"""P0 审核修复回归测试（AI-H1 / BE-H2 / BE-H3）。"""

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from stocks import ingest, jobs
from stocks.ai.prompts import build_translate_messages
from stocks.market import snapshots
from stocks.models import DailyQuote, MarketDailySnapshot, Stock


class AiPromptConsistencyTests(SimpleTestCase):
    """AI-H1：选股翻译提示词不得否定 Schema 中已开放的估值/换手字段。"""

    def test_translate_prompt_does_not_contradict_valuation_fields(self):
        msgs = build_translate_messages('市盈率低于20且换手率大于2%')
        system = msgs[0]['content']
        for key in ('pe_ttm', 'pb', 'turnover_rate', 'float_mv', 'total_mv'):
            self.assertIn(key, system)
        self.assertNotIn('如市盈率、市值、换手率', system)


class DailySummaryAndAdjustPinTests(TestCase):
    """BE-H2：长假后收盘汇总必须保留历史重叠以触发复权检测，且全量重拉锁定触发源。"""

    def setUp(self):
        self.stock = Stock.objects.create(code='600519', name='贵州茅台')
        # 模拟国庆前最后一个交易日（距今 9 天）已有旧前复权收盘价 100.00
        DailyQuote.objects.create(
            stock=self.stock,
            trade_date=date(2026, 9, 30),
            open_price=Decimal('99.00'),
            close_price=Decimal('100.00'),
            high_price=Decimal('101.00'),
            low_price=Decimal('98.00'),
            open_close_diff=Decimal('1.00'),
            open_close_pct=Decimal('1.01'),
            high_low_diff=Decimal('3.00'),
            high_low_pct=Decimal('3.06'),
        )

    def test_post_long_holiday_daily_summary_triggers_full_refetch_pinned_to_source(self):
        src = MagicMock()
        src.name = 'sina'
        inc_df = pd.DataFrame([
            # 节前重叠日除权后收盘价由 100 变为 90（变化 10% > 0.2%）
            {'日期': '2026-09-30', '开盘': 89.0, '收盘': 90.0, '最高': 91.0, '最低': 88.0, '成交量': 1000, '成交额': 90000},
            {'日期': '2026-10-09', '开盘': 90.5, '收盘': 92.0, '最高': 93.0, '最低': 90.0, '成交量': 1200, '成交额': 110000},
        ])
        full_df = inc_df.copy()

        calls = []

        def fake_try(method, symbol, start, end, sources=None):
            calls.append((start, end, sources))
            return (src, inc_df if len(calls) == 1 else full_df)

        holiday_return = datetime(2026, 10, 9, 15, 20)
        aware = timezone.make_aware(holiday_return)
        with patch('django.utils.timezone.now', return_value=aware), \
                patch('stocks.trading_calendar.is_trading_day', return_value=True), \
                patch('stocks.ingest._try_sources', side_effect=fake_try), \
                patch('stocks.jobs.fetch_minute_data'), \
                patch('stocks.jobs.time.sleep'):
            jobs.fetch_daily_summary()

        # 第一次增量应锚定 2026-09-30 往前 5 天（20260925），而不是 10-09 减 3 天（20261006）
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], '20260925')
        self.assertEqual(calls[0][1], '20261009')
        # 第二次全量重拉应锁定触发检测的同一数据源 [src]
        self.assertEqual(calls[1][2], [src])
        q_new = DailyQuote.objects.get(stock=self.stock, trade_date=date(2026, 10, 9))
        self.assertEqual(q_new.prev_close, Decimal('90.00'))


class EtfSnapshotMergeAndVerifyTests(TestCase):
    """BE-H3：ETF 快照合并保护（防纯沪市覆盖沪深全量）+ 双市场覆盖自检。"""

    def test_sh_only_refresh_preserves_sz_rows_and_em_fields(self):
        d = date(2026, 9, 7)
        MarketDailySnapshot.objects.create(
            kind=MarketDailySnapshot.KIND_ETF_SHARE,
            trade_date=d,
            payload=[
                {'code': '510300', 'name': '沪深300ETF', 'share': 100.0, 'market_cap': 400.0, 'turnover': 50.0},
                {'code': '159915', 'name': '创业板ETF', 'share': 80.0, 'market_cap': 200.0, 'turnover': 30.0},
            ],
        )
        sse_only = [
            {'code': '510300', 'name': '沪深300ETF', 'share': 105.0, 'market_cap': None, 'turnover': None},
        ]
        aware = timezone.make_aware(datetime(2026, 9, 7, 17, 0))
        with patch('django.utils.timezone.now', return_value=aware), \
                patch('stocks.trading_calendar.is_trading_day', return_value=True), \
                patch('stocks.market.sectors.fetch_industry_fund_flow', return_value=[]), \
                patch('stocks.market.sectors.fetch_concept_fund_flow', return_value=[]), \
                patch('stocks.market.snapshots._etf_spot_fresh_for', return_value=False), \
                patch('stocks.market.snapshots.fetch_sse_share_rows', return_value=sse_only), \
                patch('stocks.market.snapshots.fetch_market_ff_merged_rows', return_value=({}, [])):
            snapshots.save_daily_snapshots(trade_date=d)

        snap = MarketDailySnapshot.objects.get(kind=MarketDailySnapshot.KIND_ETF_SHARE, trade_date=d)
        by_code = {r['code']: r for r in snap.payload}
        self.assertIn('159915', by_code)  # 深市 ETF 未被抹掉
        self.assertEqual(by_code['510300']['share'], 105.0)  # 上交所官方份额已更新
        self.assertEqual(by_code['510300']['market_cap'], 400.0)  # 原东财市值未变 None
        self.assertEqual(by_code['510300']['turnover'], 50.0)  # 原东财成交额未变 None

    def test_verify_flags_sh_only_etf_snapshot(self):
        d = date(2026, 9, 7)
        aware = timezone.make_aware(datetime(2026, 9, 7, 17, 0))
        MarketDailySnapshot.objects.create(kind=MarketDailySnapshot.KIND_INDUSTRY_FF, trade_date=d, payload=[{'name': 'A', 'net': 1}])
        MarketDailySnapshot.objects.create(kind=MarketDailySnapshot.KIND_CONCEPT_FF, trade_date=d, payload=[{'name': 'B', 'net': 1}])
        MarketDailySnapshot.objects.create(kind=MarketDailySnapshot.KIND_MARKET_FF, trade_date=d, payload=[{'date': '2026-09-07', 'main_net': 1}])
        MarketDailySnapshot.objects.create(
            kind=MarketDailySnapshot.KIND_ETF_SHARE,
            trade_date=d,
            payload=[{'code': f'510{i:03d}'} for i in range(150)],
        )
        with patch('django.utils.timezone.now', return_value=aware), \
                patch('stocks.trading_calendar.is_trading_day', return_value=True):
            missing = snapshots.verify_daily_snapshots(trade_date=d)
        self.assertEqual(missing, [MarketDailySnapshot.KIND_ETF_SHARE])

    def test_merge_market_ff_and_margin_do_not_synthesize_zero_for_missing_side(self):
        merged = snapshots.merge_market_ff_rows({
            '1.000001': {'2026-09-07': {'main_net': 100.0, 'small_net': 10.0}},
            '0.399001': {'2026-09-07': {'main_net': 50.0, 'small_net': None}},
        })
        self.assertEqual(merged['2026-09-07']['main_net'], 150.0)
        self.assertIsNone(merged['2026-09-07']['small_net'])

        m_row = snapshots.margin_snapshot_row(date(2026, 9, 7), {'total': 10.0, 'rz': 9.0}, {'total': None, 'rz': None})
        self.assertIsNone(m_row['total'])
        self.assertIsNone(m_row['rz'])

    def test_prev_close_zero_does_not_drop_valid_daily_bar(self):
        stock = Stock.objects.create(code='000001', name='平安银行')
        DailyQuote.objects.create(
            stock=stock,
            trade_date=date(2026, 9, 4),
            open_price=Decimal('0'),
            close_price=Decimal('0'),
            high_price=Decimal('0'),
            low_price=Decimal('0'),
            open_close_diff=Decimal('0'),
            open_close_pct=Decimal('0'),
            high_low_diff=Decimal('0'),
            high_low_pct=Decimal('0'),
        )
        src = MagicMock()
        src.name = 'em'
        df = pd.DataFrame([
            {'日期': '2026-09-07', '开盘': 10.0, '收盘': 10.5, '最高': 10.6, '最低': 9.9, '成交量': 1000, '成交额': 10500},
        ])
        with patch('stocks.ingest._try_sources', return_value=(src, df)):
            n = ingest.fetch_daily_data(stock, start_date='20260907', end_date='20260907')
        self.assertEqual(n, 1)
        q = DailyQuote.objects.get(stock=stock, trade_date=date(2026, 9, 7))
        self.assertIsNone(q.change_pct)
