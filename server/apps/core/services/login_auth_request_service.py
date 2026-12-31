import hashlib
import secrets
import uuid
from copy import deepcopy
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings as django_settings
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone

from apps.core.logger import logger

AUTH_REQUEST_PREFIX = "login_auth_request:"
AUTH_REQUEST_TTL = 300
AUTH_REQUEST_SIGNING_SALT = "core.login_auth_request"
LOGIN_AUTH_BROWSER_COOKIE_PREFIX = "bklite_login_auth_browser_"
LOGIN_AUTH_BROWSER_SIGNING_SALT = "core.login_auth_browser"
LOGIN_RESULT_ALLOWED_KEYS = {
    "id",
    "token",
    "username",
    "display_name",
    "domain",
    "locale",
    "timezone",
    "temporary_pwd",
    "enable_otp",
    "password_expiry_reminder",
    "redirect_url",
    "require_otp",
    "challenge_id",
    "qr_code",
    "need_binding",
    "otp_setup_key",
    "legacy_redirect_url",
}

LOGIN_AUTH_CALLBACK_PATH = "/api/v1/core/api/login_auth/callback/"
LOGIN_AUTH_RESULT_PATH = "/auth/signin/login-auth-result"


def _split_first_header_value(value: str | None) -> str:
    return (value or "").split(",", 1)[0].strip()


def _default_port(scheme: str) -> int | None:
    if scheme == "http":
        return 80
    if scheme == "https":
        return 443
    return None


def _parse_origin_parts(origin: str) -> tuple[str, str, int] | None:
    if not isinstance(origin, str):
        return None
    try:
        parsed = urlparse(origin)
        port = parsed.port
    except (ValueError, TypeError):
        return None
    if parsed.scheme not in ("http", "https"):
        return None
    if not parsed.hostname:
        return None
    if parsed.path not in ("", "/"):
        return None
    if parsed.query or parsed.fragment:
        return None
    return parsed.scheme, parsed.hostname.lower(), port or _default_port(parsed.scheme)


def _parse_request_origin_parts(scheme: str, host: str) -> tuple[str, str, int] | None:
    scheme = (scheme or "").strip().rstrip(":").lower()
    host = _split_first_header_value(host)
    if scheme not in ("http", "https") or not host:
        return None
    try:
        parsed = urlparse(f"{scheme}://{host}")
        port = parsed.port
    except (ValueError, TypeError):
        return None
    if not parsed.hostname:
        return None
    return scheme, parsed.hostname.lower(), port or _default_port(scheme)


def _normalize_public_base_url(base_url: str) -> str:
    base_url = base_url.strip().rstrip("/")
    try:
        parsed = urlparse(base_url)
        port = parsed.port
    except (ValueError, TypeError):
        return base_url
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return base_url
    if port == _default_port(parsed.scheme):
        return f"{parsed.scheme}://{parsed.hostname.lower()}"
    return base_url


def validate_redirect_origin(request, redirect_origin) -> bool:
    """redirect_origin URL 格式校验。

    历史上校验 redirect_origin 跟请求 header(HTTP_ORIGIN /
    X-Forwarded-Host / HTTP_HOST)的一致性,试图锁定到用户访问的 origin。
    生产环境反代链路会改写 Host header(X-Forwarded-Host 通常是反代或
    上游服务地址),无法还原到用户真实域名;HTTP_ORIGIN 在同源 fetch
    场景下也不存在。因此简化为只校验 URL 格式(scheme/hostname 合法,
    无 path/query/fragment)。

    安全性兜底不在本函数,而在调用链上下游:

      1. Pre-auth:OAuth provider 的 redirect_uri 白名单。发到 provider 的
         redirect_uri 必须命中其注册时填的白名单,否则 provider 拒绝,
         OAuth 流程不会启动。即使 redirect_origin 是 attacker 域,只要
         后端构造的 redirect_uri 在白名单里(provider 注册的是后端域),
         OAuth 流程就是合法的。

      2. Post-auth:session token cookie 设在后端域(HttpOnly + SameSite),
         不随跨域跳转泄露。攻击者即使诱导 redirect_origin=attacker.com,
         用户被跳到 attacker.com,token 也不会跨域传递,会话安全。

      3. Post-auth 跳点 ``/auth/signin/login-auth-result`` 是前端约定,
         作为 OAuth 完成后前端轮询后端拿 token 状态的锚点。不是安全
         机制,attacker 域上没有该路径会 404,但 attacker 可以搭一个
         钓鱼页面在相同路径上——属于跨域重定向本身的开放重定向风险,
         但不影响用户在后端域上的会话。
    """
    parts = _parse_origin_parts(redirect_origin)
    return parts is not None


