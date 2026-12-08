from config.components.base import resolve_web_base_url


def test_resolve_web_base_url_prefers_explicit_value():
    assert (
        resolve_web_base_url(
            web_base_url="https://portal.example/",
            host_ip="10.11.27.147",
            traefik_web_port="8443",
        )
        == "https://portal.example"
    )


def test_resolve_web_base_url_falls_back_to_host_ip_and_default_port():
    assert resolve_web_base_url(web_base_url="", host_ip="10.11.27.147", traefik_web_port="") == "https://10.11.27.147:443"


def test_resolve_web_base_url_uses_traefik_port_when_set():
    assert resolve_web_base_url(web_base_url="  ", host_ip="10.11.27.147", traefik_web_port="8443") == "https://10.11.27.147:8443"


def test_resolve_web_base_url_brackets_ipv6_host():
    assert resolve_web_base_url(web_base_url="", host_ip="fd00::1", traefik_web_port="443") == "https://[fd00::1]:443"


def test_resolve_web_base_url_keeps_bracketed_ipv6_host():
    assert resolve_web_base_url(web_base_url="", host_ip="[fd00::1]", traefik_web_port="443") == "https://[fd00::1]:443"


def test_resolve_web_base_url_empty_without_host_ip():
    assert resolve_web_base_url(web_base_url="", host_ip="", traefik_web_port="443") == ""
