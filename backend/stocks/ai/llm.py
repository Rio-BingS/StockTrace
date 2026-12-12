"""LLM 客户端：统一走 OpenAI 兼容 /chat/completions 协议。"""
import ipaddress
import json
import logging
import random
import re
import socket
import threading
import time
from urllib.parse import urlsplit

import requests
import urllib3
from django.conf import settings
from requests.adapters import HTTPAdapter

from .crypto import decrypt_api_key

logger = logging.getLogger(__name__)
_ORIG_REQUESTS_POST = requests.post


class LlmError(Exception):
    """LLM 调用失败（网络/上游/配置）——上层如实报错，绝不伪造结果

    kind：通用错误分类（config/network/timeout/redirect/auth/rate_limit/upstream/
    bad_response/empty/truncated/busy），status_code：上游 HTTP 状态码（有则填）。
    message 只用于服务端日志，不含上游响应体；对外只给按 kind 的通用文案（SEC-07）。
    usage：上游已计费的 token 用量（empty/truncated 时可能有）。
    """

    def __init__(self, message, kind='upstream', status_code=None, usage=None):
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.usage = usage


# ---- 全局并发上限（AIX-02）----
# 进程内信号量：gunicorn 只有少量线程，同步 LLM 调用一次占一个线程几十秒，
# 并发上限满了立即报 busy（视图返回 429），不排队、不占线程。
_slot_lock = threading.Lock()
_slot_sem = None
_slot_size = None


def _max_concurrency():
    try:
        return max(1, int(getattr(settings, 'STOCKTRACE_AI_MAX_CONCURRENCY', 1)))
    except (TypeError, ValueError):
        return 1


def _get_semaphore():
    """按当前配置取信号量；配置变化（测试 override_settings）时重建。"""
    global _slot_sem, _slot_size
    size = _max_concurrency()
    with _slot_lock:
        if _slot_sem is None or _slot_size != size:
            _slot_sem = threading.BoundedSemaphore(size)
            _slot_size = size
        return _slot_sem


# 后台 AI 任务线程用 hold_ai_slot() 排队等到名额后，在本线程内标记"已持有"，
# 其中的 chat()/chat_json() 不再重复抢名额（否则自己挡自己）
_slot_local = threading.local()


class _AiSlot:
    """非阻塞占用一个 AI 并发名额；拿不到抛 LlmError(kind='busy')。"""

    def __enter__(self):
        if getattr(_slot_local, 'held', False):
            self.sem = None
            return self
        self.sem = _get_semaphore()
        if not self.sem.acquire(blocking=False):
            raise LlmError('AI 并发已满', kind='busy')
        return self

    def __exit__(self, *exc):
        if self.sem is not None:
            self.sem.release()
        return False


class hold_ai_slot:
    """后台任务用：阻塞等待一个 AI 并发名额（最多 timeout 秒），等不到抛 busy。

    同步请求仍是"满了立即 429"；排队只发生在异步任务里，不占 gunicorn 请求线程。
    """

    def __init__(self, timeout):
        self.timeout = timeout

    def __enter__(self):
        self.sem = _get_semaphore()
        if not self.sem.acquire(timeout=self.timeout):
            raise LlmError('等待 AI 并发名额超时', kind='busy')
        _slot_local.held = True
        return self

    def __exit__(self, *exc):
        _slot_local.held = False
        self.sem.release()
        return False


