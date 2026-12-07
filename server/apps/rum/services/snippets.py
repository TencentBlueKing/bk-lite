from __future__ import annotations

import json
import math

from apps.rum.constants import (
    DEFAULT_REPLAY_SAMPLING_RATE,
    FARO_WEB_SDK_VERSION,
    GRAFANA_RRWEB_VERSION,
    MAX_ORIGINS,
    OTEL_CORE_VERSION,
    REPLAY_PRIVACY_BLOCK,
    REPLAY_PRIVACY_MASK_TEXT,
)
from apps.rum.services.validation import ValidationError, canonical_origin, valid_application, valid_browser_key


def _quoted(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _format_rate(rate: float) -> str:
    return format(rate, "g")


def _coerce_session_sampling_rate(raw: object) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValidationError("sessionSamplingRate must be between 0 and 1")
    rate = float(raw)
    if not math.isfinite(rate) or rate < 0 or rate > 1:
        raise ValidationError("sessionSamplingRate must be between 0 and 1")
    return rate


def _cdn_endpoint_base(collect_url: str, replay_url: str) -> str:
    collect_base = collect_url.removesuffix("/collect").rstrip("/")
    replay_base = replay_url.removesuffix("/replay").rstrip("/")
    return collect_base if collect_base == replay_base else collect_base


def apply_snippet_defaults(data: dict, sdk_cdn_url: str) -> dict:
    raw_session_rate = data.get("sessionSamplingRate", None)
    if raw_session_rate is None:
        raw_session_rate = 1.0
    out = {
        "application": (data.get("application") or "").strip(),
        "environment": (data.get("environment") or "").strip(),
        "release": (data.get("release") or "").strip(),
        "browserKey": (data.get("browserKey") or "").strip(),
        "collectUrl": (data.get("collectUrl") or "").strip(),
        "replayUrl": (data.get("replayUrl") or "").strip(),
        "sdkCdnUrl": (data.get("sdkCdnUrl") or "").strip() or sdk_cdn_url.strip(),
        "sdkPackageUrl": (data.get("sdkPackageUrl") or "").strip(),
        "replay": dict(data.get("replay") or {}),
        "sessionSamplingRate": raw_session_rate,
        "tracing": data.get("tracing") if isinstance(data.get("tracing"), dict) else {},
    }
    replay = out["replay"]
    replay["enabled"] = bool(replay.get("enabled"))
    rate = float(replay.get("samplingRate") or 0)
    if replay["enabled"] and rate <= 0:
        rate = DEFAULT_REPLAY_SAMPLING_RATE
    replay["samplingRate"] = rate
    return out


def validate_snippet_input(data: dict) -> None:
    if not valid_application(data["application"]):
        raise ValidationError("application must be a stable identifier (letters, digits, . _ : -)")
    if not valid_browser_key(data["browserKey"]):
        raise ValidationError("browser key is invalid")
    for key in ("collectUrl", "replayUrl"):
        value = data[key]
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValidationError("collectUrl and replayUrl must be absolute http(s) URLs")
    package_url = data["sdkPackageUrl"]
    if not (package_url.startswith("http://") or package_url.startswith("https://")) or any(char.isspace() for char in package_url):
        raise ValidationError("sdkPackageUrl must be an absolute http(s) URL")
    if data["replay"]["enabled"]:
        rate = data["replay"]["samplingRate"]
        if rate <= 0 or rate > 1:
            raise ValidationError("replay samplingRate must be between 0 and 1")
    data["sessionSamplingRate"] = _coerce_session_sampling_rate(data["sessionSamplingRate"])
    data["tracing"] = _normalize_tracing(data.get("tracing"))


def build_snippet(data: dict, sdk_cdn_url: str) -> dict:
    prepared = apply_snippet_defaults(data, sdk_cdn_url)
    validate_snippet_input(prepared)
    npm_main, npm_advanced = _module_snippet(prepared, react=False)
    react_main, react_advanced = _module_snippet(prepared, react=True)
    cdn_main, cdn_advanced = _cdn_snippet(prepared)
    return {
        "npm": npm_main,
        "react": react_main,
        "generic": npm_main,
        "cdn": cdn_main,
        "advanced": {
            "npm": npm_advanced,
            "react": react_advanced,
            "generic": npm_advanced,
            "cdn": cdn_advanced,
        },
    }


def _snippet_text(lines: list[str]) -> str:
    return "\n".join(lines) + "\n"


def _module_snippet(input_data: dict, *, react: bool) -> tuple[str, str]:
    lines = [_install_line(input_data, react=react), ""]
    lines.extend(_init_lines(input_data, react=react))
    lines.append("")
    lines.extend(_login_hint_lines())
    lines.append("")
    lines.extend(_view_patch_lines(react=react))
    return _snippet_text(lines), _snippet_text(_advanced_lines(input_data, react=react))


def _normalize_tracing(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValidationError("tracing must be an object")
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ValidationError("tracing.enabled must be a boolean")
    if not enabled:
        return {"enabled": False, "propagateTraceHeaderCorsUrls": []}
    urls = raw.get("propagateTraceHeaderCorsUrls") or []
    if not isinstance(urls, list):
        raise ValidationError("propagateTraceHeaderCorsUrls must be a list")
    if len(urls) > MAX_ORIGINS:
        raise ValidationError(f"at most {MAX_ORIGINS} trace origins are supported")
    cleaned: list[str] = []
    for item in urls:
        if not isinstance(item, str) or any(char.isspace() for char in item):
            raise ValidationError("trace origin must be an absolute http(s) origin")
        cleaned.append(canonical_origin(item))
    return {"enabled": True, "propagateTraceHeaderCorsUrls": cleaned}


def _string_list(values: list[str]) -> str:
    return "[" + ", ".join(_quoted(value) for value in values) + "]"


def _peer_packages(*, react: bool, replay: bool, tracing: bool) -> list[str]:
    packages = [f"@grafana/faro-web-sdk@{FARO_WEB_SDK_VERSION}"]
    if tracing:
        packages.extend(
            [
                f"@grafana/faro-web-tracing@{FARO_WEB_SDK_VERSION}",
                f"@opentelemetry/core@{OTEL_CORE_VERSION}",
            ]
        )
    if react:
        packages.append(f"@grafana/faro-react@{FARO_WEB_SDK_VERSION}")
    if replay:
        packages.extend(
            [
                f"@grafana/faro-instrumentation-replay@{FARO_WEB_SDK_VERSION}",
                f"@grafana/rrweb@{GRAFANA_RRWEB_VERSION}",
            ]
        )
    return packages


def _install_line(input_data: dict, *, react: bool) -> str:
    packages = [
        input_data["sdkPackageUrl"],
        *_peer_packages(
            react=react,
            replay=input_data["replay"]["enabled"],
            tracing=input_data["tracing"]["enabled"],
        ),
    ]
    return "// npm install " + " ".join(packages)


def _advanced_lines(input_data: dict, *, react: bool) -> list[str]:
    overrides: list[tuple[str, str]] = [
        ("@grafana/faro-core", FARO_WEB_SDK_VERSION),
        ("@grafana/faro-web-sdk", FARO_WEB_SDK_VERSION),
    ]
    if input_data["tracing"]["enabled"]:
        overrides.extend(
            [
                ("@grafana/faro-web-tracing", FARO_WEB_SDK_VERSION),
                ("@opentelemetry/core", OTEL_CORE_VERSION),
            ]
        )
    if react:
        overrides.append(("@grafana/faro-react", FARO_WEB_SDK_VERSION))
    if input_data["replay"]["enabled"]:
        overrides.extend(
            [
                ("@grafana/faro-instrumentation-replay", FARO_WEB_SDK_VERSION),
                ("@grafana/rrweb", GRAFANA_RRWEB_VERSION),
            ]
        )
    lines = [
        "// package.json overrides (pin the approved runtime line)",
        "{",
        '  "overrides": {',
    ]
    for index, (key, version) in enumerate(overrides):
        suffix = "," if index < len(overrides) - 1 else ""
        lines.append(f"    {_quoted(key)}: {_quoted(version)}{suffix}")
    lines.extend(
        [
            "  }",
            "}",
            "",
            "// Custom route names: change logicalViewNameForPathname in the main snippet",
            "// to return a route template such as '/customers/:id'. The default is the pathname.",
        ]
    )
    return lines


def _init_lines(input_data: dict, *, react: bool) -> list[str]:
    lines: list[str] = []
    tracing = input_data["tracing"]["enabled"]
    imports = [
        "import { initializeFaro, getWebInstrumentations } from '@grafana/faro-web-sdk'",
    ]
    if tracing:
        imports.append("import { createCoreRumTracing } from 'bklite-rum-sdk/tracing'")
    if react:
        imports.extend(
            [
                "import { ReactIntegration } from '@grafana/faro-react'",
                "import { useEffect } from 'react'",
                "import { useLocation } from 'react-router-dom'",
            ]
        )
    if input_data["replay"]["enabled"]:
        imports.extend(
            [
                "import { ReplayInstrumentation } from '@grafana/faro-instrumentation-replay'",
                "import { takeFullSnapshot } from '@grafana/rrweb'",
            ]
        )
    if input_data["replay"]["enabled"]:
        imports.append("import { CoreRumTransport, sanitizeReplayEvent, installNamedClicks, withoutFaroUserAction } from 'bklite-rum-sdk'")
    else:
        imports.append("import { CoreRumTransport, installNamedClicks, withoutFaroUserAction } from 'bklite-rum-sdk'")
    lines.extend(imports)
    lines.append("")

    indent = "  " if react else ""
    if react:
        lines.append("let faro: ReturnType<typeof initializeFaro> | undefined")
        lines.append("")
        lines.append("function getFaro() {")
        lines.append("  if (faro) return faro")
        lines.append("  if (typeof window === 'undefined') return undefined")
        lines.append("")
        lines.append("  faro = initializeFaro({")
    else:
        lines.append("const faro = initializeFaro({")

    lines.append(f"{indent}  app: {{")
    lines.append(f"{indent}    name: {_quoted(input_data['application'])},")
    if input_data["environment"]:
        lines.append(f"{indent}    environment: {_quoted(input_data['environment'])},")
    if input_data["release"]:
        lines.append(f"{indent}    release: {_quoted(input_data['release'])},")
    lines.append(f"{indent}  }},")
    session_rate = _format_rate(input_data["sessionSamplingRate"])
    lines.append(f"{indent}  sessionTracking: {{ enabled: true, samplingRate: {session_rate} }},")
    if tracing:
        lines.append(f"{indent}  trackResources: false,")
    lines.append(f"{indent}  pageTracking: {{ generatePageId: () => crypto.randomUUID() }},")
    lines.append(f"{indent}  transports: [")
    lines.append(f"{indent}    new CoreRumTransport({{")
    lines.append(f"{indent}      collectUrl: {_quoted(input_data['collectUrl'])},")
    lines.append(f"{indent}      replayUrl: {_quoted(input_data['replayUrl'])},")
    lines.append(f"{indent}      apiKey: {_quoted(input_data['browserKey'])},")
    lines.append(f"{indent}      replay: {{ enabled: {json.dumps(input_data['replay']['enabled'])} }},")
    lines.append(f"{indent}    }}),")
    lines.append(f"{indent}  ],")
    lines.append(f"{indent}  instrumentations: [")
    lines.append(f"{indent}    ...withoutFaroUserAction(getWebInstrumentations()),")
    if tracing:
        origins = _string_list(input_data["tracing"]["propagateTraceHeaderCorsUrls"])
        lines.append(f"{indent}    createCoreRumTracing({{ propagateTraceHeaderCorsUrls: {origins} }}),")
    if react:
        lines.append(f"{indent}    new ReactIntegration(),")
    if input_data["replay"]["enabled"]:
        rate_literal = _format_rate(input_data["replay"]["samplingRate"])
        lines.append(f"{indent}    new ReplayInstrumentation({{")
        lines.append(f"{indent}      samplingRate: {rate_literal},")
        lines.append(f"{indent}      beforeSend: sanitizeReplayEvent,")
        lines.append(f"{indent}      maskAllInputs: true,")
        lines.append(f"{indent}      maskTextSelector: {_quoted(REPLAY_PRIVACY_MASK_TEXT)},")
        lines.append(f"{indent}      blockSelector: {_quoted(REPLAY_PRIVACY_BLOCK)},")
        lines.append(f"{indent}      recordCanvas: false,")
        lines.append(f"{indent}      collectFonts: false,")
        lines.append(f"{indent}      inlineImages: false,")
        lines.append(f"{indent}      recordCrossOriginIframes: false,")
        lines.append(f"{indent}    }}),")
    lines.append(f"{indent}  ],")
    lines.append(f"{indent}}})")
    lines.append(f"{indent}if (faro) installNamedClicks(faro)")

    if react:
        if input_data["replay"]["enabled"]:
            lines.append("  if (faro) {")
            lines.extend(_replay_scope_coordinator("    "))
            lines.append("  }")
        lines.append("  return faro")
        lines.append("}")
    elif input_data["replay"]["enabled"]:
        lines.append("")
        lines.extend(_replay_scope_coordinator(""))
    return lines


def _login_hint_lines() -> list[str]:
    return [
        "// After login succeeds, report that account. Do not read it from cookie or localStorage.",
        "// faro.api.setUser({ id: username })",
    ]


def _view_patch_lines(*, react: bool) -> list[str]:
    if react:
        return [
            "if (faro) {",
            "  faro.api.setView({ name: logicalViewNameForPathname(location.pathname) })",
            "}",
            "",
            "export function FaroRouteView() {",
            "  const pathname = useLocation().pathname",
            "",
            "  useEffect(() => {",
            "    getFaro()?.api.setView({ name: logicalViewNameForPathname(pathname) })",
            "  }, [pathname])",
            "",
            "  return null",
            "}",
            "",
            "// Render <FaroRouteView /> once inside your React Router shell.",
            "",
            "function logicalViewNameForPathname(pathname: string): string {",
            "  return pathname || '/'",
            "}",
        ]
    # Valid as both plain JS and strict TS: the generic tab is pasted into either.
    return [
        "if (faro) {",
        "  const syncViewFromLocation = () => {",
        "    faro.api.setView({ name: logicalViewNameForPathname(location.pathname) })",
        "  }",
        "  syncViewFromLocation()",
        "  const originalPushState = history.pushState",
        "  history.pushState = (...args) => {",
        "    originalPushState.apply(history, args)",
        "    syncViewFromLocation()",
        "  }",
        "  const originalReplaceState = history.replaceState",
        "  history.replaceState = (...args) => {",
        "    originalReplaceState.apply(history, args)",
        "    syncViewFromLocation()",
        "  }",
        "  window.addEventListener('popstate', syncViewFromLocation)",
        "}",
        "",
        "function logicalViewNameForPathname(pathname = '/') {",
        "  return pathname || '/'",
        "}",
    ]


def _replay_scope_coordinator(indent: str) -> list[str]:
    return [
        f"{indent}let replayScope = ''",
        f"{indent}faro.metas.addListener((meta) => {{",
        f"{indent}  const nextScope = `${{meta.session?.id ?? ''}}\\u0000${{meta.user?.id ?? ''}}`",
        f"{indent}  if (nextScope === replayScope) return",
        f"{indent}  replayScope = nextScope",
        f"{indent}  try {{",
        f"{indent}    takeFullSnapshot(true)",
        f"{indent}  }} catch {{",
        f"{indent}    // Replay may be paused; its next start supplies a bootstrap snapshot.",
        f"{indent}  }}",
        f"{indent}}})",
    ]


def _cdn_sibling(sdk: str, filename: str) -> str:
    for suffix in ("/bklite-rum-sdk.js", "/bklite-rum-sdk.cdn.js", "/core-rum-sdk.js", "/core-rum-sdk.cdn.js"):
        if sdk.endswith(suffix):
            return sdk[: -len(suffix)] + "/" + filename
    return sdk


def _cdn_snippet(input_data: dict) -> tuple[str, str]:
    sdk = input_data["sdkCdnUrl"]
    replay_asset = _cdn_sibling(sdk, "bklite-rum-replay.js")
    tracing_asset = _cdn_sibling(sdk, "bklite-rum-tracing.js")
    replay_literal = "false"
    if input_data["replay"]["enabled"]:
        replay_literal = f"{{ samplingRate: {_format_rate(input_data['replay']['samplingRate'])} }}"
    session_rate = _format_rate(input_data["sessionSamplingRate"])
    lines = [
        f'<script src="{sdk}" crossorigin="anonymous"></script>',
    ]
    if input_data["tracing"]["enabled"]:
        lines.append(f'<script src="{tracing_asset}" crossorigin="anonymous"></script>')
    if input_data["replay"]["enabled"]:
        lines.append(f'<script src="{replay_asset}" crossorigin="anonymous"></script>')
    lines.append("<script>")
    lines.append("  initCoreRum({")
    lines.append("    app: {")
    lines.append(f"      name: {_quoted(input_data['application'])},")
    if input_data["environment"]:
        lines.append(f"      environment: {_quoted(input_data['environment'])},")
    if input_data["release"]:
        lines.append(f"      release: {_quoted(input_data['release'])},")
    lines.append("    },")
    lines.append(f"    endpoint: {_quoted(_cdn_endpoint_base(input_data['collectUrl'], input_data['replayUrl']))},")
    lines.append(f"    apiKey: {_quoted(input_data['browserKey'])},")
    lines.append(f"    sessionTracking: {{ enabled: true, samplingRate: {session_rate} }},")
    if input_data["tracing"]["enabled"]:
        origins = _string_list(input_data["tracing"]["propagateTraceHeaderCorsUrls"])
        lines.append(f"    tracing: {{ propagateTraceHeaderCorsUrls: {origins} }},")
    lines.append(f"    replay: {replay_literal},")
    lines.append("  })")
    lines.append("  // After login succeeds, report that account. Do not read it from cookie or localStorage.")
    lines.append("  // initCoreRum's faro.api.setUser({ id: username })")
    lines.append("</script>")
    return _snippet_text(lines), ""


def parse_analytics_range(value: str | None) -> tuple[str, bool]:
    key = (value or "24h").strip() or "24h"
    return key, key in {"1h", "24h", "7d"}
