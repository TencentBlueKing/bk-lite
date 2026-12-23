import os

from config.components.base import BASE_DIR, DEBUG
from config.components.enterprise import detect_enterprise_footprint, require_enterprise_license_management

ROOT_URLCONF = "urls"

# 检查当前数据库环境
_db_engine = os.getenv("DB_ENGINE", "postgresql").lower()
_migrate_patch_db_engines = {"dameng", "gaussdb", "goldendb", "oceanbase", "mysql"}
# 显式 INSTALL_APPS 裁剪时仍须装入的 always-on 业务 app（与 extra.py 保持一致）
_ALWAYS_ON_SCAN_APPS = frozenset({"system_mgmt", "console_mgmt", "module_link"})

# 模板页面配置
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": (os.path.join(BASE_DIR, "templates"),),
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "config.context_processors.web_env.custom_settings",
            ],
        },
    }
]

INSTALLED_APPS = (
    "apps.base",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework.authtoken",
    "django_minio_backend",
    "django_filters",
    "mptt",
    "django_comment_migrate",
    "apps.core",
    "nats_client",
    "django_extensions",
)

if _db_engine in _migrate_patch_db_engines:
    INSTALLED_APPS += ("cw_cornerstone.migrate_patch",)

SHELL_PLUS = "ipython"
IPYTHON_KERNEL_DISPLAY_NAME = "BK-Lite"

STORAGES = {
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

AUTHENTICATION_BACKENDS = (
    "apps.core.backends.AuthBackend",  # this is default
    "apps.core.backends.APISecretAuthBackend",
    "django.contrib.auth.backends.ModelBackend",
)

AUTH_USER_MODEL = "base.User"


def _gm_transport_middleware():
    """企业包在运行目录里才挂国密中间件。没有这个文件时请求保持明文。"""
    middleware_file = os.path.join(BASE_DIR, "apps", "core", "enterprise", "gm_transport_middleware.py")
    if not os.path.isfile(middleware_file):
        return ()
    return ("apps.core.enterprise.gm_transport_middleware.GmTransportMiddleware",)


MIDDLEWARE = (
    "django.middleware.security.SecurityMiddleware",
    *_gm_transport_middleware(),
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.core.middlewares.request_timing_middleware.RequestTimingMiddleware",  # 请求耗时记录
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    # "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    # 跨域检测中间件， 默认关闭
    # 'django.middleware.clickjacking.XFrameOptionsMiddleware',
    # django国际化中间件
    "django.middleware.locale.LocaleMiddleware",
    "apps.core.middlewares.app_exception_middleware.AppExceptionMiddleware",
    "apps.core.middlewares.drf_middleware.DisableCSRFMiddleware",
    "apps.core.middlewares.api_middleware.APISecretMiddleware",
    "apps.core.middlewares.auth_middleware.AuthMiddleware",
    "apps.system_mgmt.middleware.error_log_middleware.ErrorLogMiddleware",
    "better_exceptions.integrations.django.BetterExceptionsMiddleware",
)

_install_apps = {item.strip() for item in os.getenv("INSTALL_APPS", "").split(",") if item.strip()}

# 企业版：检测 enterprise footprint，拒绝无 license_mgmt 时启动，按需加载
require_enterprise_license_management(BASE_DIR)
_enterprise_status = detect_enterprise_footprint(BASE_DIR)

if _enterprise_status.should_enable_license_mgmt:
    INSTALLED_APPS += ("apps.license_mgmt",)
    MIDDLEWARE += (
        "apps.module_link.middleware.ModuleLinkLicenseInheritMiddleware",
        "apps.license_mgmt.middleware.license_guard.LicenseAppGuardMiddleware",
        "apps.license_mgmt.middleware.license_guard.LicenseCreateGuardMiddleware",
        "apps.license_mgmt.middleware.license_guard.LicenseCapacityGuardMiddleware",
    )

# 达梦数据库环境下，添加连接管理中间件（放在最前面）
if _db_engine == "dameng":
    MIDDLEWARE = ("apps.core.middlewares.dameng_connection_middleware.DamengConnectionMiddleware",) + MIDDLEWARE

if DEBUG:
    INSTALLED_APPS += (
        "corsheaders",
        "debug_toolbar",
    )  # noqa
    # 该跨域中间件需要放在前面
    MIDDLEWARE = (
        "corsheaders.middleware.CorsMiddleware",
        "debug_toolbar.middleware.DebugToolbarMiddleware",
    ) + MIDDLEWARE  # noqa
    CORS_ORIGIN_ALLOW_ALL = True
    CORS_ALLOW_CREDENTIALS = True
    CORS_ALLOW_HEADERS = [
        "accept",
        "authorization",
        "content-type",
        "user-agent",
        "x-csrftoken",
        "x-requested-with",
        "api-authorization",
        "debug",
    ]

# 获取 apps 目录下的所有子目录名称
APPS_DIR = os.path.join(BASE_DIR, "apps")
if os.path.exists(APPS_DIR):
    install_apps = os.getenv("INSTALL_APPS", "")
    if install_apps:
        requested_apps = {name.strip() for name in install_apps.split(",") if name.strip()}
        requested_apps |= _ALWAYS_ON_SCAN_APPS
        app_folders = [
            name
            for name in os.listdir(APPS_DIR)
            if os.path.isdir(os.path.join(APPS_DIR, name))
            and name in requested_apps
            and (name != "license_mgmt" or _enterprise_status.should_enable_license_mgmt)
        ]
    else:
        exclude_apps = ["base", "core", "rpc"]
        app_folders = [
            name
            for name in os.listdir(APPS_DIR)
            if os.path.isdir(os.path.join(APPS_DIR, name))
            and name not in exclude_apps
            and (name != "itsm" or os.getenv("ITSP_ENABLED", "").strip().lower() == "true")
            and not name.startswith("_")
            and not name.startswith(".")
            and (name != "license_mgmt" or _enterprise_status.should_enable_license_mgmt)
        ]

else:
    app_folders = []

INSTALLED_APPS += tuple(f"apps.{app}" for app in app_folders if f"apps.{app}" not in INSTALLED_APPS)

# optional：与 license_mgmt 一样条件追加。opspilot 未装入时不得引用其模块。
_RETURNED_MESSAGE_LOCALE_MIDDLEWARE = "apps.opspilot.middlewares.returned_message_middleware.ReturnedMessageLocaleMiddleware"
if "apps.opspilot" in INSTALLED_APPS and _RETURNED_MESSAGE_LOCALE_MIDDLEWARE not in MIDDLEWARE:
    MIDDLEWARE += (_RETURNED_MESSAGE_LOCALE_MIDDLEWARE,)

# 周期 sidecar 闸门放在整条链最外层（含 Dameng 与 DEBUG 前置之后），排队请求不会先占用数据库连接。
SIDECAR_GATE_CONCURRENCY_PER_WORKER = int(os.getenv("SIDECAR_GATE_CONCURRENCY_PER_WORKER", "5"))
SIDECAR_GATE_QUEUE_TIMEOUT_SECONDS = float(os.getenv("SIDECAR_GATE_QUEUE_TIMEOUT_SECONDS", "10"))
MIDDLEWARE = ("apps.core.middlewares.sidecar_gate_middleware.SidecarGateMiddleware",) + MIDDLEWARE

# 文件上传数量限制
DATA_UPLOAD_MAX_NUMBER_FILES = 100