def _extract_text(data):
    """从 /chat/completions 响应 JSON 取正文；结构不对、空内容、截断都抛 LlmError（AIX-03）。"""
    usage = data.get('usage') if isinstance(data, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    usage = {
        'prompt_tokens': usage.get('prompt_tokens'),
        'completion_tokens': usage.get('completion_tokens'),
    }
    choices = data.get('choices') if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise LlmError('LLM 响应缺少 choices', kind='bad_response', status_code=200)
    choice = choices[0]
    msg = choice.get('message')
    if not isinstance(msg, dict):
        raise LlmError('LLM 响应缺少 message', kind='bad_response', status_code=200)
    content = msg.get('content')
    if content is not None and not isinstance(content, str):
        raise LlmError('LLM 响应 content 不是文本', kind='bad_response', status_code=200)
    if choice.get('finish_reason') == 'length':
        # 输出被 max_tokens 截断：半截内容不当作完整结果返回
        raise LlmError('LLM 输出被截断', kind='truncated', status_code=200, usage=usage)
    text = (content or '').strip()
    if not text:
        raise LlmError('LLM 返回空内容', kind='empty', status_code=200, usage=usage)
    return text, usage


def _retry_delay(attempt):
    # 随机退避：1s、2s…基数上加抖动，避免与上游限流窗口同步
    return min(8.0, (2 ** attempt) * random.uniform(0.5, 1.5))


def _ip_is_public(ip):
    # IPv4 映射的 IPv6（::ffff:127.0.0.1）按内嵌 IPv4 判断
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not (
        ip.is_multicast or ip.is_reserved or ip.is_unspecified
        or ip.is_loopback or ip.is_link_local or ip.is_private
    )


def _make_pinned_adapter(pinned_ip):
    """构造连接层固定 IP 的 HTTPAdapter（SEC-H1）：
    仅替换 TCP 拨号目标 _dns_host 为已校验 IP，保留原 host 用于 TLS SNI、证书校验与 Host 头，
    彻底消除 validate_base_url 与 requests.post 之间的 DNS 重绑定 TOCTOU 窗口。
    """
    class _PinnedHTTP(urllib3.connection.HTTPConnection):
        def _new_conn(self):
            orig = self._dns_host
            self._dns_host = pinned_ip
            try:
                return super()._new_conn()
            finally:
                self._dns_host = orig

    class _PinnedHTTPS(urllib3.connection.HTTPSConnection):
        def _new_conn(self):
            orig = self._dns_host
            self._dns_host = pinned_ip
            try:
                return super()._new_conn()
            finally:
                self._dns_host = orig

    class _PinnedHTTPPool(urllib3.connectionpool.HTTPConnectionPool):
        ConnectionCls = _PinnedHTTP

    class _PinnedHTTPSPool(urllib3.connectionpool.HTTPSConnectionPool):
        ConnectionCls = _PinnedHTTPS

    class _PinnedAdapter(HTTPAdapter):
        def init_poolmanager(self, *args, **kwargs):
            super().init_poolmanager(*args, **kwargs)
            self.poolmanager.pool_classes_by_scheme = {
                'http': _PinnedHTTPPool,
                'https': _PinnedHTTPSPool,
            }

    return _PinnedAdapter(pool_connections=1, pool_maxsize=1)


def resolve_and_validate_base_url(url):
    """校验 AI 服务商 base_url 并返回 (规范化地址, 已校验的首选 IP 或 None)；不合法抛 ValueError。

    防 SEC-01 / SEC-H1：Key 只能发往 https 公网地址，拒绝私网/回环/链路本地/保留地址（含 DNS 解析结果）。
    - AI_ALLOW_HTTP_BASE_URL=True 时放行 http（仅限本地开发）；
    - AI_BASE_URL_ALLOWED_HOSTS 非空时主机必须在白名单内；白名单内的主机视为运维显式信任，
      跳过内网地址检查（用于本地开发如 127.0.0.1 上的 Ollama）。
    """
    url = (url or '').strip()
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ValueError('接口地址格式不合法') from exc
    allow_http = bool(getattr(settings, 'AI_ALLOW_HTTP_BASE_URL', False))
    allowed_schemes = ('https', 'http') if allow_http else ('https',)
    if parts.scheme.lower() not in allowed_schemes:
        raise ValueError('接口地址必须以 https:// 开头')
    host = (parts.hostname or '').rstrip('.').lower()
    if not host:
        raise ValueError('接口地址缺少主机名')
    if parts.username is not None or parts.password is not None:
        raise ValueError('接口地址不能包含用户名/密码')
    if parts.query or parts.fragment:
        raise ValueError('接口地址不能包含查询参数或锚点')

    allowed_hosts = {
        h.strip().rstrip('.').lower()
        for h in getattr(settings, 'AI_BASE_URL_ALLOWED_HOSTS', []) or []
        if h and h.strip()
    }
    if allowed_hosts:
        if host not in allowed_hosts:
            raise ValueError(f'接口地址主机 {host} 不在白名单 AI_BASE_URL_ALLOWED_HOSTS 内')
        return url.rstrip('/'), None

    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(
                host, port or (443 if parts.scheme.lower() == 'https' else 80),
                proto=socket.IPPROTO_TCP,
            )
        except (OSError, UnicodeError) as exc:
            raise ValueError(f'接口地址主机 {host} 无法解析') from exc
        ips = [ipaddress.ip_address(info[4][0].split('%')[0]) for info in infos]
        if not ips:
            raise ValueError(f'接口地址主机 {host} 无法解析')
    for ip in ips:
        if not _ip_is_public(ip):
            raise ValueError('接口地址不能指向内网、回环、链路本地或保留地址')
    return url.rstrip('/'), str(ips[0])


def validate_base_url(url):
    """校验 AI 服务商 base_url，返回规范化后的地址（去尾部 /）；不合法抛 ValueError。"""
    normalized, _ = resolve_and_validate_base_url(url)
    return normalized


# 响应体硬上限（2MB）：防止异常上游无限制返回打爆 Web 900M 内存（M9）
_LLM_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


def _read_error_preview(resp, limit=300):
    """流式错误响应只读极小前缀做 debug 日志，不把整块错误体拉进内存。"""
    chunks, size = [], 0
    try:
        for chunk in resp.iter_content(chunk_size=1024):
            if not chunk:
                continue
            chunks.append(chunk)
            size += len(chunk)
            if size >= limit:
                break
    except requests.RequestException:
        return ''
    return b''.join(chunks)[:limit].decode('utf-8', errors='replace')


def _read_bounded_json(resp, deadline=None, max_bytes=_LLM_MAX_RESPONSE_BYTES):
    """流式分块读响应体：实时校验总时长 deadline 与累计字节上限（M9）。

    解决 requests read timeout 只限制两次收到字节间隔、DeepSeek 排队持续吐空行
    可无限挂住线程导致租约过期和重复计费的问题。
    """
    chunks = []
    total = 0
    for chunk in resp.iter_content(chunk_size=16384):
        if deadline is not None and time.monotonic() > deadline:
            raise LlmError('LLM 响应读取超过总时长上限', kind='timeout')
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise LlmError('LLM 响应体超出大小上限', kind='bad_response', status_code=resp.status_code)
        chunks.append(chunk)
    if deadline is not None and time.monotonic() > deadline:
        raise LlmError('LLM 响应读取超过总时长上限', kind='timeout')
    return json.loads(b''.join(chunks).decode('utf-8', errors='replace'))


class LlmClient:
    def __init__(self, provider):
        self.provider = provider
        self.base_url = provider.base_url.rstrip('/')
        self.api_key = decrypt_api_key(provider.api_key_encrypted)
        self._shared_deadline = None

    def chat(self, messages, temperature=0.3, max_tokens=2000, timeout=None,
             max_retries=None, deadline=None):
        """返回 (文本, usage dict)。失败抛 LlmError。

        受全局并发上限约束，满了立即抛 kind='busy'。
        """
        with _AiSlot():
            return self._chat(
                messages, temperature, max_tokens, timeout, max_retries, deadline=deadline,
            )

    def _chat(self, messages, temperature, max_tokens, timeout=None, max_retries=None,
              extra=None, deadline=None):
        # 配置在调用时读取（不在导入时固化），便于运维改环境变量后重启即生效
        timeout = timeout or int(getattr(settings, 'STOCKTRACE_LLM_TIMEOUT', 60))
        if max_retries is None:
            max_retries = int(getattr(settings, 'STOCKTRACE_LLM_MAX_RETRIES', 1))
        # 跨重试/跨降级/跨多服务商共享总时长上限（AIX-02）
        total = float(getattr(settings, 'STOCKTRACE_LLM_TOTAL_TIMEOUT', 90))
        effective_deadline = deadline or self._shared_deadline or (time.monotonic() + total)

        # 推理模型不传 temperature、OpenAI 推理模型用 max_completion_tokens（AIX-07）
        payload = build_payload(self.provider, messages, temperature, max_tokens)
        if extra:
            payload.update(extra)

        attempt = 0
        while True:
            remaining = effective_deadline - time.monotonic()
            if remaining <= 0:
                raise LlmError('LLM 调用超过总时长上限', kind='timeout')
            # 每次请求（含重试）前重新校验并固定解析 IP，防 DNS 重绑定（SEC-H1）
            try:
                _, pinned_ip = resolve_and_validate_base_url(self.base_url)
            except ValueError as exc:
                raise LlmError(f'接口地址不安全：{exc}', kind='config') from exc
            try:
                # 超过总时长上限后即使上游仍在慢速吐字节也会在读取阶段中止（M9）
                return self._post_once(
                    payload, min(timeout, remaining),
                    pinned_ip=pinned_ip, deadline=effective_deadline,
                )
            except LlmError as exc:
                if not _retryable(exc) or attempt >= max_retries:
                    raise
                delay = _retry_delay(attempt)
                # 退避后剩余时间太少就不再重试，直接报本次的错误
                if effective_deadline - time.monotonic() - delay < 1:
                    raise
                logger.info('LLM 调用失败将重试：kind=%s status=%s attempt=%s',
                            exc.kind, exc.status_code, attempt + 1)
                time.sleep(delay)
                attempt += 1

    def _post_once(self, payload, timeout, pinned_ip=None, deadline=None):
        url = f'{self.base_url}/chat/completions'
        headers = {
            'Authorization': f'Bearer {self.api_key}',
            'Content-Type': 'application/json',
        }
        session = None
        streamed = False
        try:
            # 生产运行且已解析公网 IP 时，通过固定 IP 适配器直连，彻底阻断第二次 DNS 查询（SEC-H1）；
            # trust_env=False 防止系统/环境代理或 ~/.netrc 绕过固定 IP 连接池（低危安全加固）；
            # stream=True 配合分块读取落地真实总时长与响应体大小上限（M9）。
            # 若测试对 requests.post 打桩，则沿用 requests.post 以兼容既有单测。
            if pinned_ip and requests.post is _ORIG_REQUESTS_POST:
                session = requests.Session()
                session.trust_env = False
                adapter = _make_pinned_adapter(pinned_ip)
                session.mount('https://', adapter)
                session.mount('http://', adapter)
                streamed = True
                resp = session.post(
                    url, headers=headers, json=payload, timeout=timeout,
                    allow_redirects=False, stream=True,
                )
            else:
                resp = requests.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=timeout,
                    # 不跟随重定向：防止 30x 把带 Key 的请求转到内网或第三方
                    allow_redirects=False,
                )
        except requests.ConnectTimeout as exc:
            if session is not None:
                session.close()
            # 连接阶段超时：请求未送达上游，可安全重试
            raise LlmError(f'LLM 连接超时：{exc}', kind='network') from exc
        except requests.Timeout as exc:
            if session is not None:
                session.close()
            raise LlmError(f'LLM 请求超时：{exc}', kind='timeout') from exc
        except requests.RequestException as exc:
            if session is not None:
                session.close()
            raise LlmError(f'LLM 请求失败：{exc}', kind='network') from exc

        try:
            if resp.status_code != 200:
                code = resp.status_code
                if 300 <= code < 400:
                    # 重定向不跟随，也不回显 Location
                    raise LlmError(f'LLM 上游返回重定向 {code}，已拒绝跟随',
                                   kind='redirect', status_code=code)
                if code in (401, 403):
                    kind = 'auth'
                elif code == 429:
                    kind = 'rate_limit'
                else:
                    kind = 'upstream'
                # 不把上游响应体放进异常（SEC-07），只在 debug 日志留一小段便于排障
                preview = _read_error_preview(resp) if streamed else (resp.text or '')[:300]
                logger.debug('LLM 上游返回 %s：%s', code, preview)
                raise LlmError(f'LLM 上游返回 {code}', kind=kind, status_code=code)

            try:
                data = (
                    _read_bounded_json(resp, deadline=deadline, max_bytes=_LLM_MAX_RESPONSE_BYTES)
                    if streamed else resp.json()
                )
            except ValueError as exc:
                raise LlmError('LLM 响应不是合法 JSON', kind='bad_response',
                               status_code=resp.status_code) from exc
            return _extract_text(data)
        finally:
            if streamed:
                resp.close()
            if session is not None:
                session.close()

    def chat_json(self, messages, temperature=0.0, max_tokens=2000, deadline=None):
        """要求严格 JSON 对象输出并解析；解析失败抛 LlmError，不猜不修。

        先用 JSON mode（response_format=json_object）；服务商不支持（400/422）时
        共享同一总超时预算退回普通模式。
        """
        total = float(getattr(settings, 'STOCKTRACE_LLM_TOTAL_TIMEOUT', 90))
        shared = deadline or self._shared_deadline or (time.monotonic() + total)
        with _AiSlot():
            try:
                text, usage = self._chat(
                    messages, temperature, max_tokens,
                    extra={'response_format': {'type': 'json_object'}},
                    deadline=shared,
                )
            except LlmError as exc:
                if exc.status_code not in (400, 422):
                    raise
                logger.info('服务商不支持 JSON mode（HTTP %s），退回普通模式', exc.status_code)
                text, usage = self._chat(messages, temperature, max_tokens, deadline=shared)
        obj = _parse_json_object(text)
        if obj is None:
            raise LlmError('LLM 未返回合法 JSON 对象', kind='bad_response', usage=usage)
        return obj, usage


