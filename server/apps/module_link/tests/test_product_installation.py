"""每个产品都必须能在缺少其他可选产品源码时挂载自身和平台路由。"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

SERVER = Path(__file__).resolve().parents[3]
PLATFORM = {"base", "core", "rpc", "system_mgmt", "console_mgmt", "module_link"}
PRODUCTS = {
    app.name
    for app in (SERVER / "apps").iterdir()
    if app.is_dir() and not app.name.startswith(("_", ".")) and app.name not in PLATFORM | {"license_mgmt"}
}


@pytest.mark.integration
@pytest.mark.parametrize("product", ["system_mgmt", *sorted(PRODUCTS)])
def test_product_urls_without_other_products(product):
    # 每次使用全新的应用注册表和导入缓存。system_mgmt 表示只装平台。
    # 企业扩展依赖宿主。仍单独验证宿主，再在只有宿主与扩展时验证安装。
    host = product.removesuffix("_enterprise")
    install = f"{host},{product}" if host != product and host in PRODUCTS else product
    env = dict(os.environ, DJANGO_SETTINGS_MODULE="settings", INSTALL_APPS=install, DB_ENGINE="sqlite", DB_NAME=":memory:")
    subprocess.run([sys.executable, "-m", "apps.module_link.tests.test_product_installation"], cwd=SERVER, env=env, check=True, timeout=90)


def _check_installation():
    import django
    from django.apps import apps
    from django.urls import get_resolver

    product, *extensions = os.environ["INSTALL_APPS"].split(",")
    absent = {f"apps.{name}" for name in PRODUCTS - {product} - set(extensions)}

    class MissingProducts:
        def find_spec(self, fullname, path=None, target=None):
            if fullname in absent:
                raise ModuleNotFoundError(fullname, name=fullname)

    sys.meta_path.insert(0, MissingProducts())
    django.setup()
    # 根 urls.py 会忽略 ModuleNotFoundError，启动成功还要确认各入口确实挂载。
    routes = {getattr(route.urlconf_module, "__name__", "") for route in get_resolver().url_patterns if hasattr(route, "urlconf_module")}
    for name in PLATFORM | {product}:
        if name == "rpc":
            continue
        app = f"apps.{name}"
        assert apps.is_installed(app), app
        assert f"{app}.urls" in routes, app
    for extension in extensions:
        assert apps.is_installed(f"apps.{extension}")
        assert f"apps.{extension}.registry_hooks" in sys.modules
    if product == "job_mgmt":
        from apps.job_mgmt.openapi_api import _node_hits

        assert _node_hits([1], "", "", 20, "") == []
    assert not absent.intersection(sys.modules)


if __name__ == "__main__":
    _check_installation()
