from __future__ import annotations

import asyncio
import json
import socket
import ssl

from core.collection.contracts import AccessProbeResult, AccessProbeStatus
from core.logger import logger
from cryptography import x509

DEFAULT_PORT = 443
PROBE_TIMEOUT_SECONDS = 10


def parse_der_certificate(der: bytes) -> dict[str, str]:
    cert = x509.load_der_x509_certificate(der)
    return {
        "issuer": cert.issuer.rfc4514_string(),
        "create_time": cert.not_valid_before_utc.strftime("%Y-%m-%d %H:%M:%S"),
        "expired_time": cert.not_valid_after_utc.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _load_targets(kwargs: dict) -> list[dict[str, str]]:
    raw = kwargs.get("ssl_cer_targets") or "[]"
    if isinstance(raw, list):
        items = raw
    else:
        try:
            items = json.loads(raw)
        except (TypeError, ValueError):
            items = []
    if not isinstance(items, list):
        return []
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "inst_name": str(item.get("inst_name") or "").strip(),
                "domain": str(item.get("domain") or "").strip(),
            }
        )
    return rows


class SslCerInfo:
    def __init__(self, kwargs: dict):
        self.host = str(kwargs.get("host") or "").strip()
        self.port = int(kwargs.get("port") or DEFAULT_PORT)
        self.timeout = PROBE_TIMEOUT_SECONDS
        self.collection_task_id = kwargs.get("collection_task_id")
        self.targets = _load_targets(kwargs)
        if not self.targets and self.host:
            self.targets = [{"inst_name": self.host, "domain": self.host}]

    def _probe_domain(self) -> str:
        rows = self._rows_for_host()
        if rows:
            return str(rows[0].get("domain") or "").strip()
        return self.host

    async def probe(self) -> AccessProbeResult:
        domain = self._probe_domain()
        if not domain:
            return AccessProbeResult(status=AccessProbeStatus.MISCONFIGURED, error_code="domain_missing")
        self.host = domain
        try:
            await asyncio.to_thread(self._fetch_peer_der)
        except Exception as error:  # noqa: BLE001 - 握手失败只归类稳定码
            return self._classify_handshake_error(error)
        return AccessProbeResult(status=AccessProbeStatus.READY)

    def _fetch_peer_der(self) -> bytes:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            with context.wrap_socket(sock, server_hostname=self.host) as ssock:
                der = ssock.getpeercert(binary_form=True)
        if not der:
            raise ValueError("empty peer certificate")
        return der

    @staticmethod
    def _classify_handshake_error(error: BaseException) -> AccessProbeResult:
        if isinstance(error, socket.gaierror):
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="dns_resolution_failed")
        if isinstance(error, ConnectionRefusedError):
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_connection_refused")
        if isinstance(error, TimeoutError | socket.timeout):
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_connect_timeout")
        text = str(error).lower()
        if "name or service not known" in text or "nodename nor servname" in text or "getaddrinfo" in text:
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="dns_resolution_failed")
        if "connection refused" in text:
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_connection_refused")
        if "timed out" in text or "timeout" in text:
            return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="tcp_connect_timeout")
        return AccessProbeResult(status=AccessProbeStatus.PROTOCOL_MISMATCH, error_code="tls_handshake_failed")

    @staticmethod
    def _collect_error_code(error: BaseException) -> str:
        classified = SslCerInfo._classify_handshake_error(error)
        return classified.error_code or "tls_handshake_failed"

    def _rows_for_host(self) -> list[dict[str, str]]:
        matched = [item for item in self.targets if item["domain"] == self.host]
        if matched:
            return matched
        empty = [item for item in self.targets if not item["domain"]]
        if empty:
            return empty
        if any(item["domain"] for item in self.targets):
            return []
        return [{"inst_name": self.host, "domain": self.host}]

    async def list_all_resources(self):
        rows = []
        for target in self._rows_for_host():
            if not target["domain"]:
                rows.append(
                    {
                        "inst_name": target["inst_name"],
                        "domain": "",
                        "collect_status": "failed",
                        "collect_error": "domain_missing",
                    }
                )
                continue
            try:
                der = await asyncio.to_thread(self._fetch_peer_der)
                parsed = parse_der_certificate(der)
                rows.append(
                    {
                        "inst_name": target["inst_name"] or target["domain"],
                        "domain": target["domain"],
                        "issuer": parsed["issuer"],
                        "create_time": parsed["create_time"],
                        "expired_time": parsed["expired_time"],
                    }
                )
            except Exception as err:
                logger.warning(
                    "event=ssl_cer_collect_failed host=%s task_id=%s failed_stage=handshake error_type=%s",
                    self.host,
                    self.collection_task_id,
                    type(err).__name__,
                )
                rows.append(
                    {
                        "inst_name": target["inst_name"] or target["domain"],
                        "domain": target["domain"],
                        "collect_status": "failed",
                        "collect_error": self._collect_error_code(err),
                    }
                )
        failed = [row for row in rows if row.get("collect_status") == "failed"]
        if rows and len(failed) == len(rows):
            return {
                "result": {
                    "ssl_cer": rows,
                    "cmdb_collect_error": failed[0].get("collect_error") or "tls_handshake_failed",
                },
                "success": False,
            }
        return {"result": {"ssl_cer": rows}, "success": True}
