"""进程健康与就绪探针。

多副本部署时由负载均衡/编排系统调用，因此这里刻意不依赖认证、不依赖 DRF，
只暴露两个最小语义的端点：

- ``/healthz``：liveness。只证明进程还能处理 HTTP 请求，不碰数据库。
  数据库故障时不应该让编排系统把全部副本判定为死亡，否则会放大故障。
- ``/readyz``：readiness。检查本副本能否真正对外服务，未就绪返回 503，
  让流量暂时绕开该副本。

两个边界是刻意保留的：

- 缓存只在配置了共享后端（Redis / Memcached / 数据库）时才校验。LocMem 与
  DummyCache 对应单副本或开发形态，此时缓存本就不是跨进程状态，不该判为未就绪。
- NATS 不在这里检查。NATS 订阅由独立的 ``manage.py nats_listener`` 进程持有，
  Web 副本本身不持有订阅，把它并进 readiness 只会把两个故障域绑在一起。
"""

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse

HEALTHY_STATUS = 200
UNREADY_STATUS = 503
READINESS_CACHE_KEY = "bklite:readyz:probe"
READINESS_CACHE_TTL = 5

# 需要跨进程共享、读不到就说明本副本无法正确服务请求的缓存后端。
SHARED_CACHE_BACKENDS = ("redis", "memcached", "backends.db")


def healthz(request):
    """liveness：进程存活即为 200，不做任何外部依赖检查。"""

    return JsonResponse({"status": "ok"})


def _cache_backend():
    caches = getattr(settings, "CACHES", None) or {}
    return (caches.get("default") or {}).get("BACKEND", "")


def _check_database():
    connection.ensure_connection()
    return "ok"


def _check_cache():
    """共享缓存可用性；本地缓存后端返回 None 表示不适用。"""

    backend = _cache_backend().lower()
    if not any(marker in backend for marker in SHARED_CACHE_BACKENDS):
        return None

    cache.set(READINESS_CACHE_KEY, "1", READINESS_CACHE_TTL)
    if cache.get(READINESS_CACHE_KEY) != "1":
        raise RuntimeError("cache read-after-write mismatch")
    return "ok"


def readyz(request):
    """readiness：数据库可连接、（共享缓存后端下）缓存可读写才算就绪。"""

    checks = {}
    healthy = True
    for name, probe in (("database", _check_database), ("cache", _check_cache)):
        try:
            result = probe()
        except Exception as exc:  # noqa: BLE001 - 探针必须吞掉异常并降级为 503
            healthy = False
            checks[name] = type(exc).__name__
            continue
        if result is not None:
            checks[name] = result

    payload = {"status": "ok" if healthy else "unready", "checks": checks}
    return JsonResponse(payload, status=HEALTHY_STATUS if healthy else UNREADY_STATUS)


# 认证中间件通过视图属性判断豁免（apps/core/middlewares/auth_middleware.py）。
# 探针由编排系统调用，不能要求携带 Token。
healthz.login_exempt = True
readyz.login_exempt = True
