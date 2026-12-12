"""批次 4 审核修复回归测试：M9（LLM 流式总超时与大小上限）、代理防绕过、M10 锁目录、等锁不误报、运维内存配额一致性。"""

import os
import re
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from . import task_lock, tasks
from .ai import llm

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class LlmStreamTimeoutAndProxyTests(SimpleTestCase):
    """M9（慢速吐字节总超时 + 响应体硬上限）与 trust_env=False 防代理绕过固定 IP。"""

    def test_read_bounded_json_aborts_on_slow_drip_past_deadline(self):
        class SlowDripResp:
            status_code = 200

            def iter_content(self, chunk_size=16384):
                # 模拟 DeepSeek 排队期间持续吐空行保活
                for _ in range(5):
                    time.sleep(0.03)
                    yield b'\n'
                yield b'{"choices":[{"message":{"content":"ok"}}]}'

        with self.assertRaises(llm.LlmError) as cm:
            llm._read_bounded_json(SlowDripResp(), deadline=time.monotonic() + 0.05)
        self.assertEqual(cm.exception.kind, 'timeout')

    def test_read_bounded_json_rejects_oversized_response(self):
        class HugeResp:
            status_code = 200

            def iter_content(self, chunk_size=16384):
                for _ in range(5):
                    yield b'x' * 512

        with self.assertRaises(llm.LlmError) as cm:
            llm._read_bounded_json(HugeResp(), deadline=time.monotonic() + 5, max_bytes=1024)
        self.assertEqual(cm.exception.kind, 'bad_response')

    def test_pinned_session_disables_trust_env_even_with_https_proxy(self):
        provider = SimpleNamespace(
            base_url='https://api.example.com/v1',
            api_key_encrypted='dummy',
            model='m',
            param_style='auto',
        )
        created_sessions = []

        class FakeResp:
            status_code = 200

            def iter_content(self, chunk_size=16384):
                yield b'{"choices":[{"message":{"content":"hi"}}],"usage":{"prompt_tokens":1,"completion_tokens":1}}'

            def close(self):
                pass

        class FakeSession:
            def __init__(self):
                self.trust_env = True
                self.mounted = []
                self.post_kwargs = None
                created_sessions.append(self)

            def mount(self, prefix, adapter):
                self.mounted.append(prefix)

            def post(self, *args, **kwargs):
                self.post_kwargs = kwargs
                return FakeResp()

            def close(self):
                pass

        with patch('stocks.ai.llm.decrypt_api_key', return_value='sk-test'), \
                patch('stocks.ai.llm.requests.Session', FakeSession), \
                patch.dict(os.environ, {'HTTPS_PROXY': 'http://127.0.0.1:7890'}):
            client = llm.LlmClient(provider)
            text, _usage = client._post_once(
                {'model': 'm', 'messages': []}, timeout=10,
                pinned_ip='93.184.216.34', deadline=time.monotonic() + 10,
            )

        self.assertEqual(text, 'hi')
        self.assertEqual(len(created_sessions), 1)
        self.assertFalse(created_sessions[0].trust_env)
        self.assertTrue(created_sessions[0].post_kwargs.get('stream'))


class TaskLockAndWaitingLockTests(SimpleTestCase):
    """M10（生产默认 /run/stocktrace 锁目录）与等锁期间不误判疑似挂死。"""

    @override_settings(DEBUG=False, STOCKTRACE_RUN_DIR='')
    def test_lock_path_prefers_run_stocktrace_in_production_when_present(self):
        with patch('stocks.task_lock.os.path.isdir', return_value=True):
            path = task_lock.lock_path('stock_quotes')
        self.assertEqual(os.path.normpath(path), os.path.normpath('/run/stocktrace/task-stock_quotes.lock'))

    def test_waiting_lock_does_not_trigger_stale_warning(self):
        old_state = dict(tasks._state)
        old_started = tasks._started_at
        try:
            with tasks._lock:
                tasks._state.update(
                    running=True, task='one', stale=False, waiting_lock=True, last_error=None,
                )
                tasks._started_at = time.monotonic() - 750  # 超过 one 的 600s 阈值，但仍在合法等锁
                tasks._recover_stale_locked()
                self.assertFalse(tasks._state['stale'])
                self.assertIsNone(tasks._state['last_error'])
        finally:
            with tasks._lock:
                tasks._state.clear()
                tasks._state.update(old_state)
                tasks._started_at = old_started


class DeployConsistencyTests(SimpleTestCase):
    """运维配置与文档一致性：1H2G MemoryMax 合计 ≤ 1550M，env.example 含 STOCKTRACE_RUN_DIR。"""

    def test_systemd_memory_max_total_within_1h2g_budget_and_docs_match(self):
        deploy_dir = _REPO_ROOT / 'deploy'
        web_unit = (deploy_dir / 'stocktrace.service').read_text(encoding='utf-8')
        sched_unit = (deploy_dir / 'stocktrace-scheduler.service').read_text(encoding='utf-8')
        env_example = (deploy_dir / 'env.example').read_text(encoding='utf-8')
        deploy_md = (deploy_dir / 'DEPLOY.md').read_text(encoding='utf-8')

        web_mem = int(re.search(r'^MemoryMax=(\d+)M', web_unit, re.M).group(1))
        sched_mem = int(re.search(r'^MemoryMax=(\d+)M', sched_unit, re.M).group(1))
        self.assertLessEqual(web_mem + sched_mem, 1550)
        self.assertIn(f'MemoryMax={sched_mem}M', deploy_md)
        self.assertNotIn('MemoryMax=700M', deploy_md)
        self.assertIn('industry_ff`/`concept_ff', deploy_md)
        self.assertRegex(env_example, r'(?m)^STOCKTRACE_RUN_DIR=/run/stocktrace\s*$')