# ---- 多服务商（AIX-07）----

def provider_ordering():
    """服务商选择/回退顺序：按优先级（小的先），再按录入顺序（AIX-07）。"""
    return ('priority', 'id')


def enabled_providers():
    from ..models import AiProvider
    return list(AiProvider.objects.filter(is_enabled=True).order_by(*provider_ordering()))


# 可回退到下一个服务商的错误：上游没有产出结果、换一家可能成功。
# 不回退：busy（本机并发满）、timeout（上游可能已计费仍在生成）、
# bad_response/empty/truncated（已计费，换一家等于重复花钱）
_FALLBACK_KINDS = ('config', 'network', 'auth', 'rate_limit', 'redirect')


def can_fallback(exc):
    kind = getattr(exc, 'kind', None) or ('config' if isinstance(exc, ValueError) else None)
    if kind in _FALLBACK_KINDS:
        return True
    code = getattr(exc, 'status_code', None)
    return kind == 'upstream' and code is not None and (code >= 500 or code == 404)


# 推理模型参数风格：
# - standard：temperature + max_tokens
# - reasoning：不传 temperature（DeepSeek-R1/QwQ 等会忽略或拒绝），仍用 max_tokens
# - openai_reasoning：OpenAI o 系列/gpt-5，不传 temperature，改用 max_completion_tokens
PARAM_STANDARD = 'standard'
PARAM_REASONING = 'reasoning'
PARAM_OPENAI_REASONING = 'openai_reasoning'
_OPENAI_REASONING_RE = re.compile(r'^(o\d+|gpt-5)([-.:]|$)')
_REASONING_RE = re.compile(r'reasoner|(^|[-_.:])r1($|[-_.:])|qwq|thinking')