def get_login_auth_callback_uri(request=None, redirect_origin: str | None = None) -> str:
    """生成 login_auth 回调地址。

    优先级:
      1. ``redirect_origin``(同源校验通过)——前端声明的 origin
      2. ``request.build_absolute_uri(...)``(典型 dev / 反代未配置场景)
      3. 空字符串

    不再使用 ``DEFAULT_ZONE_VAR_NODE_SERVER_URL`` 作为 fallback:
      部署可能将 env 配为 IP 地址,继续 fallback 会产生 IP 形式的 callback
      URL。前端始终传递 redirect_origin,无需依赖 env。

    该函数同时用于:
      - 集成中心详情页「平台回调地址」展示
      - OAuth 启动流程中飞书/钉钉等 adapter 的 ``redirect_uri``
    """
    if redirect_origin and request is not None and validate_redirect_origin(request, redirect_origin):
        result = f"{redirect_origin.rstrip('/')}{LOGIN_AUTH_CALLBACK_PATH}"
        logger.debug(
            "[BK-Lite login-auth v2] path=redirect_origin redirect_origin=%r result=%r " "HTTP_ORIGIN=%r X-Fwd-Host=%r X-Fwd-Proto=%r HTTP_HOST=%r",
            redirect_origin,
            result,
            request.META.get("HTTP_ORIGIN") if request else None,
            request.META.get("HTTP_X_FORWARDED_HOST") if request else None,
            request.META.get("HTTP_X_FORWARDED_PROTO") if request else None,
            request.META.get("HTTP_HOST") if request else None,
        )
        return result
    if request is not None:
        result = request.build_absolute_uri(LOGIN_AUTH_CALLBACK_PATH)
        logger.debug(
            "[BK-Lite login-auth v2] path=build_absolute_uri redirect_origin=%r result=%r "
            "HTTP_ORIGIN=%r X-Fwd-Host=%r X-Fwd-Proto=%r HTTP_HOST=%r",
            redirect_origin,
            result,
            request.META.get("HTTP_ORIGIN") if request else None,
            request.META.get("HTTP_X_FORWARDED_HOST") if request else None,
            request.META.get("HTTP_X_FORWARDED_PROTO") if request else None,
            request.META.get("HTTP_HOST") if request else None,
        )
        return result
    logger.warning(
        "[BK-Lite login-auth v2] path=empty redirect_origin=%r",
        redirect_origin,
    )
    return ""


def create_auth_request(
    binding_id: int,
    provider_key: str,
    callback_url: str,
    browser_binding_token: str,
    redirect_origin: str | None = None,
    redirect_uri: str | None = None,
    legacy_external_callback_url: str | None = None,
    legacy_third_login_code: str | None = None,
    result_path: str | None = None,
) -> dict:
    auth_request_id = str(uuid.uuid4())
    poll_token = str(uuid.uuid4())
    created_at = timezone.now()
    expired_at = created_at + timedelta(seconds=AUTH_REQUEST_TTL)

    auth_request = {
        "auth_request_id": auth_request_id,
        "binding_id": binding_id,
        "provider_key": provider_key,
        "callback_url": callback_url,
        "result_path": result_path or LOGIN_AUTH_RESULT_PATH,
        "redirect_origin": redirect_origin or "",
        "redirect_uri": redirect_uri or "",
        "legacy_external_callback_url": legacy_external_callback_url or "",
        "legacy_third_login_code": legacy_third_login_code or "",
        "poll_token": poll_token,
        "status": "pending",
        "error_message": "",
        "created_at": created_at.isoformat(),
        "expired_at": expired_at.isoformat(),
        "expires_at": expired_at.isoformat(),
        "completed_at": None,
    }
    auth_request["browser_binding_hash"] = _hash_browser_binding_token(browser_binding_token)
    cache.set(_build_cache_key(auth_request_id), auth_request, timeout=AUTH_REQUEST_TTL)
    logger.info(
        "Created login auth request: auth_request_id=%s, binding_id=%s, provider_key=%s, callback_url=%s, expires_at=%s",
        auth_request_id,
        binding_id,
        provider_key,
        callback_url,
        auth_request["expires_at"],
    )
    return deepcopy(auth_request)


def get_auth_request(auth_request_id: str) -> dict | None:
    if not auth_request_id:
        return None
    auth_request = cache.get(_build_cache_key(auth_request_id))
    if auth_request is None:
        logger.info("Login auth request cache miss: auth_request_id=%s", auth_request_id)
        return None
    return deepcopy(auth_request)


