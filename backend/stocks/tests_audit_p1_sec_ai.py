"""P1 安全、AI、选股与写接口校验回归测试（SEC-H1 / Webhook / Write Views / Screener DSL / AiJob）。"""

import json
import math
from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from stocks import alerts
from stocks.ai import jobs as ai_jobs
from stocks.ai.llm import (
    LlmClient,
    LlmError,
    _make_pinned_adapter,
    _parse_json_object,
    resolve_and_validate_base_url,
)
from stocks.ai.crypto import encrypt_api_key
from stocks.models import AiJob, AiProvider, Stock, StockGroup
from stocks.screener.engine import ConditionError, _validate, run_screener_with_meta


class LlmSecurityAndJsonTests(SimpleTestCase):
    """SEC-H1：连接层固定 IP、重试复检 DNS、<think> 剥离与 JSON mode 共享超时预算。"""

    def test_pinned_adapter_dials_validated_ip_and_preserves_host(self):
        adapter = _make_pinned_adapter('93.184.216.34')
        https_pool_cls = adapter.poolmanager.pool_classes_by_scheme['https']
        conn = https_pool_cls.ConnectionCls(host='api.example.com', port=443)
        seen = {}

        def fake_create_conn(addr, *args, **kwargs):
            seen['addr'] = addr
            raise OSError('stop_before_network')

        with patch('urllib3.connection.connection.create_connection', side_effect=fake_create_conn):
            with self.assertRaises(Exception):
                conn._new_conn()
        self.assertEqual(seen['addr'], ('93.184.216.34', 443))
        # _new_conn 结束后 host 恢复为原域名，供后续 TLS SNI 与证书主机名校验使用
        self.assertEqual(conn.host, 'api.example.com')

    def test_resolve_and_validate_returns_public_ip(self):
        fake_info = [(2, 1, 6, '', ('93.184.216.34', 443))]
        with patch('stocks.ai.llm.socket.getaddrinfo', return_value=fake_info):
            url, ip = resolve_and_validate_base_url('https://api.example.com/')
        self.assertEqual(url, 'https://api.example.com')
        self.assertEqual(ip, '93.184.216.34')

    def test_parse_json_object_strips_think_block(self):
        raw = '<think>比如 {"example": 1} 只是草稿</think>\n```json\n{"logic": "all", "conditions": []}\n```'
        self.assertEqual(_parse_json_object(raw), {'logic': 'all', 'conditions': []})

    def test_chat_json_422_falls_back_with_shared_deadline(self):
        provider = MagicMock()
        provider.base_url = 'https://api.example.com'
        provider.api_key_encrypted = encrypt_api_key('sk-test-1234')
        provider.model = 'gpt-4o-mini'
        provider.param_style = 'standard'
        client = LlmClient(provider)

        seen_deadlines = []

        def fake_chat(messages, temperature, max_tokens, timeout=None, max_retries=None, extra=None, deadline=None):
            seen_deadlines.append(deadline)
            if extra:
                raise LlmError('422', kind='upstream', status_code=422)
            return '{"ok": 1}', {}

        with patch.object(client, '_chat', side_effect=fake_chat):
            obj, _ = client.chat_json([{'role': 'user', 'content': 'hi'}])
        self.assertEqual(obj, {'ok': 1})
        self.assertEqual(len(seen_deadlines), 2)
        self.assertEqual(seen_deadlines[0], seen_deadlines[1])


class WebhookHardeningTests(SimpleTestCase):
    """推送 URL 禁用重定向、生产要求 https、日志不回显含密钥的 URL。"""

    def test_push_error_log_does_not_leak_sendkey(self):
        secret_url = 'https://sctapi.ftqq.com/SCT_SUPER_SECRET_KEY_12345.send'
        with override_settings(STOCKTRACE_PUSH_URL=secret_url, DEBUG=False), \
                patch('stocks.alerts.requests.post', side_effect=requests.ConnectionError(f'failed {secret_url}')), \
                self.assertLogs('stocks.alerts', level='WARNING') as cm:
            ok = alerts.push_message('title', 'body')
        self.assertFalse(ok)
        joined = '\n'.join(cm.output)
        self.assertNotIn('SCT_SUPER_SECRET_KEY_12345', joined)
        self.assertIn('sctapi.ftqq.com', joined)

    def test_push_disallows_redirects_and_http_in_prod(self):
        with override_settings(STOCKTRACE_PUSH_URL='http://push.example/x', DEBUG=False), \
                patch('stocks.alerts.requests.post') as mock_post:
            self.assertFalse(alerts.push_message('t', 'd'))
        mock_post.assert_not_called()

        resp = MagicMock()
        resp.status_code = 302
        with override_settings(STOCKTRACE_PUSH_URL='https://push.example/x', DEBUG=False), \
                patch('stocks.alerts.requests.post', return_value=resp) as mock_post:
            self.assertFalse(alerts.push_message('t', 'd'))
        self.assertIs(mock_post.call_args.kwargs['allow_redirects'], False)


