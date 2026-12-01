from __future__ import annotations

import asyncio

from common.monitor_plugins.oceanbase.api import OcpAuthError, OcpMonitorClient, OcpRequestError
from core.collection.contracts import AccessProbeResult
from core.collection.enums import AccessProbeStatus
from sanic.log import logger
from tasks.collectors.base_collector import BaseCollector
from utils.convert import convert_to_prometheus


def _verify_tls(raw) -> bool:
    if raw in (None, ""):
        return True
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() not in {"0", "false", "no", "off"}


class OceanBaseCollector(BaseCollector):
    """OCP HTTP 监控采集器，Telegraf 刮 Stargazer /api/monitor/oceanbase/metrics。"""

    def _client(self) -> OcpMonitorClient:
        host = self.params.get("base_url") or self.params.get("host") or ""
        timeout = int(self.params.get("timeout") or 60)
        minutes = int(self.params.get("minutes") or 5)
        verify_tls = _verify_tls(self.params.get("verify_tls"))
        return OcpMonitorClient(
            host,
            self.params.get("username") or "",
            self.params.get("password") or "",
            timeout=timeout,
            verify_tls=verify_tls,
            window_minutes=minutes,
        )

    async def probe(self):
        return await asyncio.to_thread(self._probe_sync)

    def _probe_sync(self) -> AccessProbeResult:
        try:
            with self._client() as client:
                client.probe()
        except OcpAuthError:
            return AccessProbeResult(status=AccessProbeStatus.AUTH_FAILED, error_code="authentication_failed")
        except OcpRequestError as error:
            text = str(error).lower()
            if "transport" in text:
                return AccessProbeResult(status=AccessProbeStatus.TARGET_UNREACHABLE, error_code="target_unreachable")
            return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="collection_failed")
        except Exception:
            return AccessProbeResult(status=AccessProbeStatus.SERVICE_UNAVAILABLE, error_code="collection_failed")
        return AccessProbeResult(status=AccessProbeStatus.READY)

    async def collect(self) -> str:
        return await asyncio.to_thread(self._collect_sync)

    def _collect_sync(self) -> str:
        from common.monitor_plugins.oceanbase.api import collect_ocp_metrics

        host = self.params.get("base_url") or self.params.get("host") or ""
        instance_id = self.params.get("instance_id") or host
        task_id = self.params.get("collection_task_id") or self.params.get("task_id") or ""
        timeout = int(self.params.get("timeout") or 60)
        minutes = int(self.params.get("minutes") or 5)
        verify_tls = _verify_tls(self.params.get("verify_tls"))

        try:
            metric_dict = collect_ocp_metrics(
                base_url=host,
                username=self.params.get("username") or "",
                password=self.params.get("password") or "",
                instance_id=instance_id,
                timeout=timeout,
                verify_tls=verify_tls,
                window_minutes=minutes,
            )
        except OcpAuthError:
            logger.warning(
                "event=oceanbase_collect_auth_failed host=%s task_id=%s failed_stage=auth",
                host,
                task_id,
            )
            raise
        except Exception as error:
            logger.exception(
                "event=oceanbase_collect_failed host=%s task_id=%s failed_stage=execute error_type=%s",
                host,
                task_id,
                type(error).__name__,
            )
            raise

        if not metric_dict:
            logger.warning(
                "event=oceanbase_collect_empty host=%s task_id=%s failed_stage=execute",
                host,
                task_id,
            )
            return ""

        metric_list = convert_to_prometheus(metric_dict)
        result = "\n".join(metric_list) + "\n"
        logger.info(
            "event=oceanbase_collect_summary host=%s task_id=%s resources=%s bytes=%s",
            host,
            task_id,
            len(metric_dict),
            len(result),
        )
        return result