def param_style(provider):
    """按服务商配置的 param_style 判断请求参数风格；auto/未知值时按模型名推断。"""
    explicit = getattr(provider, 'param_style', None)
    if explicit in (PARAM_STANDARD, PARAM_REASONING, PARAM_OPENAI_REASONING):
        return explicit
    name = (getattr(provider, 'model', '') or '').strip().lower().rsplit('/', 1)[-1]
    if _OPENAI_REASONING_RE.match(name):
        return PARAM_OPENAI_REASONING
    if _REASONING_RE.search(name):
        return PARAM_REASONING
    return PARAM_STANDARD


def build_payload(provider, messages, temperature, max_tokens):
    payload = {'model': provider.model, 'messages': messages}
    style = param_style(provider)
    if style == PARAM_STANDARD:
        payload['temperature'] = temperature
    if style == PARAM_OPENAI_REASONING:
        payload['max_completion_tokens'] = max_tokens
    else:
        payload['max_tokens'] = max_tokens
    return payload


def _retryable(exc):
    # 只重试暂时性错误：限流、5xx、连接失败；读超时可能已在上游计费，不重试
    if exc.kind in ('rate_limit', 'network'):
        return True
    return exc.kind == 'upstream' and exc.status_code is not None and exc.status_code >= 500


_THINK_BLOCK_RE = re.compile(r'<think\b[^>]*>.*?</think>', re.IGNORECASE | re.DOTALL)
_JSON_FENCE_RE = re.compile(r'```(?:json)?\s*\n(.*?)```', re.IGNORECASE | re.DOTALL)