class WriteViewValidationTests(TestCase):
    """写接口类型/范围校验返回 400 而非 500；StockSerializer 禁止 mass-assign is_active。"""

    def setUp(self):
        self.client = APIClient()
        self.stock = Stock.objects.create(code='600000', name='浦发银行')
        self.group = StockGroup.objects.create(name='银行')

    def test_malformed_payloads_return_400_not_500(self):
        r1 = self.client.post('/api/alerts/', {'stock_id': 'abc', 'rule_type': 'price_above', 'threshold': 10}, format='json')
        self.assertEqual(r1.status_code, 400)
        r2 = self.client.post('/api/alerts/', {'stock_id': self.stock.id, 'rule_type': 'price_above', 'threshold': 10, 'note': 123}, format='json')
        self.assertEqual(r2.status_code, 400)
        r3 = self.client.post('/api/alerts/events/read/', {'ids': ['bad']}, format='json')
        self.assertEqual(r3.status_code, 400)
        r4 = self.client.post('/api/alerts/events/read/', {'ids': list(range(1, 505))}, format='json')
        self.assertEqual(r4.status_code, 400)
        r5 = self.client.post('/api/screener/presets/', json.dumps([]), content_type='application/json')
        self.assertEqual(r5.status_code, 400)
        r6 = self.client.post('/api/stock-groups/', {'name': 12345}, format='json')
        self.assertEqual(r6.status_code, 400)
        r7 = self.client.patch(f'/api/stock-groups/{self.group.id}/', {'order': True}, format='json')
        self.assertEqual(r7.status_code, 400)
        r8 = self.client.patch(f'/api/stock-groups/{self.group.id}/', {'order': 10**25}, format='json')
        self.assertEqual(r8.status_code, 400)
        r9 = self.client.post('/api/stocks/', json.dumps([]), content_type='application/json')
        self.assertEqual(r9.status_code, 400)

    def test_stock_serializer_blocks_is_active_and_negative_holding(self):
        r = self.client.patch(f'/api/stocks/{self.stock.id}/', {'is_active': False}, format='json')
        self.assertEqual(r.status_code, 200)
        self.stock.refresh_from_db()
        self.assertTrue(self.stock.is_active)

        r_neg = self.client.patch(f'/api/stocks/{self.stock.id}/', {'cost_price': -1}, format='json')
        self.assertEqual(r_neg.status_code, 400)
        r_big = self.client.patch(f'/api/stocks/{self.stock.id}/', {'quantity': 10**20}, format='json')
        self.assertEqual(r_big.status_code, 400)


class ScreenerDslAndAiQueueTests(TestCase):
    """选股 DSL 严格校验（between/bool/NaN/上限）、估值口径 meta、AiJob 队列上限。"""

    def test_screener_validate_rejects_bad_between_bool_nan_and_overflow(self):
        bad_specs = [
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'between', 'value': 'bad'}]},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'between', 'value': [5, 1]}]},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': True}]},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': math.nan}]},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': 1}] * 31},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': 1}], 'order_dir': 'sideways'},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': 1}], 'limit': True},
            {'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': 1}], 'limit': 9999},
        ]
        for spec in bad_specs:
            with self.assertRaises(ConditionError):
                _validate(spec)

    def test_screener_meta_includes_valuation_mode(self):
        _, meta = run_screener_with_meta({'logic': 'all', 'conditions': [{'field': 'change_pct', 'op': 'gt', 'value': 0}]})
        self.assertEqual(meta['valuation_mode'], 'intraday_snapshot')
        self.assertIn('valuation_note', meta)

    def test_ai_job_queue_cap_returns_429(self):
        stock = Stock.objects.create(code='600519', name='贵州茅台')
        AiProvider.objects.create(
            name='p', base_url='https://api.example.com', model='m',
            api_key_encrypted=encrypt_api_key('sk-123456'), is_enabled=True,
        )
        for i in range(2):
            AiJob.objects.create(job_id=f'j{i}', kind='analysis', status=AiJob.STATUS_PENDING, params={})
        client = APIClient()
        with override_settings(STOCKTRACE_AI_MAX_PENDING_JOBS=2), patch.object(ai_jobs, 'ensure_worker'):
            r = client.post(f'/api/stocks/{stock.id}/ai-analysis/?async=1')
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.data['error'], 'busy')