def update_auth_request_status(
    auth_request_id: str,
    status: str,
    error_message: str = "",
    login_result: dict | None = None,
) -> dict | None:
    auth_request = get_auth_request(auth_request_id)
    if not auth_request:
        return None

    auth_request["status"] = status
    auth_request["error_message"] = error_message

    if status == "pending":
        auth_request["completed_at"] = None
    else:
        auth_request["completed_at"] = timezone.now().isoformat()

    if status == "success" and login_result:
        auth_request["login_result"] = _sanitize_login_result(login_result)
    else:
        auth_request.pop("login_result", None)

    cache.set(_build_cache_key(auth_request_id), auth_request, timeout=_get_cache_timeout(auth_request))
    logger.info(
        "Updated login auth request status: auth_request_id=%s, status=%s, error_message=%s",
        auth_request_id,
        status,
        error_message,
    )
    return deepcopy(auth_request)


def build_auth_request_state(auth_request_id: str, binding_id: int, callback_url: str) -> str:
    payload = {
        "auth_request_id": auth_request_id,
        "binding_id": binding_id,
        "callback_url": callback_url,
    }
    return signing.dumps(payload, salt=AUTH_REQUEST_SIGNING_SALT, key=_get_signing_key())


def parse_auth_request_state(state: str) -> dict | None:
    if not state:
        return None
    try:
        payload = signing.loads(state, salt=AUTH_REQUEST_SIGNING_SALT, key=_get_signing_key())
    except signing.BadSignature:
        return None

    auth_request_id = payload.get("auth_request_id")
    binding_id = payload.get("binding_id")
    callback_url = payload.get("callback_url")
    if not auth_request_id or binding_id is None or not callback_url:
        return None

    try:
        binding_id = int(binding_id)
    except (TypeError, ValueError):
        return None

    return {
        "auth_request_id": auth_request_id,
        "binding_id": binding_id,
        "callback_url": callback_url,
    }


def validate_poll_token(auth_request: dict, poll_token: str) -> bool:
    if not auth_request or not poll_token:
        return False
    return auth_request.get("poll_token") == poll_token


def create_browser_binding_token() -> str:
    return signing.dumps(
        {"nonce": secrets.token_urlsafe(32)},
        salt=LOGIN_AUTH_BROWSER_SIGNING_SALT,
        key=_get_signing_key(),
    )


def get_login_auth_browser_cookie_name(auth_request_id: str) -> str:
    return f"{LOGIN_AUTH_BROWSER_COOKIE_PREFIX}{auth_request_id}"


def validate_browser_binding(auth_request: dict, browser_binding_token: str) -> bool:
    expected_hash = auth_request.get("browser_binding_hash")
    if not expected_hash:
        # 兼容发布前已进入缓存的请求；缓存 TTL 最长 5 分钟，无持久数据迁移。
        return True
    if not _is_valid_browser_binding_token(browser_binding_token):
        return False
    return secrets.compare_digest(expected_hash, _hash_browser_binding_token(browser_binding_token))


def _is_valid_browser_binding_token(browser_binding_token: str) -> bool:
    if not browser_binding_token:
        return False
    try:
        payload = signing.loads(
            browser_binding_token,
            salt=LOGIN_AUTH_BROWSER_SIGNING_SALT,
            key=_get_signing_key(),
            max_age=AUTH_REQUEST_TTL,
        )
    except signing.BadSignature:
        return False
    return isinstance(payload, dict) and isinstance(payload.get("nonce"), str) and bool(payload["nonce"])


def _hash_browser_binding_token(browser_binding_token: str) -> str:
    return hashlib.sha256(browser_binding_token.encode("utf-8")).hexdigest()


def _build_cache_key(auth_request_id: str) -> str:
    return f"{AUTH_REQUEST_PREFIX}{auth_request_id}"


def _get_cache_timeout(auth_request: dict) -> int:
    expired_at = auth_request.get("expired_at")
    if not expired_at:
        return AUTH_REQUEST_TTL

    try:
        expired_at_dt = timezone.datetime.fromisoformat(expired_at)
    except ValueError:
        return AUTH_REQUEST_TTL

    if timezone.is_naive(expired_at_dt):
        expired_at_dt = timezone.make_aware(expired_at_dt, timezone.get_current_timezone())

    remaining_seconds = int((expired_at_dt - timezone.now()).total_seconds())
    return max(remaining_seconds, 1)


def _sanitize_login_result(login_result: dict) -> dict:
    normalized_login_result = deepcopy(login_result)
    if "need_binding" not in normalized_login_result and "need_bindng" in normalized_login_result:
        # Backward-compatible normalization for the historical typo.
        normalized_login_result["need_binding"] = normalized_login_result["need_bindng"]
    return {key: value for key, value in normalized_login_result.items() if key in LOGIN_RESULT_ALLOWED_KEYS}


def _get_signing_key() -> str:
    try:
        return django_settings.SECRET_KEY
    except ImproperlyConfigured:
        return AUTH_REQUEST_SIGNING_SALT