def _parse_json_object(text):
    """解析 LLM 文本为 dict：先剥离推理模型的 <think> 块，再优先解析 fenced JSON，
    否则扫描完整 {...}（多段时取最后一个有效 dict），非 dict 返回 None。"""
    cleaned = _THINK_BLOCK_RE.sub('', text or '').strip()
    stripped = _strip_code_fence(cleaned)
    try:
        obj = json.loads(stripped)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        pass
    # 优先取最后一个 ```json ... ``` 代码块内的对象
    fenced_blocks = _JSON_FENCE_RE.findall(cleaned)
    for block in reversed(fenced_blocks):
        try:
            obj = json.loads(block.strip())
            if isinstance(obj, dict):
                return obj
        except ValueError:
            continue
    decoder = json.JSONDecoder()
    last_obj = None
    idx = cleaned.find('{')
    while idx != -1:
        try:
            obj, end = decoder.raw_decode(cleaned, idx)
        except ValueError:
            idx = cleaned.find('{', idx + 1)
            continue
        if isinstance(obj, dict):
            last_obj = obj
            idx = cleaned.find('{', end)
        else:
            idx = cleaned.find('{', idx + 1)
    return last_obj


def _strip_code_fence(text):
    text = text.strip()
    if text.startswith('```'):
        first_newline = text.find('\n')
        if first_newline != -1:
            text = text[first_newline + 1:]
        if text.endswith('```'):
            text = text[:-3]
    return text.strip()
